"""Structural backward compatibility for compiled tool input catalogs.

Breaking means an old client could lose a route or have an input rejected.
Checks are local to each constraint, not a proof of schema containment: an
enum or sibling constraint can mask a tightening. Defaults affect behavior
without changing validity, so default_changed is advisory. Documentation,
output schemas, and server-side behavior are outside this comparison.
"""


def _identity(value):
    """JSON equality for enums and defaults, distinguishing booleans from numbers."""
    if isinstance(value, dict):
        return ("object", frozenset((k, _identity(v)) for k, v in value.items()))
    if isinstance(value, list):
        return ("array", tuple(map(_identity, value)))
    if type(value) in (int, float):
        return ("number", value)
    return (type(value), value)


def _types(schema):
    value = schema.get("type")
    return set(value) if isinstance(value, list) else {value} if value else set()


def _accepted(types):
    if not types:
        return {"integer", "number", "string", "boolean", "array", "object", "null"}
    return types | {"integer"} if "number" in types else types


def _branches(schema):
    """Flatten normalized unions, including nullable branches, without editing inputs."""
    if "anyOf" in schema:
        for branch in schema["anyOf"]:
            yield from _branches(branch)
        if schema.get("nullable"):
            yield {"type": "null"}
    elif "null" in _types(schema) and len(_types(schema)) > 1:
        if "enum" not in schema or None in schema["enum"]:
            yield {"type": "null"}
        branch = dict(schema, type=next(t for t in _types(schema) if t != "null"))
        if "enum" in schema:
            branch["enum"] = [v for v in schema["enum"] if v is not None]
            if not branch["enum"]:
                return
        yield branch
    else:
        yield schema


def _union(old, new, path, emit):
    """Require each old alternative to fit one new alternative.

    Prefer unchanged matches, then safe widenings. Several new alternatives
    might jointly cover an old one. Flag that ambiguous case for review
    rather than inferring coverage from a shared primitive type.
    """
    left, right = list(_branches(old)), list(_branches(new))
    changes = set()
    matched = set()
    for before in left:
        candidates = []
        for index, after in enumerate(right):
            if not _accepted(_types(before)) & _accepted(_types(after)):
                continue
            edits = []
            _constraints(before, after, path, lambda *args: edits.append(args))
            candidates.append((index, edits))
        if not candidates:
            changes.add((path, "branch_removed", True))
            continue
        safe = [(i, edits) for i, edits in candidates if not any(e[2] for e in edits)]
        if not safe and len(candidates) > 1:
            changes.add((path, "union_changed", True))
            matched.update(i for i, _ in candidates)
            continue
        exact = [i for i, edits in safe if not edits]
        if exact:
            matched.update(exact)
            continue
        index, edits = min(safe or candidates, key=lambda pair: (len(pair[1]), pair[1]))
        matched.add(index)
        changes.update(edits)
    if len(matched) < len(right):
        changes.add((path, "branch_added", False))
    for change in sorted(changes):
        emit(*change)


def _constraints(old, new, path, emit):
    if _identity(old.get("default")) != _identity(new.get("default")) or (
        ("default" in old) != ("default" in new)
    ):
        emit(path, "default_changed", False)

    if "anyOf" in old or "anyOf" in new:
        # Root defaults were compared above, independent of branch defaults.
        _union({k: v for k, v in old.items() if k != "default"},
               {k: v for k, v in new.items() if k != "default"}, path, emit)
        return
    before, after = _types(old), _types(new)
    if _accepted(before) != _accepted(after):
        emit(path, "type_changed", not _accepted(before) <= _accepted(after))

    if "enum" in old or "enum" in new:
        previous = set(map(_identity, old.get("enum", [])))
        current = set(map(_identity, new.get("enum", [])))
        if "enum" not in old:
            emit(path, "enum_added", True)
        elif "enum" not in new:
            emit(path, "enum_removed", False)
        else:
            if previous - current:
                emit(path, "enum_values_removed", True)
            if current - previous:
                emit(path, "enum_values_added", False)

    shared = _accepted(before) & _accepted(after)
    infinity = float("inf")
    for kind, key, reason, fallback, lower in (
        ("integer", "minimum", "minimum_changed", -infinity, True),
        ("integer", "maximum", "maximum_changed", infinity, False),
        ("string", "minLength", "min_length_changed", 0, True),
        ("string", "maxLength", "max_length_changed", infinity, False),
        ("object", "minProperties", "min_properties_changed", 0, True),
        ("object", "maxProperties", "max_properties_changed", infinity, False),
        ("array", "minItems", "min_items_changed", 0, True),
        ("array", "maxItems", "max_items_changed", infinity, False),
    ):
        # 'integer' is shared for every pair of numeric schemas.
        if kind in shared:
            left, right = old.get(key, fallback), new.get(key, fallback)
            if left != right:
                emit(path, reason, right > left if lower else right < left)

    if "array" in shared and ("items" in old or "items" in new):
        _constraints(old.get("items", {}), new.get("items", {}), path + "/0", emit)
    if "object" in shared:
        _fields(old, new, path, emit)


def _fields(old, new, path, emit):
    opened = old.get("additionalProperties", True)
    new_open = new.get("additionalProperties", True)
    if opened != new_open:
        emit(path, "additional_properties_changed", not new_open)
    left, right = old.get("properties", {}), new.get("properties", {})
    required, now_required = set(old.get("required", [])), set(new.get("required", []))
    for key in sorted(left.keys() | right.keys() | required | now_required):
        child = path + "/" + key.replace("~", "~0").replace("/", "~1")
        if key in left and key not in right:
            emit(child, "property_removed", not new_open)
        if key in right and key not in left:
            # Previously open inputs could already contain this name with any value.
            if key in now_required and key not in required:
                emit(child, "required_property_added", True)
                continue
            constrained = opened and bool(_types(right[key]) or "enum" in right[key] or "anyOf" in right[key])
            emit(child, "optional_property_added", constrained)
        if key in now_required and key not in required:
            emit(child, "became_required", True)
        elif key in required and key not in now_required and key in right:
            emit(child, "became_optional", False)
        if key in left and key in right:
            _constraints(left[key], right[key], child, emit)


def compare(old, new):
    """Return changes in tool-name then depth-first field order for valid catalogs.

    Paths are escaped input JSON Pointers. The root is '' and /0 represents
    any array item. Route changes (including method changes) are conservatively
    breaking. Unknown fields are allowed unless additionalProperties is false.
    """
    changes = []
    for tool in sorted(old.keys() | new.keys()):
        def emit(path, reason, breaking):
            changes.append(dict(tool=tool, path=path, reason=reason, breaking=breaking))

        if tool not in old:
            emit("", "tool_added", False)
        elif tool not in new:
            emit("", "tool_removed", True)
        else:
            left, right = old[tool], new[tool]
            if left["method"].upper() != right["method"].upper() or left["path"] != right["path"]:
                emit("", "route_changed", True)
            _constraints(left["parameters"], right["parameters"], "", emit)
    return changes
