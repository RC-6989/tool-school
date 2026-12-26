import json
import tempfile
import unittest
from pathlib import Path

from tool_school import data

SERVICES = Path(__file__).resolve().parents[1] / "services"


class DataTest(unittest.TestCase):
    def setUp(self):
        self.services = data.read_services(SERVICES)
        self.rows = data.generate(self.services, 42)
        self.ids = [row["id"] for row in self.rows]
        self.approved = data.review(self.services, self.rows, self.ids, "test")
        self.manifest = data.split(self.services, self.approved, 42)

    def test_generation_and_execution(self):
        self.assertEqual(self.rows, data.generate(self.services, 42))
        self.assertNotEqual(self.ids, [r["id"] for r in data.generate(self.services, 7)])
        for row in self.rows:
            service = self.services[row["family"]]
            target = row["target"]
            data.validate(service, target)
            if row["kind"] == "call":
                index = int(row["provenance"]["source"].split("/")[-1])
                self.assertEqual(data.execute(service, target), service["fixtures"][index]["result"])
            else:
                expected = "clarify" if row["kind"] == "ambiguous" else "no_tool"
                self.assertEqual(target, {"abstain": expected})
                with self.assertRaises(ValueError):
                    data.execute(service, target)

    def test_schema_profile(self):
        tool = self.services["cinema"]["tools"][0]
        for key, value in (("additionalProperties", True), ("required", []), ("$ref", "file://x")):
            original = tool["parameters"]
            tool["parameters"] = {**original, key: value}
            with self.assertRaises(ValueError):
                data.generate(self.services, 1)
            tool["parameters"] = original

    def test_arguments_strict(self):
        cinema = self.services["cinema"]
        for args in ({}, {"screening": 31, "x": 9}, {"screening": 31.0},
                     {"screening": "31"}, {"screening": 45}, {"screening": True}):
            with self.assertRaises(ValueError):
                data.execute(cinema, {"tool": "seats_left", "arguments": args})

    def test_review_gate(self):
        partial = data.review(self.services, self.rows, self.ids[:-1], "test")
        with self.assertRaisesRegex(ValueError, "approved"):
            data.split(self.services, partial, 42)
        with self.assertRaises(ValueError):
            data.review(self.services, self.rows, ["unknown"], "test")
        self.approved[0]["target"] = {"abstain": "invalid"}
        with self.assertRaises(ValueError):
            data.verify(self.services, self.approved, self.manifest)

    def test_split_and_manifest(self):
        manifest = self.manifest
        data.verify(self.services, self.approved, manifest)
        combined = manifest["train"] + manifest["validation"] + manifest["heldout"]
        self.assertCountEqual(combined, self.services)
        manifest["train"].extend(manifest["heldout"])
        with self.assertRaisesRegex(ValueError, "leakage"):
            data.verify(self.services, self.approved, manifest)

    def test_aliases_and_repeated_questions(self):
        cinema = self.services["cinema"]
        parcel = self.services["parcel"]
        cinema["no_tool"] = " " + parcel["no_tool"].upper()
        with self.assertRaisesRegex(ValueError, "duplicate question"):
            data.generate(self.services, 42)
        cinema["no_tool"] = "How are movies made?"
        parcel["tools"][0]["name"] = cinema["tools"][0]["name"]
        with self.assertRaisesRegex(ValueError, "duplicate tool"):
            data.generate(self.services, 42)

    def test_changed_fixture_invalidates_review(self):
        self.services["cinema"]["fixtures"][0]["result"] = 0
        with self.assertRaises(ValueError):
            data.verify(self.services, self.approved, self.manifest)

    def test_multiple_arguments_and_missing_fixture(self):
        cinema = self.services["cinema"]
        schema = cinema["tools"][1]["parameters"]
        schema["properties"]["section"] = {"type": "string", "enum": ["front", "back"]}
        schema["required"].append("section")
        for fixture in cinema["fixtures"][2:]:
            fixture["call"]["arguments"]["section"] = "front"
            fixture["template"] += " Section: {section}."
        rows = data.generate(self.services, 42)
        row = next(r for r in rows if r["id"] == "cinema-2")
        self.assertIn("Section: front.", row["question"])
        row["target"]["arguments"]["section"] = "back"
        data.validate(cinema, row["target"])
        with self.assertRaisesRegex(ValueError, "no fixture"):
            data.execute(cinema, row["target"])

    def test_import_rejects_invalid_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cinema.json"
            service = self.services["cinema"]
            for payload in (
                '{"version": 1, "version": 2}',
                json.dumps(dict(service, version=True)),
                json.dumps(dict(service, family="different")),
                json.dumps(dict(service, fixtures=[])),
                json.dumps(dict(service, fixtures=service["fixtures"] * 2)),
                json.dumps(dict(service, unknown="unsupported")),
                json.dumps(dict(service, fixtures=[
                    dict(item, result=float("nan")) for item in service["fixtures"]
                ])),
            ):
                path.write_text(payload, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "cinema.json"):
                    data.read_services(directory)

    def test_template_slots(self):
        cinema = self.services["cinema"]
        fixture = cinema["fixtures"][0]
        for template in ("Which movie?", "{film.__class__}", "{film} {bad}", "{{film}}"):
            fixture["template"] = template
            with self.assertRaises(ValueError):
                data.generate(self.services, 42)

        fixture["template"] = "Runtime of {film}?"
        fixture["call"]["arguments"]["film"] = "{film}"
        cinema["tools"][0]["parameters"]["properties"]["film"]["enum"][0] = "{film}"
        rows = data.generate(self.services, 42)
        self.assertIn("Runtime of {film}?", [row["question"] for row in rows])

    def test_execution_is_side_effect_free(self):
        cinema = self.services["cinema"]
        fixture = cinema["fixtures"][0]
        fixture["result"] = {"minutes": [95]}
        result = data.execute(cinema, fixture["call"])
        result["minutes"].clear()
        self.assertEqual(data.execute(cinema, fixture["call"]), {"minutes": [95]})

    def test_reject_malformed_actions(self):
        for action in (
            None, [], {"abstain": "maybe"}, {"abstain": "clarify", "arguments": {}},
            {"tool": "shell", "arguments": {}}, {"tool": "film_length", "arguments": None},
        ):
            with self.assertRaises(ValueError):
                data.validate(self.services["cinema"], action)

    def test_reject_invalid_approvals(self):
        for ids, reviewer in (([], "test"), (self.ids, "  "), (self.ids * 2, "test")):
            with self.assertRaises(ValueError):
                data.review(self.services, self.rows, ids, reviewer)
        self.assertTrue(all(r["review"]["status"] == "pending" for r in self.rows))
        self.approved[0]["review"]["reviewer"] = "other"
        with self.assertRaises(ValueError):
            data.verify(self.services, self.approved, self.manifest)

    def test_verify_integrity_and_partition(self):
        for rows in (self.rows, self.approved[:-1], self.approved[::-1], self.approved * 2):
            with self.assertRaises(ValueError):
                data.verify(self.services, rows, self.manifest)
        for change in (
            {"version": 2}, {"seed": False}, {"train": []},
            {"heldout": self.manifest["validation"]}, {"services_sha256": "changed"},
            {"rows_sha256": "changed"},
        ):
            with self.assertRaises(ValueError):
                data.verify(self.services, self.approved, dict(self.manifest, **change))
        self.approved[0]["provenance"]["source"] = "other"
        with self.assertRaises(ValueError):
            data.verify(self.services, self.approved, self.manifest)

    def test_minimum_families_and_order_independence(self):
        reversed_services = dict(reversed(list(self.services.items())))
        self.assertEqual(self.manifest, data.split(reversed_services, self.approved, 42))
        two = dict(list(self.services.items())[:2])
        rows = data.generate(two, 42)
        approved = data.review(two, rows, [r["id"] for r in rows], "test")
        with self.assertRaisesRegex(ValueError, "three families"):
            data.split(two, approved, 42)

    def test_import_unicode_and_depth_errors_include_filename(self):
        cinema = data.read_services(SERVICES)["cinema"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cinema.json"
            fixture = cinema["fixtures"][0]
            fixture["result"] = "🎬"
            path.write_text(json.dumps(cinema), encoding="utf-8")
            self.assertEqual(data.read_services(directory)["cinema"], cinema)
            for invalid in ("\ud800", {"\udfff": 1}, ["\udc00"]):
                fixture["result"] = invalid
                path.write_text(json.dumps(cinema), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "cinema.json: unpaired Unicode"):
                    data.read_services(directory)
            fixture["result"] = "nested"
            for depth in (80, 5000):
                nested = "[" * depth + "0" + "]" * depth
                path.write_text(json.dumps(cinema).replace('"nested"', nested), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "cinema.json: JSON nesting"):
                    data.read_services(directory)
        with self.assertRaisesRegex(ValueError, "unpaired Unicode"):
            data.review(self.services, self.rows, self.ids, "test\ud800")
