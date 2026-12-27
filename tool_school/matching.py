"""Strict comparison of validated JSON tool-call traces."""

from collections import Counter


def _key(value):
    """Hashable JSON identity, including the types Python equality conflates."""
    if isinstance(value, dict):
        return dict, frozenset((k, _key(v)) for k, v in value.items())
    if isinstance(value, list):
        return list, tuple(map(_key, value))
    return type(value), value


def _diff(reason, path, expected, actual):
    return {"reason": reason, "path": path, "expected": expected, "actual": actual}


def _arguments(expected, actual, path):
    if type(expected) is not type(actual):
        return _diff("type_mismatch", path, expected, actual)
    if isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in actual:
                return _diff("missing_key", child, expected[key], None)
            if key not in expected:
                return _diff("extra_key", child, None, actual[key])
            difference = _arguments(expected[key], actual[key], child)
            if difference:
                return difference
    elif isinstance(expected, list):
        for index, (left, right) in enumerate(zip(expected, actual)):
            difference = _arguments(left, right, f"{path}/{index}")
            if difference:
                return difference
        if len(expected) != len(actual):
            return _diff("array_length", path, len(expected), len(actual))
    elif expected != actual:
        return _diff("value_mismatch", path, expected, actual)
    return None


def _call(expected, actual, index):
    if expected["name"] != actual["name"]:
        return _diff("wrong_tool", f"/{index}/name", expected["name"], actual["name"])
    return _arguments(expected["arguments"], actual["arguments"], f"/{index}/arguments")


def compare(expected, actual, unordered=False):
    """Return None on an exact match, otherwise the first deterministic difference.

    Empty traces represent abstention. Count errors report lengths at the
    container pointer. In unordered mode paths use expected indices. Cancel
    exact pairs first, then diagnose the first unmatched expected call against
    the first remaining call of that name, falling back to input order.
    """
    if not expected and actual:
        return _diff("unexpected_call", "/0", None, actual[0])
    if expected and not actual:
        return _diff("missing_call", "/0", expected[0], None)
    if len(expected) != len(actual):
        return _diff("call_count", "", len(expected), len(actual))

    left = list(map(_key, expected))
    right = list(map(_key, actual))
    if left == right:
        return None
    needed, available = Counter(left), Counter(right)
    if needed == available:
        if unordered:
            return None
        index = next(i for i, key in enumerate(left) if key != right[i])
        return _diff("call_order", f"/{index}", expected[index], actual[index])
    if not unordered:
        index = next(i for i, key in enumerate(left) if key != right[i])
        return _call(expected[index], actual[index], index)

    for index, key in enumerate(left):
        if not available[key]:
            break
        available[key] -= 1
    unmatched = []
    for call, key in zip(actual, right):
        if needed[key]:
            needed[key] -= 1
        else:
            unmatched.append(call)
    target = expected[index]
    candidate = next((c for c in unmatched if c["name"] == target["name"]), unmatched[0])
    return _call(target, candidate, index)
