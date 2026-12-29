import unittest
from copy import deepcopy

from tool_school.compat import compare


def catalog(**schema):
    return {"list": {"method": "GET", "path": "/org/{id}", "parameters": schema}}


def obj(properties, required=(), extra=False):
    return dict(type="object", properties=properties, required=list(required), additionalProperties=extra)


class CompatibilityTests(unittest.TestCase):
    def changes(self, old, new):
        return [(d["path"], d["reason"], d["breaking"]) for d in compare(catalog(**old), catalog(**new))]

    def test_catalog(self):
        before = catalog(type="object")
        after = deepcopy(before)
        before["remove"] = before["list"]
        after["add"] = after["list"]
        after["list"]["method"] = "POST"
        self.assertEqual(compare(before, after), [
            dict(tool="add", path="", reason="tool_added", breaking=False),
            dict(tool="list", path="", reason="route_changed", breaking=True),
            dict(tool="remove", path="", reason="tool_removed", breaking=True),
        ])
        after["list"].update(method="get", path="/company/{id}")
        self.assertEqual(compare(before, after)[1]["reason"], "route_changed")

    def test_fields(self):
        field = {"type": "string"}
        left = obj(dict(a=field, b=field, c=field), ["a"])
        right = obj(dict(d=field, e=field, b=field, a=field), ["b", "e"])
        self.assertEqual(self.changes(left, right), [
            ("/a", "became_optional", False), ("/b", "became_required", True),
            ("/c", "property_removed", True), ("/d", "optional_property_added", False),
            ("/e", "required_property_added", True),
        ])

    def test_open_objects(self):
        open_schema = {"type": "object"}
        field = obj({"x": {"type": "integer"}}, extra=True)
        self.assertEqual(self.changes(open_schema, field), [("/x", "optional_property_added", True)])
        self.assertEqual(self.changes(field, open_schema), [("/x", "property_removed", False)])
        for a, b, breaks in ((open_schema, obj({}), True), (obj({}), open_schema, False)):
            self.assertEqual(self.changes(a, b), [("", "additional_properties_changed", breaks)])

    def test_nested_items_and_pointer(self):
        def schema(kind):
            return obj({"a/b": dict(type="array", items=obj({"~k": dict(type=kind)}))})
        for a, b, breaking in [
            ("integer", "number", False), ("number", "integer", True),
            ("boolean", "string", True), ("string", ["string", "null"], False),
            (["integer", "null"], "number", True),
        ]:
            with self.subTest(a=a, b=b):
                self.assertEqual(self.changes(schema(a), schema(b)), [
                    ("/a~1b/0/~0k", "type_changed", breaking)])
        self.assertEqual(self.changes(dict(type="array"), dict(type="array", items=dict(type="boolean"))),
                         [("/0", "type_changed", True)])

    def test_bounds(self):
        for kind, low, high in [
            ("string", "minLength", "maxLength"), ("array", "minItems", "maxItems"),
            ("number", "minimum", "maximum"), ("integer", "minimum", "maximum"),
        ]:
            loose = dict(type=kind)
            tight = {"type": kind, low: 2, high: 8}
            tighter = {"type": kind, low: 3, high: 7}
            with self.subTest(kind=kind):
                for a, b in ((loose, tight), (tight, tighter)):
                    self.assertEqual([x[2] for x in self.changes(a, b)], [True, True])
                    self.assertEqual([x[2] for x in self.changes(b, a)], [False, False])
        self.assertEqual(self.changes(dict(type="string"), dict(type="string", minLength=0)), [])

    def test_enums_defaults_and_docs(self):
        plain = dict(type="string")
        enum = dict(plain, enum=["x", "y"])
        self.assertEqual(self.changes(plain, enum), [("", "enum_added", True)])
        self.assertEqual(self.changes(enum, plain), [("", "enum_removed", False)])
        self.assertEqual(self.changes(enum, dict(plain, enum=["y", "x"], description="new")), [])
        self.assertEqual(self.changes(enum, dict(plain, enum=["y", "z"])), [
            ("", "enum_values_removed", True), ("", "enum_values_added", False)])
        nullable = dict(type=["null", "string"])
        self.assertEqual(self.changes(nullable, dict(nullable, default=None)), [("", "default_changed", False)])
        self.assertEqual(self.changes(dict(plain, default="a"), dict(plain, default="b")),
                         [("", "default_changed", False)])

    def test_repository_id_union(self):
        old = dict(type="array", items={"anyOf": [{"type": "integer"}, {"type": "string"}]})
        new = dict(type="array", items={"type": "integer"})
        def inputs(ids):
            return obj({"body": obj({"selected_repository_ids": ids})})
        path = "/body/selected_repository_ids/0"
        self.assertEqual(self.changes(inputs(old), inputs(new)), [(path, "branch_removed", True)])
        self.assertEqual(self.changes(inputs(new), inputs(old)), [(path, "branch_added", False)])

    def test_union_branch_types_and_bounds(self):
        def union(kind, length):
            return {"anyOf": [{"type": kind}, {"type": "string", "maxLength": length}]}
        old, new = union("number", 10), union("integer", 5)
        self.assertEqual(self.changes(old, new), [
            ("", "max_length_changed", True), ("", "type_changed", True)])
        self.assertEqual(self.changes(new, old), [
            ("", "max_length_changed", False), ("", "type_changed", False)])
        self.assertIn(("", "branch_removed", True), self.changes(old, union("boolean", 10)))

    def test_reordered_union_annotations_and_nested_changes(self):
        old = {"anyOf": [{"type": "string"}, obj({"tag": {"type": "string"}})]}
        new = deepcopy(old)
        new["anyOf"].reverse()
        new["anyOf"][0]["properties"]["tag"]["description"] = "updated"
        self.assertEqual(self.changes(old, new), [])
        new["anyOf"][0]["required"] = ["tag"]
        self.assertEqual(self.changes(old, new), [("/tag", "became_required", True)])

    def test_ambiguous_union_and_nullable(self):
        old = {"type": "integer"}
        split = {"anyOf": [dict(old, minimum=1), dict(old, maximum=0)]}
        self.assertEqual(self.changes(old, split), [("", "union_changed", True)])
        self.assertEqual(self.changes(split, {"anyOf": split["anyOf"][::-1]}), [])
        self.assertEqual(self.changes({"anyOf": [old, {"type": "null"}]},
                                      {"type": ["integer", "null"]}), [])

    def test_property_counts(self):
        loose = obj({})
        tight = dict(loose, minProperties=1, maxProperties=4)
        self.assertEqual(self.changes(loose, tight), [
            ("", "min_properties_changed", True), ("", "max_properties_changed", True)])
        self.assertEqual(self.changes(tight, loose), [
            ("", "min_properties_changed", False), ("", "max_properties_changed", False)])

    def test_new_contract_constraints(self):
        for key, value in [("uniqueItems", True), ("multipleOf", 2), ("pattern", "^ID"),
                           ("exclusiveMinimum", 1), ("const", False), ("not", {"const": "bad"}),
                           ("oneOf", [{"required": ["a"]}, {"required": ["b"]}]),
                           ("allOf", [{"required": ["a"]}])]:
            with self.subTest(key=key):
                self.assertTrue(self.changes({}, {key: value})[0][2])
                self.assertFalse(self.changes({key: value}, {})[0][2])
        mapped = obj({}, extra={"type": "integer"})
        self.assertTrue(self.changes(obj({}, extra=True), mapped)[0][2])
        self.assertFalse(self.changes(mapped, obj({}, extra=True))[0][2])
        self.assertTrue(self.changes(obj({"id": {"type": "string"}}), obj({"id": False}))[0][2])
        before = catalog(type="object")
        before["list"]["mediaType"] = "application/json"
        after = deepcopy(before)
        after["list"]["mediaType"] = "text/plain"
        self.assertEqual(compare(before, after)[0]["reason"], "media_type_changed")

    def test_documentation_and_union_siblings(self):
        a = {"type": "object", "oneOf": [{"required": ["x"]}, {"required": ["y"]}]}
        b = deepcopy(a)
        b["oneOf"].reverse()
        b["oneOf"][0]["description"] = "updated"
        self.assertEqual(self.changes(a, b), [])
        for key in ("oneOf", "anyOf"):
            obj1 = {"type": "object", key: [{"required": ["x"]}, {"required": ["y"]}]}
            self.assertTrue(self.changes(obj1, dict(obj1, required=["z"]))[0][2])
