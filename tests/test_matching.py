import unittest
from copy import deepcopy

from tool_school.matching import compare


def call(value, name="lookup"):
    return {"name": name, "arguments": {"value": value}}


class MatchingTests(unittest.TestCase):
    def check(self, result, reason, path, expected, actual):
        self.assertEqual(result, dict(reason=reason, path=path, expected=expected, actual=actual))
        self.assertIs(type(result["expected"]), type(expected))
        self.assertIs(type(result["actual"]), type(actual))

    def test_empty_and_count(self):
        a = call(1)
        for mode in (False, True):
            self.assertIsNone(compare([], [], mode))
            self.check(compare([], [a], mode), "unexpected_call", "/0", None, a)
            self.check(compare([a], [], mode), "missing_call", "/0", a, None)
            self.check(compare([a, a], [a], mode), "call_count", "", 2, 1)

    def test_order_and_multiplicity(self):
        a, b = call(1), call(2)
        self.check(compare([a, a, b], [a, b, a]), "call_order", "/1", a, b)
        self.assertIsNone(compare([a, a, b], [a, b, a], unordered=True))
        self.check(compare([a, a, b], [b, a, b], True), "value_mismatch", "/1/arguments/value", 1, 2)

    def test_name_before_arguments(self):
        for mode in (False, True):
            self.check(compare([call(2)], [call(3, "save")], mode),
                       "wrong_tool", "/0/name", "lookup", "save")

    def test_strict_json_types(self):
        for x, y in [(True, 1), (0, False), (1, 1.0), ("1", 1), (None, "null"), ([], {})]:
            for mode in (False, True):
                with self.subTest(x=x, y=y, mode=mode):
                    self.check(compare([call([x])], [call([y])], mode),
                               "type_mismatch", "/0/arguments/value/0", x, y)

    def test_nested_arrays_remain_ordered(self):
        self.check(compare([call([1, 2])], [call([2, 1])], True),
                   "value_mismatch", "/0/arguments/value/0", 1, 2)
        self.check(compare([call([])], [call([None])], True),
                   "array_length", "/0/arguments/value", 0, 1)

    def test_sorted_keys_and_json_pointer(self):
        a = call({"z": 2, "a/b~": [{"": None}]})
        b = call({"a/b~": [{"": None}], "z": 2})
        self.assertIsNone(compare([a], [b]))
        c = call({"z": 3, "a/b~": [{}]})
        path = "/0/arguments/value/a~1b~0/0/"
        self.check(compare([a], [c]), "missing_key", path, None, None)
        self.check(compare([c], [a]), "extra_key", path, None, None)

    def test_unordered_cancel_exact_then_pair_same_name(self):
        left = [call(1), call(2), call(3, "save")]
        right = [call(4, "save"), call(2), call(5)]
        original = deepcopy((left, right))
        self.check(compare(left, right, True), "value_mismatch", "/0/arguments/value", 1, 5)
        self.assertEqual((left, right), original)
