"""Check the CLI as a subprocess, with site packages disabled."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = sorted((ROOT / "examples/github").glob("*.json"))


def call(value):
    return {"name": "teams_create", "arguments": {"path": {"org": "test"},
            "body": {"name": "qa", "permission": value}}}


class CLITest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, "-B", "-S", "-m", "tool_school", *args],
                              text=True, capture_output=True, cwd=ROOT)
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout[:400]))
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stderr if code == 2 and proc.stderr else proc.stdout

    def write(self, name, *rows):
        path = self.root / name
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
        return path

    def test_api_build(self):
        self.assertIn("teams/create\tPOST\t/orgs/{org}", self.cli("catalog", OLD))
        for target, field in [("chat", "parameters"), ("responses", "parameters"),
                              ("mcp", "inputSchema"), ("anthropic", "input_schema")]:
            tool, = json.loads(self.cli("build", OLD, "-o", "repos/get", "--format", target))
            fn = tool.get("function", tool)
            self.assertEqual("repos_get", fn["name"])
            self.assertEqual(["owner", "repo"], fn[field]["properties"]["path"]["required"])
        self.assertIn("unknown operation", self.cli("build", NEW, "-o", "nope", code=2))

    def test_deployed_input_migration(self):
        self.assertIn("3/3 operations checked, 2 breaking changes", self.cli("diff", OLD, NEW, "--all", code=1))
        self.cli("diff", OLD, NEW, "-o", "repos/get")
        self.cli("diff", NEW, OLD, "--all")
        export = self.write("calls", {"id": "1", "calls": [call("pull")]},
                            {"id": "2", "calls": [call("invalid-private")]}, {"id": "3", "calls": []})
        result = self.cli("diff", OLD, NEW, "--all", "--calls", export, "--json", code=1)
        self.assertNotIn("invalid-private", result)
        report = json.loads(result)
        self.assertEqual(report["changes"][1]["path"], "/body/permission")
        impact = report["impact"]
        self.assertEqual([impact[k] for k in ("records", "calls", "previously_valid", "newly_invalid")],
                         [3, 2, 1, 1])
        self.assertFalse(impact["failures"][1]["newly_invalid"])

    def test_ref_restrictions_and_partial_coverage(self):
        source = json.loads(OLD.read_text())
        for ref in ["#/components/parameters/org", "file:///secret", "https://example.org", "#/missing"]:
            source["components"]["parameters"]["org"] = {"$ref": ref}
            invalid = self.write("invalid", source)
            self.cli("build", invalid, "-o", "teams/create", code=2)
        report = json.loads(self.cli("diff", OLD, invalid, "--all", "--json", code=2))
        self.assertEqual(report["checked"], 1)
        self.assertIn("teams/create", report["unsupported"])
        self.cli("diff", OLD, invalid, "-o", "teams/create", code=2)
        self.cli("build", invalid, "-o", "repos/get")

    def test_inherited_parameters_override_and_name_collisions(self):
        op = {"operationId": "read/items", "parameters": [
            {"name": "q", "in": "query", "schema": {"type": "integer"}, "required": True}]}
        paths = {"/a": {"get": op, "parameters": [{"name": "q", "in": "query", "schema": {"type": "string"}}]},
                 "/b": {"get": {"operationId": "read_items"}}}
        doc = self.write("spec", {"openapi": "3.1.0", "paths": paths})
        self.cli("build", doc, "-o", "read/items", "-o", "read_items", code=2)
        report = json.loads(self.cli("catalog", doc, "--check", "--json", code=2))
        self.assertEqual(report["compiled"], 0)
        self.assertEqual(len(report["unsupported"]), 2)
        result = json.loads(self.cli("build", doc, "-o", "read/items"))[0]["parameters"]
        self.assertEqual(result["required"], ["query"])
        self.assertEqual(result["properties"]["query"]["properties"]["q"]["type"], "integer")

    def test_native_recording_validation(self):
        item = call("push")
        response = {"content": [{"type": "tool_use", "name": item["name"], "input": item["arguments"]}]}
        path = self.write("native", {"id": "1", "response": response})
        self.cli("validate", OLD, path, "-o", "teams/create")
        self.assertIn("/body/permission", self.cli("validate", NEW, path, "-o", "teams/create", code=1))
        path = self.write("empty", {"id": "1", "calls": []})
        self.assertIn("no calls", self.cli("validate", NEW, path, "-o", "teams/create", code=1))

    def test_regression_hidden_by_net_score(self):
        expected = self.write("ref", {"id": "a&b", "group": "A", "calls": [call("pull")]},
                              {"id": "z", "group": "B", "calls": []})
        old = self.write("before", {"id": "z", "calls": [call("pull")]},
                         {"id": "a&b", "calls": [call("pull")]})
        now = self.write("after", {"id": "z", "calls": []}, {"id": "a&b", "calls": [call("private-value")]})
        report, suite = self.root / "out/result.json", self.root / "out/report.xml"
        args = ("compare", expected, now, "--baseline", old)
        text = self.cli(*args, "--json", report, "--junit", suite, code=1)
        self.assertNotIn("private-value", text + report.read_text() + suite.read_text())
        data = json.loads(report.read_text())
        self.assertEqual(data["groups"]["A"]["regressions"], 1)
        self.assertEqual(data["groups"]["B"]["fixes"], 1)
        self.assertEqual(ET.parse(suite).find("testcase").get("name"), "a&b")
        self.assertIn("/0/arguments/body/permission", text)
        self.assertIn("private-value", self.cli(*args, "--show-values", "--max-regressions", "1"))
        self.cli(*args, "--max-regressions", "1", "--max-failures", "0", code=1)

    def test_batch_missing_and_invalid_records(self):
        ref = self.write("ref", *[{"id": k, "calls": []} for k in "abcd"])
        recorded = self.write("batch",
                              {"custom_id": "a", "response": {"status_code": 200, "body":
                               {"choices": [{"message": {"content": "ok"}}]}}},
                              {"custom_id": "b", "error": {"message": "sensitive"}, "response": None},
                              {"id": "c", "response": {"output": []}})
        report = self.root / "report"
        self.cli("compare", ref, recorded, "--json", report, "--max-failures", "4", code=1)
        self.assertNotIn("sensitive", report.read_text())
        result = json.loads(report.read_text())
        self.assertEqual([r["status"] for r in result["cases"]], ["passed", "invalid", "invalid", "missing"])
        self.assertEqual(result["summary"]["failed"], 3)
        self.cli("compare", ref, ref, "--baseline", recorded, code=2)

    def test_invalid_inputs_and_destinations(self):
        row = {"id": "x", "calls": []}
        ref = self.write("ref", row)
        for rows in [[], [row, row], [{"id": "y", "calls": []}], [{"id": "x", "calls": [None]}]]:
            self.cli("compare", ref, self.write("candidate", *rows), code=2)
        bad = self.root / "malformed"
        bad.write_bytes(b'{"id":"a","id":"sensitive","calls":[]}')
        self.assertNotIn("sensitive", self.cli("compare", ref, bad, code=2))
        self.cli("compare", ref, ref, "--json", ref, code=2)
        self.cli("compare", ref, ref, "--junit", bad, "--json", bad, code=2)
        alias = self.root / "alias"
        alias.symlink_to(ref)
        self.cli("compare", ref, ref, "--json", alias, code=2)
        self.assertEqual(json.loads(ref.read_text()), row)

    def test_previous_coverage_gap(self):
        self.assertIn("3/3 operations compiled", self.cli("catalog", OLD, "--check"))
        name = "dependabot/create-or-update-org-secret"
        args = {"path": {"org": "test", "secret_name": "TEST"},
                "body": {"visibility": "selected", "selected_repository_ids": ["123"]}}
        row = {"id": "case-1", "calls": [{"name": name.replace("/", "_"), "arguments": args}]}
        file = self.write("calls", row)
        self.cli("validate", OLD, file, "-o", name)
        result = json.loads(self.cli("diff", OLD, NEW, "-o", name, "--calls", file, "--json", code=1))
        self.assertEqual(result["impact"]["newly_invalid"], 1)
        self.assertEqual(result["changes"][0]["reason"], "branch_removed")
        args["body"]["selected_repository_ids"] = [123]
        self.cli("validate", NEW, self.write("calls", row), "-o", name)

    def test_media_types_and_parameter_annotations(self):
        for media, schema, valid, invalid in [
            ("text/plain", {"type": "string"}, "markdown", 7),
            ("application/octet-stream", {"type": "string", "format": "binary"}, "YWJj", "%"),
            ("application/x-www-form-urlencoded", {"type": "object", "properties": {"id": {"type": "integer"}}},
             {"id": 8}, {"id": "8"}),
            ("multipart/form-data", {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}},
             {"file": "YWJj"}, {"file": "?"}),
        ]:
            params = [{"in": "path", "name": "key", "required": True,
                       "schema": {"type": "integer", "readOnly": True}},
                      {"in": "header", "name": "Feature-Flags", "schema": {"type": "string"}}]
            op = {"operationId": "send", "parameters": params,
                  "requestBody": {"required": True, "content": {media: {"schema": schema}}}}
            doc = self.write("spec", {"openapi": "3.0.3", "paths": {"/{key}": {"post": op}}})
            tool = json.loads(self.cli("build", doc, "-o", "send", "--format", "contract"))["send"]
            self.assertEqual(tool["mediaType"], media)
            for body, code in [(valid, 0), (invalid, 1)]:
                args = {"path": {"key": 10}, "header": {"Feature-Flags": "flag"}, "body": body}
                row = {"id": "test", "calls": [{"name": "send", "arguments": args}]}
                self.cli("validate", doc, self.write("calls", row), "-o", "send", code=code)

    def test_documented_examples_are_checked_without_exposing_values(self):
        media = {"schema": {"type": "string", "pattern": "^a"}, "examples": {
            "ok": {"value": "abc"}, "bad": {"value": "private-input"},
            "external": {"externalValue": "https://example.org/"}}}
        op = {"requestBody": {"content": {"text/plain": media}}}
        spec = self.write("spec", {"openapi": "3.0.3", "paths": {"/notes": {"post": op}}})
        result = self.cli("catalog", spec, "--check", "--examples", "--json", code=1)
        self.assertNotIn("private-input", result)
        examples = json.loads(result)["examples"]
        self.assertEqual(examples["checked"], 2)
        self.assertEqual(examples["passed"], 1)
        self.assertEqual(examples["failures"][0]["example"], "bad")
        self.cli("catalog", spec, "--examples", code=2)
        self.cli("catalog", OLD, "--check", "--examples", code=1)

    def test_native_definition_validation(self):
        tools = self.write("tools", [{"name": "read", "inputSchema": {"type": "object",
                            "required": ["id"], "properties": {"id": {"type": "integer"}}}}])
        row = {"id": "case-1", "calls": [{"name": "read", "arguments": {"id": 3}}]}
        calls = self.write("calls", row)
        self.cli("validate", tools, calls, "--definitions")
        row["calls"][0]["arguments"]["id"] = True
        self.assertIn("/id", self.cli("validate", tools, self.write("bad", row), "--definitions", code=1))
        self.cli("validate", tools, calls, "--definitions", "-o", "read", code=2)

    def test_warning_gate_across_commands(self):
        schema = {"type": "array", "maximum": 3}
        op = {"operationId": "post", "requestBody": {"content": {"application/json": {"schema": schema}}}}
        spec = self.write("spec", {"openapi": "3.0.3", "paths": {"/": {"post": op}}})
        strict = "--fail-on-warning"
        result = json.loads(self.cli("catalog", spec, "--check", "--json", strict, code=1))
        self.assertEqual(result["compiled"], 1)
        self.assertIn("post", result["warnings"])
        self.assertEqual(self.cli("build", spec, "-o", "post", strict, code=1), "")
        self.cli("diff", spec, spec, "--all", strict, code=1)
        calls = self.write("calls", {"id": "1", "calls": [{"name": "post", "arguments": {"body": []}}]})
        self.cli("validate", spec, calls, "-o", "post", strict, code=1)
