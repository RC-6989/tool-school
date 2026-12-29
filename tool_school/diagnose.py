"""Conservative input rules for common inconsistencies in OpenAPI producers.

Apply rules to selected request schemas only. Every interpretation has a
diagnostic. Never edit the source spec or replace an unsupported schema by {}.
"""
from copy import deepcopy

from .contracts import LocalRef, _child

_LIMITS = {
    "array": ("minItems", "maxItems"),
    "string": ("minLength", "maxLength"),
    "number": ("minimum", "maximum"),
    "integer": ("minimum", "maximum"),
}


def prepare(schema, notes, path=""):
    """Return a detached schema with reviewable, type-specific constraints."""
    result = deepcopy(schema)
    _visit(result, notes, path)
    return result


def _limit(node, key, value):
    for limit in (node.get(key, value), value):
        if type(limit) not in (int, float):
            raise ValueError("invalid misplaced bound")
        if key not in ("minimum", "maximum") and (type(limit) is not int or limit < 0):
            raise ValueError("invalid size bound")
    tighter = max if key.startswith("min") else min
    node[key] = tighter(node.get(key, value), value)


def _visit(node, notes, path, *, parent=None, alternative=False):
    if not isinstance(node, dict) or isinstance(node, LocalRef):
        return
    kind = node.get("type")

    def warn(key, message):
        notes.append({"path": _child(path, key), "reason": message})

    if isinstance(kind, str) and kind in _LIMITS:
        for low, high in sorted(set(_LIMITS.values())):
            for pos, key in enumerate((low, high)):
                if key not in node or key in _LIMITS[kind]:
                    continue
                if key in _LIMITS["array"]:
                    if parent is None:
                        continue
                    _limit(parent, key, node.pop(key))
                    warn(key, "item count applied to the enclosing array")
                else:
                    target = _LIMITS[kind][pos]
                    _limit(node, target, node.pop(key))
                    warn(key, f"inapplicable {key} enforced as {target} for {kind}")

    if parent is not None and kind != "array" and "uniqueItems" in node:
        if type(node["uniqueItems"]) is not bool or type(parent.get("uniqueItems", False)) is not bool:
            raise ValueError("invalid uniqueItems")
        parent["uniqueItems"] = node.pop("uniqueItems") or parent.get("uniqueItems", False)
        warn("uniqueItems", "uniqueness enforced on the enclosing array")

    if kind == "array" and "required" in node:
        item = node.get("items")
        if isinstance(item, dict) and item.get("type") == "object" and node["required"] == item.get("required"):
            node.pop("required")
            warn("required", "duplicate array requirement enforced on each object item")

    if (kind == "string" and not node.get("nullable") and isinstance(node.get("enum"), list)
            and None in node["enum"]):
        node["enum"] = [v for v in node["enum"] if v is not None]
        warn("enum", "null excluded by the declared string type")

    props = node.get("properties", {})
    if kind == "object" and isinstance(props, dict) and isinstance(node.get("required"), list):
        missing = [k for k in node["required"] if isinstance(k, str) and k not in props]
        if missing and node.get("additionalProperties") is False and alternative:
            # No instance can satisfy both required and additionalProperties.
            # Preserve that empty set rather than allowing undeclared fields.
            node.clear()
            node["not"] = {}
            warn("required", "impossible alternative: closed object forbids a required key")
            return
        if missing and path == "/body" and "additionalProperties" not in node:
            for name in missing:
                node.setdefault("properties", {})[name] = {}
            warn("required", "required key lacks a declared schema: presence only")

    if isinstance(props, dict):
        for name, child in props.items():
            _visit(child, notes, _child(_child(path, "properties"), name))
    for key in ("items", "additionalProperties", "not"):
        if key in node:
            _visit(node[key], notes, _child(path, key), parent=node if key == "items" else None)
    for key in ("oneOf", "anyOf", "allOf"):
        choices = node.get(key)
        if not isinstance(choices, list) or not choices:
            continue
        for index, child in enumerate(choices):
            _visit(child, notes, _child(_child(path, key), index), alternative=key != "allOf")
        if all(child == {"not": {}} for child in choices):
            raise ValueError("no satisfiable alternatives")
