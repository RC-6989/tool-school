"""Consumer API and regressions for constraints found in published specifications."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from tool_school import Toolset, compat, contracts, openapi

SPEC = Path(__file__).resolve().parents[1] / "examples/github/2026-03-10.json"


def compile_body(schema, components=None):
    op = {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}
    spec = openapi.Spec({"components": {"schemas": components or {}}},
                        {"put": ("POST", "/records", {}, op)}, "test")
    return openapi.compile_tools(spec, ["put"])["put"]


class ToolsetTests(unittest.TestCase):
    def test_multiple_formats_and_allowlist(self):
        tools = Toolset.from_openapi(SPEC, ["repos/get"])
        args = {"path": {"owner": "org", "repo": "repo"}}
        for target in ("responses", "chat", "anthropic", "mcp"):
            definitions = tools.definitions(target)
            restored = Toolset(json.loads(json.dumps(definitions)))
            self.assertEqual(restored.names, ("repos_get",))
            restored.validate("repos_get", args)
            with self.assertRaisesRegex(ValueError, "unknown tool"):
                restored.validate("teams_create", args)
            with self.assertRaisesRegex(ValueError, "/path/repo"):
                restored.validate("repos_get", {"path": {"owner": "org"}})
        tools.definitions()[0]["parameters"].clear()
        with self.assertRaisesRegex(ValueError, "required"):
            tools.validate("repos_get", {})

    def test_whole_response_preflight(self):
        schema = {"type": "object", "properties": {"limit": {"type": "integer", "maximum": 50}},
                  "additionalProperties": False}
        tools = Toolset([{"name": "list", "inputSchema": schema}])
        schema.clear()
        good = {"type": "function_call", "name": "list", "arguments": '{"limit": 10}'}
        bad = dict(good, arguments='{"limit":"private"}')
        response = {"output": [good, bad]}
        with self.assertRaisesRegex(ValueError, "call 1: /limit") as error:
            tools.validate_response(response)
        self.assertNotIn("private", str(error.exception))
        with self.assertRaisesRegex(ValueError, "too many"):
            tools.validate_response(response, max_calls=1)
        with self.assertRaises(ValueError):
            tools.validate_response({"output": [dict(good, arguments='{"limit":1,"limit":2}')]})
        answer = {"role": "assistant", "content": "No action"}
        self.assertEqual(tools.validate_response(answer), [])
        with self.assertRaisesRegex(ValueError, "required"):
            tools.validate_response(answer, require_call=True)
        self.assertEqual(tools.validate_response({"output": [good]})[0]["arguments"], {"limit": 10})
        anthropic = {"content": [{"type": "tool_use", "name": "list", "input": {"limit": 2}}]}
        self.assertEqual(tools.validate_response(anthropic)[0]["arguments"], {"limit": 2})

    def test_invalid_definitions(self):
        entry = {"name": "read", "parameters": {"type": "object"}}
        for inputs in ([], [entry, entry], [dict(entry, inputSchema={})],
                       [dict(entry, type="computer")], [dict(entry, parameters={"type": "string"})],
                       [dict(entry, parameters={"$ref": "https://example.org/remote"})]):
            with self.assertRaises(ValueError):
                Toolset(inputs)

    def test_recursive_validation_after_export(self):
        ref = {"$ref": "#/components/schemas/Node"}
        node = {"type": "object", "properties": {
            "id": {"type": "integer"}, "children": {"type": "array", "items": ref}},
            "required": ["id"], "additionalProperties": False}
        tool = compile_body(ref, {"Node": node})
        schema = tool["parameters"]
        self.assertEqual(len(schema["$defs"]), 1)
        leaf = {"id": 3}
        root = leaf
        for i in range(12):
            root = {"id": i, "children": [root]}
        registry = Toolset(json.loads(json.dumps(openapi.definitions({"put": tool}, "chat"))))
        registry.validate("put", {"body": root})
        leaf["id"] = False
        with self.assertRaisesRegex(ValueError, "/children/0/id"):
            registry.validate("put", {"body": root})
        new = deepcopy(tool)
        next(iter(new["parameters"]["$defs"].values()))["required"].append("children")
        changes = compat.compare({"put": tool}, {"put": new})
        self.assertTrue(changes[0]["breaking"])

    def test_non_consuming_and_external_cycles(self):
        ref = {"$ref": "#/components/schemas/Node"}
        for body in (ref, {"oneOf": [ref]}, {"not": ref}, {"allOf": [ref]},
                     {"$ref": "https://example.org/never"}):
            with self.assertRaises(ValueError):
                compile_body(ref, {"Node": body})
        with self.assertRaisesRegex(ValueError, "cycle"):
            contracts.validate({"$ref": "#/$defs/n", "$defs": {"n": {"$ref": "#/$defs/n"}}}, {})

    def test_misplaced_limits_are_enforced_and_visible(self):
        for source, valid, invalid in [
            ({"type": "array", "maximum": 1}, [1], [1, 2]),
            ({"type": "number", "maxLength": 65535}, 80, 65536),
            ({"type": "string", "minimum": 2, "maxLength": 5}, "abc", "x"),
            ({"type": "string", "enum": [None, "role"]}, "role", None),
            ({"type": "object", "required": ["id"]}, {"id": "a"}, {}),
            ({"type": "array", "items": {"type": "string", "minItems": 1}}, ["a"], []),
            ({"type": "array", "items": {"type": "string", "uniqueItems": True}}, ["a"], ["a", "a"]),
        ]:
            snapshot = deepcopy(source)
            tool = compile_body(source)
            self.assertEqual(snapshot, source)
            self.assertTrue(tool["warnings"])
            contracts.validate(tool["parameters"], {"body": valid})
            with self.assertRaises(ValueError):
                contracts.validate(tool["parameters"], {"body": invalid})

    def test_unsatisfiable_closed_alternative_stays_forbidden(self):
        dead = {"type": "object", "additionalProperties": False, "required": ["name"]}
        tool = compile_body({"anyOf": [dead, {"type": "string"}]})
        self.assertIn("impossible", tool["warnings"][0]["reason"])
        contracts.validate(tool["parameters"], {"body": "ok"})
        for body in ({"name": "cannot pass"}, {}):
            with self.assertRaises(ValueError):
                contracts.validate(tool["parameters"], {"body": body})
        with self.assertRaisesRegex(ValueError, "no satisfiable"):
            compile_body({"anyOf": [dead]})
