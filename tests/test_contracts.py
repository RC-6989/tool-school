import unittest

from tool_school.contracts import normalize, validate


class ContractTests(unittest.TestCase):
    def test_types(self):
        for kind, valid, invalid in (
            ("integer", [1, -1], [True, 1.0, "1"]),
            ("number", [1, 1.5], [False, "1", float("inf"), float("nan")]),
            ("boolean", [True, False], [1, 0, "true"]),
            ("string", ["", "abc"], [42, False, {}]),
        ):
            schema = normalize({"type": kind})
            for value in valid:
                self.assertIsNone(validate(schema, value))
            for value in invalid + [None]:
                with self.subTest(kind=kind, value=value), self.assertRaises(ValueError):
                    validate(schema, value)

    def test_nullable_and_enum_intersection(self):
        a = normalize({"type": "integer", "nullable": True, "enum": [None, 1]})
        b = normalize({"type": ["null", "integer"], "enum": [None, 1]})
        self.assertEqual(a, b)
        self.assertEqual(a["type"], ["integer", "null"])
        validate(a, None)
        validate(a, 1)
        for value in (True, 1.0, 2):
            with self.assertRaises(ValueError):
                validate(a, value)
        with self.assertRaisesRegex(ValueError, "enum"):
            validate(normalize(dict(a, enum=[1])), None)

    def test_annotations_and_defaults(self):
        source = {"type": "string", "format": "email", "description": "Label", "x-meta": 5,
                  "example": "sample", "default": "unset"}
        schema = normalize(source)
        self.assertEqual(schema, {"type": "string", "format": "email", "description": "Label",
                                  "default": "unset"})
        validate(schema, "not an email")
        self.assertIn("example", source)
        required = normalize({"type": "object", "properties": {"label": source}, "required": ["label"]})
        with self.assertRaisesRegex(ValueError, "/label: missing required"):
            validate(required, {})

    def test_nested_pointer_bounds_and_additional_properties(self):
        item = {"type": "object", "properties": {"a~/b": {"type": "number", "minimum": -1, "maximum": 2}},
                "required": ["a~/b"]}
        schema = normalize({"type": "object", "additionalProperties": False, "properties": {
            "lines": {"type": "array", "items": item, "minItems": 1, "maxItems": 2}
        }})
        self.assertEqual(schema, normalize(schema))
        validate(schema, {"lines": [{"a~/b": -1, "extra": {"x": [None]}}, {"a~/b": 2}]})
        for value, reason in (
            ({"lines": [{}]}, "/lines/0/a~0~1b: missing required property"),
            ({"lines": [{"a~/b": "PRIVATE"}]}, "/lines/0/a~0~1b: expected number"),
            ({"lines": [{"a~/b": -2}]}, "/lines/0/a~0~1b: below minimum"),
            ({"lines": [{"a~/b": 3}]}, "/lines/0/a~0~1b: above maximum"),
            ({"lines": []}, "/lines: below minItems"),
            ({"lines": [{}, {}, {}]}, "/lines: above maxItems"),
            ({"extra": "PRIVATE"}, "/extra: unexpected property"),
        ):
            with self.subTest(reason=reason), self.assertRaises(ValueError) as error:
                validate(schema, value)
            self.assertEqual(str(error.exception), reason)

    def test_string_length(self):
        schema = normalize({"type": "string", "minLength": 1, "maxLength": 2})
        validate(schema, "🎞")
        validate(schema, "ab")
        for value in ("", "PRIVATE"):
            with self.assertRaises(ValueError) as error:
                validate(schema, value)
            self.assertNotIn("PRIVATE", str(error.exception))

    def test_complex_enum_and_detached_output(self):
        source = {"type": "object", "enum": [{"items": [True]}]}
        schema = normalize(source)
        source["enum"][0]["items"].clear()
        validate(schema, {"items": [True]})
        with self.assertRaisesRegex(ValueError, "enum"):
            validate(schema, {"items": [1]})

    def test_malformed_or_unsupported(self):
        for spec in (
            None, {"$ref": "#/components/schemas/A"}, {"oneOf": []},
            {"type": "string", "pattern": "(PRIVATE"}, {"type": ["integer", "string"]},
            {"type": ["null", "null"]}, {"type": "integer", "nullable": 1},
            {"type": "array", "uniqueItems": 1}, {"type": "array", "items": True},
            {"type": "number", "minimum": True}, {"type": "number", "maximum": float("inf")},
            {"type": "integer", "minimum": 3, "maximum": 2}, {"type": "string", "minLength": -1},
            {"type": "object", "additionalProperties": 1}, {"type": "object", "required": ["x", "x"]},
            {"type": "object", "properties": {"x": {"type": "boolean", "unknown": True}}},
            {"type": "object", "required": ["x"], "additionalProperties": False},
            {"type": "number", "enum": [1, 1.0]}, {"type": "integer", "enum": [False]},
            {"type": "string", "enum": []}, {"type": "boolean", "minItems": 0},
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError) as error:
                normalize(spec)
            self.assertNotIn("PRIVATE", str(error.exception))

    def test_nullable_one_of_becomes_any_of(self):
        choices = [{"type": "string"}, {"type": "integer"}]
        schema = normalize({"oneOf": choices, "nullable": True, "description": "Milestone", "default": None})
        self.assertEqual(schema, {"anyOf": choices + [{"type": "null"}],
                                  "description": "Milestone", "default": None})
        self.assertEqual(normalize(schema), schema)
        for value in ("v1", 1, None):
            validate(schema, value)
        for value in (True, 1.0, {}, []):
            with self.assertRaisesRegex(ValueError, "anyOf"):
                validate(schema, value)

    def test_nested_union_preserves_specific_failure(self):
        schema = normalize({"type": "array", "items": {"oneOf": [
            {"type": "string"}, {"type": "object", "properties": {
                "id": {"anyOf": [{"type": "string"}, {"type": "integer", "minimum": 1}]}
            }, "required": ["id"]},
        ]}})
        validate(schema, ["bug", {"id": 3}, {"id": "name"}])
        with self.assertRaisesRegex(ValueError, "/1/id: below minimum"):
            validate(schema, ["bug", {"id": 0}])
        with self.assertRaisesRegex(ValueError, "/0/id: missing required"):
            validate(schema, [{}])

    def test_union_overlap_and_siblings(self):
        text = {"type": "string"}
        for options in (
            [text, text], [{"type": "integer"}, {"type": "number"}],
            [{"type": ["integer", "null"]}, {"type": "string", "nullable": True}],
            [{"anyOf": [text, {"type": "array", "items": text}]}, text],
        ):
            schema = normalize({"oneOf": options})
            self.assertIn("oneOf", schema)
        schema = normalize({"oneOf": [{"type": "integer"}, {"type": "number"}]})
        validate(schema, 1.5)
        with self.assertRaisesRegex(ValueError, "oneOf"):
            validate(schema, 1)
        for spec in ({"anyOf": None}, {"anyOf": []}, {"oneOf": [text], "pattern": "(PRIVATE"}):
            with self.assertRaises(ValueError):
                normalize(spec)
        schema = normalize({"anyOf": [dict(text, minLength=5), dict(text, maxLength=2)]})
        validate(schema, "a")
        validate(schema, "ABCDE")
        with self.assertRaisesRegex(ValueError, "anyOf"):
            validate(schema, "abc")

    def test_property_count_includes_extra_keys(self):
        spec = {"type": "object", "minProperties": 1, "maxProperties": 2}
        schema = normalize(spec)
        validate(schema, {"a": 1})
        validate(schema, {"a": 1, "b": None})
        with self.assertRaisesRegex(ValueError, "minProperties"):
            validate(schema, {})
        with self.assertRaisesRegex(ValueError, "maxProperties"):
            validate(schema, {"a": 1, "b": 2, "c": 3})
        for bad in (-1, True, 0.5, 3):
            with self.assertRaises(ValueError):
                normalize(dict(spec, minProperties=bad))

    def test_exclusive_object_alternatives_with_shared_rules(self):
        schema = normalize({"type": "object", "required": ["name"], "properties": {
            "name": {"type": "string", "pattern": "^[a-z]+$"},
            "id": {"type": "integer"}, "slug": {"type": "string"}},
            "additionalProperties": False, "oneOf": [{"required": ["id"]}, {"required": ["slug"]}]})
        validate(schema, {"name": "a", "id": 1})
        validate(schema, {"name": "a", "slug": "ref"})
        for args in ({"name": "a"}, {"id": 1}, {"name": "A", "id": 1},
                     {"name": "a", "id": 1, "slug": "ref"}):
            with self.assertRaises(ValueError):
                validate(schema, args)

    def test_maps_read_only_and_unique_items(self):
        schema = normalize({"type": "object", "required": ["id"], "properties": {
            "id": {"type": "integer", "readOnly": True}},
            "additionalProperties": {"type": "array", "uniqueItems": True, "items": {}}})
        validate(schema, {"a": [True, 1]})
        for args in ({"id": 3}, {"x": 1}, {"a": [1, 1.0]}, {"a": [{"x": [1]}, {"x": [1]}]}):
            with self.assertRaises(ValueError):
                validate(schema, args)

    def test_intersection_negation_and_bounds(self):
        schema = normalize({"allOf": [{"type": "number", "minimum": 0, "exclusiveMinimum": True},
                                     {"multipleOf": 0.1, "exclusiveMaximum": 1}],
                            "not": {"const": 0.2}})
        validate(schema, 0.3)
        for value in (0, 0.2, 0.32, 1, True):
            with self.assertRaises(ValueError):
                validate(schema, value)

    def test_pattern_limits_do_not_make_negation_pass(self):
        with self.assertRaisesRegex(ValueError, "oversized"):
            validate(normalize({"not": {"type": "string", "pattern": "x"}}), "x" * 65537)
