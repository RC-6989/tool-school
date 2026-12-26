"""Compare the standalone classic browser script with the Python scorer."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tool_school import data, evaluation

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DRIVER = """
const fs = require("fs");
const vm = require("vm");
const scope = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), scope);
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(cases.map(args => scope.scoreCall(...args))));
"""


@unittest.skipUnless(NODE, "Node.js unavailable")
class BrowserScorerTests(unittest.TestCase):
    def setUp(self):
        self.services = data.read_services(ROOT / "services")
        self.service = self.services["cinema"]
        self.target = self.service["fixtures"][2]["call"]

    def parity(self, cases):
        run = subprocess.run(
            [NODE, "-e", DRIVER, str(ROOT / "tool_school/web/scorer.js")],
            input=json.dumps(cases), text=True, capture_output=True, timeout=15, check=True,
        )
        records = json.loads(run.stdout)
        self.assertEqual(len(records), len(cases))
        for args, actual in zip(cases, records):
            with self.subTest(target=args[1], raw=args[2][:120]):
                expected = evaluation.score(*args)
                # Native JSON syntax diagnostics differ across engines.
                if (expected["error"] or "").startswith("parse:"):
                    self.assertTrue(actual["error"].startswith("parse:"))
                    if "duplicate JSON key" not in expected["error"]:
                        actual["error"] = expected["error"]
                self.assertEqual(actual, expected)

    def test_every_target_against_all_family_actions(self):
        rows = data.generate(self.services, 42)
        self.parity([
            (self.services[a["family"]], a["target"], json.dumps(b["target"]))
            for a in rows for b in rows if a["family"] == b["family"]
        ])

    def test_order_support_cases(self):
        services = data.read_services(ROOT / "samples/support/services")
        rows = data.generate(services, 42)
        self.parity([(services["orders"], row["target"], json.dumps(other["target"]))
                     for row in rows for other in rows])

    def test_invalid_actions_and_duplicate_keys(self):
        inputs = [
            "", "null", "[]", "42", "not JSON", "{}", "{}{}", "[] trailing", '{"x":NaN}',
            '{"x":1e400}', '{"abstain":"guess"}', '{"abstain":"no_tool","tool":null}',
            '{"tool":"constructor","arguments":{}}', '{"tool":"seats_left","arguments":null}',
            '{"tool":"seats_left","arguments":{"screening":31,"__proto__":{}}}',
            '{"tool":"seats_left","tool":"seats_left","arguments":{"screening":31}}',
            r'{"tool":"seats_left","arguments":{"screening":0,"screen\u0069ng":31}}',
            '{"nested":[{"x":1,"x":2}]}', '{"nested":[{"x":1},{"x":2}]}',
            '{"__proto__":1,"__proto__":2}', '{"arguments":{},"tool":"seats_left"}',
        ]
        inputs.extend('{"tool":"seats_left","arguments":{"screening":' + value + '}}'
                      for value in ("31", "31.0", "3.1e1", "31E+0", "true", '"31"', "44", "031", "[]"))
        self.parity([(self.service, self.target, raw) for raw in inputs])

    def test_multi_argument_escaped_string_and_unmapped_value(self):
        schema = self.service["tools"][1]["parameters"]
        label = 'screen "x": {1e400} \\ 🎞'
        schema["properties"]["room"] = {"type": "string", "enum": [label, "other"]}
        schema["required"].append("room")
        for fixture in self.service["fixtures"][2:]:
            fixture["call"]["arguments"]["room"] = label
            fixture["template"] += " Room {room}."
        self.service["fixtures"][2]["result"] = {"count": 0, "notes": [None, False]}
        self.parity([
            (self.service, self.target, json.dumps({
                "arguments": {"room": room, "screening": 31}, "tool": "seats_left",
            }, ensure_ascii=ascii_only))
            for room in (label, "other") for ascii_only in (True, False)
        ])
