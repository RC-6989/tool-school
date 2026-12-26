import unittest
from pathlib import Path

from tool_school import data, evaluation, prompts, report


class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = data.read_services(Path(__file__).resolve().parents[1] / "services")
        cls.service = cls.services["cinema"]
        cls.target = cls.service["fixtures"][2]["call"]

    def test_malformed_never_salvaged(self):
        for raw in ("", "[]", "null", "text {}", "{}{}", '{"x":NaN}', '{"a":1e400}',
                    '{"arguments":{"x":1,"x":2}}', '~~~json\n{}\n~~~', "[" * 2000):
            with self.subTest(raw=raw):
                record = evaluation.score(self.service, self.target, raw)
                self.assertTrue(record["error"].startswith("parse:"))
                self.assertFalse(record["metrics"]["schema_valid"])
                self.assertNotIn("result", record)

    def test_valid_but_wrong_call_executes_and_fails(self):
        wrong = self.service["fixtures"][3]["call"]
        result = evaluation.score(self.service, self.target, prompts.encode(wrong))
        self.assertEqual(result["result"], 15)
        self.assertEqual(result["metrics"], dict(tool_choice=True, arguments=False,
                                               schema_valid=True, task_success=False,
                                               abstention=None))

    def test_invalid_argument_still_identifies_tool(self):
        raw = '{"tool":"seats_left","arguments":{"screening":"31"}}'
        record = evaluation.score(self.service, self.target, raw)
        self.assertTrue(record["metrics"]["tool_choice"])
        self.assertFalse(record["metrics"]["schema_valid"])
        self.assertNotIn("result", record)

    def test_abstention_reason(self):
        for reason in ("clarify", "no_tool"):
            for reply in ("clarify", "no_tool"):
                record = evaluation.score(self.service, {"abstain": reason},
                                          prompts.encode({"abstain": reply}))
                self.assertEqual(record["metrics"]["abstention"], reason == reply)
                self.assertEqual(record["metrics"]["task_success"], reason == reply)
                self.assertIsNone(record["metrics"]["tool_choice"])
                self.assertNotIn("result", record)

    def test_identical_blind_prompts_and_denominators(self):
        seen = []

        def predict(messages, adapter):
            seen.append((messages, adapter))
            return '{"abstain":"no_tool"}'

        rows = data.generate(self.services, 42)
        result = evaluation.evaluate(self.services, rows, ["cinema", "weather"], predict)
        self.assertEqual(len(seen), 24)
        for (left, base), (right, adapter) in zip(seen[::2], seen[1::2]):
            self.assertEqual(left, right)
            self.assertNotEqual(base, adapter)
            self.assertNotIn("fixtures", left[0]["content"])
            self.assertNotIn("result", left[0]["content"])
        self.assertEqual(result["overall"]["base"]["tool_choice"]["total"], 8)
        self.assertEqual(result["overall"]["adapter"]["abstention"], {"correct": 2, "total": 4})
        for summary in result["by_family"].values():
            self.assertEqual(summary["base"]["task_success"], {"correct": 1, "total": 6})

    def test_report_escapes_model_text(self):
        cell = report.cell("</code>\n|<script>![bad](https://example.invalid)")
        for char in ("|", "\n", "<script>", "![", "]("):
            self.assertNotIn(char, cell)

    def test_inference_errors_remain_in_denominator(self):
        def failing(messages, adapter):
            if adapter:
                raise RuntimeError("out of memory")
            return '{"abstain":"clarify"}'

        result = evaluation.evaluate(self.services, data.generate(self.services, 42),
                                     ["cinema"], failing)
        stats = result["overall"]["adapter"]
        self.assertEqual(stats["task_success"], {"correct": 0, "total": 6})
        self.assertEqual(stats["arguments"]["total"], 4)
        self.assertIn("inference", result["records"][0]["adapter"]["error"])

    def test_pending_pairs_rejected(self):
        rows = data.generate(self.services, 42)
        with self.assertRaises(ValueError):
            prompts.samples(self.services, rows, {"seed": 42}, "train")

    def test_unknown_tool_cannot_earn_argument_credit(self):
        raw = '{"tool":"unknown","arguments":{"screening":31}}'
        self.assertFalse(evaluation.score(self.service, self.target, raw)["metrics"]["arguments"])
