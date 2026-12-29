"""Normalize and validate request schemas. No network or external schema loader."""

import base64
import binascii
import math
from copy import deepcopy
from fractions import Fraction

from . import patterns

_BOUNDS = {
    "string": ("minLength", "maxLength"),
    "integer": ("minimum", "maximum"),
    "number": ("minimum", "maximum"),
    "array": ("minItems", "maxItems"),
    "object": ("minProperties", "maxProperties"),
}
_FIELDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "uniqueItems"},
    "string": {"pattern"}, "boolean": set(), "null": set(),
    "integer": {"multipleOf", "exclusiveMinimum", "exclusiveMaximum"},
    "number": {"multipleOf", "exclusiveMinimum", "exclusiveMaximum"},
}
_TYPES = {str: "string", bool: "boolean", int: "integer", float: "number",
          list: "array", dict: "object", type(None): "null"}
_ANNOTATIONS = ("title", "description", "format")
_COMBINATORS = ("allOf", "oneOf", "anyOf")
_COMMON = {"$schema", "errorMessage", "contentEncoding", "not", "const", "discriminator", "readOnly", "writeOnly", *_COMBINATORS,
           "type", "nullable", "enum", "default", "example", "examples", "deprecated", *_ANNOTATIONS}


def _child(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


class _Mismatch(ValueError):
    """Ordinary validation failure, distinct from exhaustion of a matcher budget."""


def _check(ok, path, reason):
    if not ok:
        raise _Mismatch((path or '""') + ": " + reason)


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _identity(value, path, depth=0):
    """Check unconstrained JSON too. Keep booleans distinct from numbers."""
    _check(depth <= 64, path, "nesting too deep")
    if isinstance(value, dict):
        _check(all(isinstance(k, str) for k in value), path, "expected string keys")
        return frozenset((k, _identity(v, _child(path, k), depth + 1)) for k, v in value.items())
    if isinstance(value, list):
        return tuple(_identity(v, _child(path, i), depth + 1) for i, v in enumerate(value))
    if _number(value):
        return "number", value
    _check(value is None or type(value) in (str, bool), path, "expected finite JSON value")
    return type(value), value


class LocalRef(dict):
    """A guarded reference emitted by the OpenAPI resolver, never parsed from raw JSON."""


def normalize(schema: dict) -> dict:
    """Compile a dereferenced schema for request validation and provider export."""
    return _normalize(schema, "", 0)


def _types(schema):
    if schema is False:
        return set()
    if "type" in schema:
        kind = schema["type"]
        kinds = set(kind) if isinstance(kind, list) else {kind}
        if "number" in kinds:
            kinds.add("integer")
        return kinds
    for key in ("oneOf", "anyOf"):
        if key in schema:
            return set().union(*(_types(branch) for branch in schema[key]))
    return set(_TYPES.values())


def _disjoint(branches):
    seen = set()
    for branch in branches:
        kinds = _types(branch)
        if seen & kinds:
            return False
        seen.update(kinds)
    return True


def _object(schema, out, path, depth, inherited_readonly):
    props = schema.get("properties", {})
    required = schema.get("required", [])
    extra = schema.get("additionalProperties", True)
    _check(isinstance(props, dict) and all(isinstance(k, str) for k in props),
           _child(path, "properties"), "expected property map")
    _check(isinstance(required, list) and all(isinstance(k, str) for k in required)
           and len(set(required)) == len(required), _child(path, "required"), "invalid required properties")
    if isinstance(extra, dict):
        extra = _normalize(extra, _child(path, "additionalProperties"), depth + 1)
    _check(isinstance(extra, (dict, bool)), _child(path, "additionalProperties"), "invalid map schema")
    fields = {}
    read_only = set(inherited_readonly)
    for name, field in props.items():
        location = _child(_child(path, "properties"), name)
        # readOnly applies to object properties, not to standalone path parameters.
        if isinstance(field, dict) and field.get("readOnly") is True:
            read_only.add(name)
            fields[name] = False
        elif field is False:
            _check(name not in required, location, "required property is forbidden")
            fields[name] = False
        else:
            fields[name] = _normalize(field, location, depth + 1)
    required = [key for key in required if key not in read_only]
    _check(extra is not False or set(required) <= props.keys(),
           _child(path, "required"), "undeclared required property in closed object")
    out.update(properties=fields, required=required, additionalProperties=extra)


def _bounds(schema, out, kind, path):
    low, high = _BOUNDS[kind]
    for key in (low, high):
        if key in schema:
            v = schema[key]
            valid = _number(v) if low == "minimum" else type(v) is int and v >= 0
            _check(valid, _child(path, key), "invalid bound")
            out[key] = v
    _check(low not in out or high not in out or out[low] <= out[high], path, "inconsistent bounds")
    if kind in ("number", "integer"):
        for key in ("minimum", "maximum"):
            exclusive = "exclusive" + key.capitalize()
            v = schema.get(exclusive, False)
            if v is True:  # OpenAPI 3.0 uses a flag on the corresponding inclusive bound.
                _check(key in out, path, "missing bound for " + exclusive)
                out[exclusive] = out.pop(key)
            elif v is not False:
                _check(_number(v), path, "invalid " + exclusive)
                out[exclusive] = v
        if "multipleOf" in schema:
            step = schema["multipleOf"]
            _check(_number(step) and step > 0, path, "invalid multipleOf")
            out["multipleOf"] = step


def conjuncts(schema):
    """Schemas describing the same instance, excluding conditional alternatives."""
    yield schema
    branches = schema.get("allOf")
    if isinstance(branches, list):
        for branch in branches:
            if isinstance(branch, dict):
                yield from conjuncts(branch)


def _normalize(schema, path, depth, inherited_readonly=frozenset()):
    _check(depth <= 64, path, "schema nesting too deep")
    _check(isinstance(schema, dict) and all(isinstance(k, str) for k in schema), path, "expected schema")
    if isinstance(schema, LocalRef):
        return dict(schema)
    kind = schema.get("type")
    nullable = schema.get("nullable", False)
    _check(type(nullable) is bool, _child(path, "nullable"), "expected boolean")
    if isinstance(kind, list):
        _check(len(kind) == 2 and kind.count("null") == 1 and "nullable" not in schema,
               _child(path, "type"), "unsupported type union")
        kind = next(k for k in kind if k != "null")
        nullable = True
    _check("type" not in schema or isinstance(kind, str) and kind in _FIELDS, path, "unsupported type")
    if kind is None:
        # A required-only branch constrains an enclosing object. Preserve its
        # conditional semantics rather than inventing a type for every fragment.
        kinds = set(_FIELDS)
    else:
        kinds = {kind}
    allowed = _COMMON.copy()
    for t in kinds:
        allowed.update(_FIELDS[t], _BOUNDS.get(t, ()))
    for key in schema:
        _check(key in allowed or key.startswith("x-"), _child(path, key), "unsupported schema keyword")
    out = {}
    for key in _ANNOTATIONS:
        if key in schema:
            _check(isinstance(schema[key], str), _child(path, key), "expected string annotation")
            out[key] = schema[key]
    if schema.get("format") == "binary" or "contentEncoding" in schema:
        _check(schema.get("contentEncoding", "base64") == "base64" and kind == "string",
               path, "unsupported binary encoding")
        out["contentEncoding"] = "base64"
    for key in ("readOnly", "writeOnly"):
        _check(type(schema.get(key, False)) is bool, _child(path, key), "expected boolean")
    for key in ("default", "const"):
        if key in schema:
            _identity(schema[key], _child(path, key))
            out[key] = deepcopy(schema[key])
    if kind:
        out["type"] = [kind, "null"] if nullable and kind != "null" else kind
    for t in sorted(kinds & _BOUNDS.keys()):
        if t != "integer" or "number" not in kinds:
            _bounds(schema, out, t, path)
    # An allOf parent may require fields declared read-only by a sibling.
    # Retain each branch's property constraints, including the input prohibition.
    readonly = inherited_readonly
    if "allOf" in schema:
        readonly = readonly.union(
            key for branch in conjuncts(schema) if isinstance(branch.get("properties"), dict)
            for key, field in branch["properties"].items()
            if isinstance(field, dict) and field.get("readOnly") is True
        )
    if kind == "object" or schema.keys() & _FIELDS["object"]:
        _object(schema, out, path, depth, readonly)
    if kind == "array" or "items" in schema:
        out["items"] = _normalize(schema.get("items", {}), _child(path, "items"), depth + 1)
    if "uniqueItems" in schema:
        _check(type(schema["uniqueItems"]) is bool, path, "invalid uniqueItems")
        out["uniqueItems"] = schema["uniqueItems"]
    if "pattern" in schema:
        _check(isinstance(schema["pattern"], str), path, "expected a string pattern")
        patterns.validate_pattern(schema["pattern"])
        out["pattern"] = schema["pattern"]
    if "not" in schema:
        out["not"] = _normalize(schema["not"], _child(path, "not"), depth + 1)
    for key in _COMBINATORS:
        if key not in schema:
            continue
        choices = schema[key]
        prefix = _child(path, key)
        _check(isinstance(choices, list) and choices, prefix, "expected nonempty schema array")
        branches = [_normalize(b, _child(prefix, i), depth + 1, readonly) for i, b in enumerate(choices)]
        if key == "oneOf" and "anyOf" not in schema and _disjoint(branches):
            key = "anyOf"
        out[key] = branches
    if "enum" in schema:
        options = schema["enum"]
        prefix = _child(path, "enum")
        _check(isinstance(options, list) and options, prefix, "expected nonempty enum")
        seen = set()
        for i, option in enumerate(options):
            location = _child(prefix, i)
            identity = _identity(option, location)
            _check(identity not in seen, location, "duplicate enum member")
            if kind:
                _check(_TYPES[type(option)] in _types(out), location, "enum type mismatch")
            seen.add(identity)
        out["enum"] = deepcopy(options)
    if nullable and kind is None and schema.keys() & set(_COMBINATORS):
        if set(out) - {*_ANNOTATIONS, "default"} == {"anyOf"}:
            if {"type": "null"} not in out["anyOf"]:
                out["anyOf"].append({"type": "null"})
        else:
            out = {"anyOf": [out, {"type": "null"}]}
    return out


def validate(schema, value, *, definitions=None) -> None:
    """Validate JSON against normalized input. Errors use pointers and omit values."""
    _identity(value, "")
    if definitions is None:
        definitions = schema.get("$defs", {})
    try:
        _validate(schema, value, "", (definitions, [100000], set()))
    except RecursionError:
        raise ValueError("validation depth exceeded") from None


def _matches(schema, value, path, state):
    try:
        _validate(schema, value, path, state)
        return True
    except _Mismatch:
        return False


def _validate(schema, value, path, state):
    definitions, remaining, active = state
    remaining[0] -= 1
    if remaining[0] < 0:
        raise ValueError("schema validation work limit")
    _check(schema is not False, path, "read-only property")
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/") or ref[8:] not in definitions:
            raise ValueError("unresolved schema reference")
        edge = ref, path
        if edge in active:
            raise ValueError("non-consuming reference cycle")
        active.add(edge)
        try:
            return _validate(definitions[ref[8:]], value, path, state)
        finally:
            active.remove(edge)
    actual = _TYPES[type(value)]
    if "type" in schema:
        _check(actual in _types(schema), path, "expected " + str(schema["type"]))
    if "enum" in schema:
        identity = _identity(value, path)
        _check(any(identity == _identity(v, path) for v in schema["enum"]), path, "outside enum")
    if "const" in schema:
        _check(_identity(value, path) == _identity(schema["const"], path), path, "unexpected constant")
    if "not" in schema:
        _check(not _matches(schema["not"], value, path, state), path, "matched forbidden schema")
    for branch in schema.get("allOf", []):
        _validate(branch, value, path, state)
    for key in ("oneOf", "anyOf"):
        if key in schema:
            candidates = [b for b in schema[key] if actual in _types(b)]
            if len(candidates) == 1:
                _validate(candidates[0], value, path, state)
            else:
                hits = sum(_matches(b, value, path, state) for b in candidates)
                _check(hits == 1 if key == "oneOf" else hits > 0, path,
                       f"failed {key}: matched {hits} of {len(schema[key])} alternatives")
    if actual in _BOUNDS:
        low, high = _BOUNDS[actual]
        size = value if low == "minimum" else len(value)
        _check(low not in schema or size >= schema[low], path, "below " + low)
        _check(high not in schema or size <= schema[high], path, "above " + high)
    if actual in ("integer", "number"):
        for key, direction in (("exclusiveMinimum", 1), ("exclusiveMaximum", -1)):
            _check(key not in schema or direction * value > direction * schema[key], path, "failed " + key)
        if "multipleOf" in schema:
            _check(Fraction(str(value)) % Fraction(str(schema["multipleOf"])) == 0, path, "failed multipleOf")
    elif actual == "string":
        if "pattern" in schema:
            _check(patterns.matches(schema["pattern"], value), path, "pattern mismatch")
        if "contentEncoding" in schema:
            try:
                base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError):
                raise _Mismatch(path + ": expected base64") from None
    elif actual == "array":
        if schema.get("uniqueItems"):
            _check(len({_identity(v, path) for v in value}) == len(value), path, "duplicate items")
        if "items" in schema:
            for i, member in enumerate(value):
                _validate(schema["items"], member, _child(path, i), state)
    elif actual == "object":
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key in schema.get("required", []):
            _check(key in value, _child(path, key), "missing required property")
        for key in sorted(value):
            sub = props.get(key, extra)
            if sub is not True:
                _check(key in props or sub is not False, _child(path, key), "unexpected property")
                _validate(sub, value[key], _child(path, key), state)
