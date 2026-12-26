"""Offline scorer diagnostics against reviewed synthetic fixtures."""
import unittest
from pathlib import Path

from tool_school import data, diagnostics, evaluation
from tool_school.prompts import encode


class DiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.services = data.read_services(Path(__file__).resolve().parents[1] / "services")
        self.cinema = self.services["cinema"]

    def dataset(self, seed=42):
        rows = data.generate(self.services, seed)
        rows = data.review(self.services, rows, [r["id"] for r in rows], "test")
        return rows, data.split(self.services, rows, seed)

    def test_outcome_taxonomy(self):
        first, sibling, other = [f["call"] for f in self.cinema["fixtures"][:3]]
        clarify = {"abstain": "clarify"}
        self.cinema["tools"][0]["parameters"]["properties"]["film"]["enum"].append("Lost")
        for expected, target, raw in (
            ("Pass", first, encode(first)),
            ("Pass", clarify, encode(clarify)),
            ("Invalid JSON", first, "{"),
            ("Invalid schema", first, "{}"),
            ("Execution error", first, encode(dict(first, arguments={"film": "Lost"}))),
            ("Wrong reason", clarify, encode({"abstain": "no_tool"})),
            ("Unexpected call", clarify, encode(first)),
            ("Missed call", first, encode(clarify)),
            ("Wrong tool", first, encode(other)),
            ("Wrong arguments", first, encode(sibling)),
        ):
            with self.subTest(expected=expected):
                result = evaluation.score(self.cinema, target, raw)
                self.assertEqual(diagnostics.outcome(result, target), expected)

    def test_breakdown_separates_inference_from_parse_by_arm(self):
        def predict(messages, adapter):
            if adapter:
                raise RuntimeError("offline test")
            return ""

        rows, _ = self.dataset()
        run = evaluation.evaluate(self.services, rows, ["cinema"], predict)
        self.assertEqual(diagnostics.breakdown(run["records"]), {
            "base": {"Invalid JSON": 6}, "adapter": {"Inference error": 6},
        })

    def test_controls_and_reproducible_counts(self):
        rows, manifest = self.dataset()
        report = diagnostics.probe(self.services, rows, manifest)
        self.assertEqual(report["manifest"], manifest)
        self.assertEqual(report["protocol"], "single-argument-swap-v1")
        self.assertEqual(report, diagnostics.probe(self.services, *self.dataset()))
        reseeded = diagnostics.probe(self.services, *self.dataset(7))
        self.assertEqual(report["cases"], reseeded["cases"])
        self.assertEqual(report["by_family"], reseeded["by_family"])
        self.assertEqual(set(report["by_family"]), set(self.services))
        for counts in report["by_family"].values():
            self.assertEqual(counts["eligible"], 4)
            self.assertEqual(counts["skipped"], 0)
            self.assertEqual(dict(counts["control"]), {"schema": 4, "executed": 4, "task": 4})
            self.assertEqual(dict(counts["mutation"]), {"schema": 4, "executed": 4, "task": 0})
        targets = {r["id"]: r["target"] for r in rows if r["kind"] == "call"}
        self.assertEqual([c["id"] for c in report["cases"]], sorted(targets))
        for case in report["cases"]:
            self.assertEqual(case["control"]["call"], targets[case["id"]])
            self.assertEqual(case["control"]["outcome"], "Pass")
            self.assertEqual(case["mutation"]["outcome"], "Wrong arguments")

    def test_multi_argument_swap_skips_two_changes_and_ignores_result_collisions(self):
        schema = self.cinema["tools"][0]["parameters"]
        schema["properties"]["edition"] = {"type": "integer", "enum": [1, 2, 3]}
        schema["required"].append("edition")
        fixtures = self.cinema["fixtures"]
        for edition, fixture in enumerate(fixtures[:2], 1):
            fixture["call"]["arguments"]["edition"] = edition
            fixture["template"] += " Edition {edition}."
        # Blaze 1 and Summit 2 differ twice. Only Blaze 3 can replace Blaze 1.
        third = {"tool": "film_length", "arguments": {"film": "Blaze", "edition": 3}}
        fixtures.append(dict(fixtures[0], call=third))
        self.assertEqual(diagnostics.alternative(fixtures[0]["call"], self.cinema), third)
        self.assertIsNone(diagnostics.alternative(fixtures[1]["call"], self.cinema))
        report = diagnostics.probe(self.services, *self.dataset())
        group = report["by_family"]["cinema"]
        self.assertEqual((group["eligible"], group["skipped"]), (4, 1))
        cases = {c["id"]: c for c in report["cases"]}
        self.assertNotIn("cinema-1", cases)
        case = cases["cinema-0"]
        self.assertEqual(case["mutation"]["result"], case["control"]["result"])
        self.assertEqual(case["mutation"]["checks"], {"schema": True, "executed": True, "task": False})

    def test_probe_rejects_changed_manifest(self):
        rows, manifest = self.dataset()
        manifest["train"].extend(manifest["heldout"])
        with self.assertRaises(ValueError):
            diagnostics.probe(self.services, rows, manifest)
