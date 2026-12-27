"""Closed set of validation keywords for dereferenced OpenAPI 3.0/3.1 schemas.

Each node declares a type or a union, optionally nullable. Support enum, inclusive
numeric bounds, string lengths, homogeneous arrays with item-count bounds,
and objects with property counts, properties, required and boolean additionalProperties.
Title, description, default and format are annotations. Drop examples and
vendor extensions. Reject unknown constraints, references and overlapping oneOf.
"""

import math
from copy import deepcopy

_BOUNDS = {
    "string": ("minLength", "maxLength"),
    "integer": ("minimum", "maximum"),
    "number": ("minimum", "maximum"),
    "array": ("minItems", "maxItems"),
    "object": ("minProperties", "maxProperties"),
}
_FIELDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items"},
    "string": set(), "boolean": set(), "integer": set(), "number": set(), "null": set(),
}
_TYPES = {str: "string", bool: "boolean", int: "integer", float: "number",
          list: "array", dict: "object", type(None): "null"}
_ANNOTATIONS = ("title", "description", "format")
_COMMON = {"type", "nullable", "enum", "default", "example", "examples", "deprecated", *_ANNOTATIONS}


def _child(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def _check(ok, path, reason):
    if not ok:
        raise ValueError((path or '""') + ": " + reason)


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


def normalize(schema: dict) -> dict:
    """Return a new schema. Nullable permits null only if enum also allows it.

    Array items must be specified. Objects are open by default. Requiring a
    property outside the declared set is supported only for open objects.
    Disjoint oneOf and ordinary anyOf become anyOf. For oneOf the type
    sets alone must establish exclusivity, including integer within number.
    """
    return _normalize(schema, "", 0)


def _types(schema):
    if "anyOf" in schema:
        return set().union(*(_types(branch) for branch in schema["anyOf"]))
    kind = schema["type"]
    kinds = set(kind) if isinstance(kind, list) else {kind}
    if "number" in kinds:
        kinds.add("integer")
    return kinds


def _union(schema, key, path, depth):
    for field in schema:
        _check(field == key or field in _COMMON - {"type", "enum"} or field.startswith("x-"),
               _child(path, field), "unsupported union sibling")
    prefix = _child(path, key)
    choices = schema[key]
    _check(isinstance(choices, list) and choices, prefix, "expected nonempty schema array")
    branches = []
    seen = set()
    for index, choice in enumerate(choices):
        location = _child(prefix, index)
        branch = _normalize(choice, location, depth + 1)
        kinds = _types(branch)
        _check(key != "oneOf" or seen.isdisjoint(kinds), location, "overlapping oneOf types")
        seen.update(kinds)
        branches.append(branch)
    null = {"type": "null"}
    if schema.get("nullable") and null not in branches:
        branches.append(null)
    return branches


def _normalize(schema, path, depth):
    _check(depth <= 64, path, "schema nesting too deep")
    _check(isinstance(schema, dict) and all(isinstance(k, str) for k in schema), path, "expected schema")
    kind = schema.get("type")
    nullable = schema.get("nullable", False)
    _check(type(nullable) is bool, _child(path, "nullable"), "expected boolean")
    out = {}
    for key in _ANNOTATIONS:
        if key in schema:
            _check(isinstance(schema[key], str), _child(path, key), "expected string annotation")
            out[key] = schema[key]
    if "default" in schema:
        _identity(schema["default"], _child(path, "default"))
        out["default"] = deepcopy(schema["default"])
    for key in ("oneOf", "anyOf"):
        if key in schema:
            out["anyOf"] = _union(schema, key, path, depth)
            return out
    if isinstance(kind, list):
        _check(len(kind) == 2 and kind.count("null") == 1 and "nullable" not in schema,
               _child(path, "type"), "unsupported type union")
        kind = next(k for k in kind if k != "null")
        nullable = True
    allowed = _COMMON.copy()
    if isinstance(kind, str) and kind in _FIELDS:
        allowed.update(_FIELDS[kind], _BOUNDS.get(kind, ()))
    for key in schema:
        _check(key in allowed or key.startswith("x-"), _child(path, key), "unsupported schema keyword")
    _check(isinstance(kind, str) and kind in _FIELDS, _child(path, "type"), "missing or unsupported type")
    out["type"] = [kind, "null"] if nullable and kind != "null" else kind
    if kind in _BOUNDS:
        low, high = _BOUNDS[kind]
        for key in (low, high):
            if key in schema:
                v = schema[key]
                valid = _number(v) if low == "minimum" else type(v) is int and v >= 0
                _check(valid, _child(path, key), "invalid bound")
                out[key] = v
        _check(low not in out or high not in out or out[low] <= out[high], path, "inconsistent bounds")
    if kind == "array":
        out["items"] = _normalize(schema.get("items"), _child(path, "items"), depth + 1)
    if kind == "object":
        props = schema.get("properties", {})
        required = schema.get("required", [])
        extra = schema.get("additionalProperties", True)
        _check(type(extra) is bool, _child(path, "additionalProperties"), "expected boolean")
        _check(isinstance(props, dict) and all(isinstance(k, str) for k in props),
               _child(path, "properties"), "expected property map")
        _check(isinstance(required, list) and all(isinstance(k, str) for k in required)
               and len(set(required)) == len(required) and (extra or set(required) <= props.keys()),
               _child(path, "required"), "invalid required properties")
        out["properties"] = {
            k: _normalize(v, _child(_child(path, "properties"), k), depth + 1) for k, v in props.items()
        }
        out["required"] = list(required)
        out["additionalProperties"] = extra
    if "enum" in schema:
        options = schema["enum"]
        prefix = _child(path, "enum")
        _check(isinstance(options, list) and options, prefix, "expected nonempty enum")
        seen = set()
        for i, option in enumerate(options):
            location = _child(prefix, i)
            key = _identity(option, location)
            _check(key not in seen, location, "duplicate enum member")
            _validate(out, option, location)
            seen.add(key)
        out["enum"] = deepcopy(options)
    return out


def validate(schema, value) -> None:
    """Validate a value against a normalized schema. Errors use RFC 6901 paths.

    The empty root pointer is printed as "". No argument values are printed.
    Integer means a Python int, excluding booleans and integral floats.
    """
    _identity(value, "")
    _validate(schema, value, "")


def _validate(schema, value, path):
    actual = _TYPES[type(value)]
    if "anyOf" in schema:
        matches = [branch for branch in schema["anyOf"] if actual in _types(branch)]
        if len(matches) == 1:
            return _validate(matches[0], value, path)
        for branch in matches:
            try:
                return _validate(branch, value, path)
            except ValueError:
                continue
        raise ValueError((path or '""') + ": no matching anyOf branch")
    kind = schema["type"]
    nullable = isinstance(kind, list)
    if nullable:
        kind = kind[0]
    if "enum" in schema:
        key = _identity(value, path)
        _check(any(key == _identity(v, path) for v in schema["enum"]), path, "outside enum")
    if nullable and value is None:
        return
    valid = _number(value) if kind == "number" else actual == kind
    _check(valid, path, "expected " + kind)
    if kind in _BOUNDS:
        low, high = _BOUNDS[kind]
        size = value if low == "minimum" else len(value)
        _check(low not in schema or size >= schema[low], path, "below " + low)
        _check(high not in schema or size <= schema[high], path, "above " + high)
    if kind == "array":
        for i, member in enumerate(value):
            _validate(schema["items"], member, _child(path, i))
    elif kind == "object":
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            _check(key in value, _child(path, key), "missing required property")
        for key in sorted(value):
            if key in props:
                _validate(props[key], value[key], _child(path, key))
            else:
                _check(schema.get("additionalProperties", True), _child(path, key), "unexpected property")
