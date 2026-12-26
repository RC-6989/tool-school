import json
import unittest
from pathlib import Path

from tool_school import data, evaluation, external, prompts


class ExternalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = data.read_services(Path(__file__).resolve().parents[1] / "services")
        drafts = data.generate(cls.services, 42)
        cls.rows = data.review(cls.services, drafts, [r["id"] for r in drafts], "test")
        cls.manifest = data.split(cls.services, cls.rows, 42)

    def setUp(self):
        self.args = (self.services, self.rows, self.manifest, "heldout")
        self.cases = external.export_cases(*self.args)
        self.responses = {case["id"]: {"base": "", "adapter": "{}"} for case in self.cases}

    def test_export_matches_blind_prompts(self):
        for split in ("heldout", "validation"):
            cases = external.export_cases(self.services, self.rows, self.manifest, split)
            expected = [
                {"id": r["id"], "messages": prompts.messages(self.services[r["family"]], r["question"])}
                for r in self.rows if r["family"] in self.manifest[split]
            ]
            self.assertEqual(json.loads(json.dumps(cases)), expected)
            self.assertEqual(len(cases), 6)

    def test_reject_unsafe_partitions(self):
        for plan, split in ((self.manifest, "train"), (self.manifest, "unknown"),
                            (dict(self.manifest, heldout=self.manifest["train"]), "heldout")):
            args = (self.services, self.rows, plan, split)
            with self.assertRaises(ValueError):
                external.export_cases(*args)
            with self.assertRaises(ValueError):
                external.predictor(*args, self.responses)

    def test_exact_coverage_and_types(self):
        first = self.cases[0]["id"]
        missing = self.responses.copy()
        del missing[first]
        for bad in ([], None, missing, dict(self.responses, extra=self.responses[first]),
                    {**missing, "substitute": self.responses[first]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                external.predictor(*self.args, bad)
        for pair in (None, [], "text", {"base": ""}, {"adapter": ""},
                     {"base": "", "adapter": "", "other": ""},
                     {"base": {}, "adapter": ""}, {"base": "", "adapter": False}):
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, first):
                external.predictor(*self.args, {**missing, first: pair})

    def test_replay_preserves_malformed_outputs_and_arm_order(self):
        for split in ("heldout", "validation"):
            families = self.manifest[split]
            responses = {
                r["id"]: {"base": "  bad " + r["id"] + "\n", "adapter": prompts.encode(r["target"])}
                for r in reversed(self.rows) if r["family"] in families
            }
            predict = external.predictor(self.services, self.rows, self.manifest, split, responses)
            run = evaluation.evaluate(self.services, self.rows, families, predict)
            evaluation.verify_scores(self.services, self.rows, families, run)
            for record in run["records"]:
                self.assertEqual(record["base"]["raw"], responses[record["example"]["id"]]["base"])
                self.assertTrue(record["base"]["error"].startswith("parse:"))
                self.assertTrue(record["adapter"]["metrics"]["task_success"])

    def test_prompt_and_response_integrity(self):
        predict = external.predictor(*self.args, self.responses)
        case = self.cases[0]
        self.responses[case["id"]]["base"] = "edited"
        self.assertEqual(predict(case["messages"], False), "")
        with self.assertRaises(ValueError):
            predict(case["messages"], 1)
        with self.assertRaises(ValueError):
            predict(case["messages"][1:], True)
