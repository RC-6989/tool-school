import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tool_school import cli, model

ROOT = Path(__file__).resolve().parents[1]
APPROVALS = str(ROOT / "samples/approvals.json")
PREDICTIONS = str(ROOT / "samples/predictions.json")
CONFIG = str(ROOT / "configs/default.json")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.invoke("import", str(ROOT / "services"))
        self.invoke("generate")

    def invoke(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.run(cli.parser().parse_args(["--work", str(self.work), *argv]))
        return out.getvalue()

    def prepare(self):
        self.invoke("review", APPROVALS)
        self.invoke("split")
        self.assertIn("30 approved", self.invoke("check"))

    def test_review_gate(self):
        self.assertIn("pending", self.invoke("inspect"))
        with self.assertRaises(ValueError):
            self.invoke("split")
        with self.assertRaisesRegex(ValueError, "fresh"):
            self.invoke("generate", "--seed", "99")
        self.work = self.work / "other"
        self.invoke("import", str(ROOT / "services"))
        self.invoke("generate", "--seed", "99")
        with self.assertRaisesRegex(ValueError, "pending content"):
            self.invoke("review", APPROVALS)

    def test_fixture_and_report(self):
        self.prepare()
        for split, family in (("heldout", "cinema"), ("validation", "weather")):
            args = ["--fixture", "--split", split]
            self.invoke("evaluate", *args, "--predictions", PREDICTIONS)
            self.invoke("report", *args)
            run = cli.read(self.work / f"fixture-{split}.json")
            self.assertEqual(list(run["by_family"]), [family])
            self.assertEqual(len(run["records"]), 6)
            md = (self.work / f"fixture-{split}.md").read_text()
            for token in ("FIXTURE", "Base | Adapter", "invalid", "service_sha256",
                          "wrong action", "reviewer"):
                self.assertIn(token, md)
        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self.invoke("split", "--seed", "73")
        with self.assertRaises(FileNotFoundError):
            self.invoke("report")
        path = self.work / "fixture-heldout.json"
        run = cli.read(path)
        run["fingerprint"] = "changed"
        path.write_text(json.dumps(run))
        with self.assertRaisesRegex(ValueError, "stale"):
            self.invoke("report", "--fixture")

    def test_tampering_prevents_training(self):
        self.prepare()
        for name in ("manifest", "examples"):
            path = self.work / f"{name}.json"
            original = path.read_text()
            obj = json.loads(original)
            if name == "manifest":
                obj["train"].extend(obj["heldout"])
            else:
                obj["rows"][0]["review"] = {"status": "pending", "reviewer": None}
            path.write_text(json.dumps(obj))
            with patch.object(model, "train") as train, self.assertRaises(ValueError):
                self.invoke("train", "--config", CONFIG)
            train.assert_not_called()
            path.write_text(original)

    def test_model_boundary(self):
        self.prepare()
        with patch.object(model, "train") as train:
            self.invoke("train", "--config", CONFIG)
        samples, valid, output, fingerprint, config = train.call_args.args
        self.assertEqual((len(samples), len(valid)), (18, 6))
        self.assertNotIn("film_length", str(samples + valid))
        self.assertNotIn("temperature", str(samples))
        self.assertTrue(config["local_files_only"])
        def predict(messages, adapter):
            return '{"abstain":"no_tool"}' if adapter else "{}"

        with patch.object(model, "load", return_value=(predict, {"fingerprint": fingerprint})) as load:
            self.invoke("evaluate")
            load.assert_called_once_with(output, fingerprint)
        self.invoke("report")
        result = cli.read(self.work / "model-heldout.json")
        self.assertEqual(result["overall"]["base"]["task_success"]["correct"], 0)
        self.assertEqual(result["overall"]["adapter"]["task_success"]["correct"], 1)
        self.assertIn("Model inference", (self.work / "model-heldout.md").read_text())

    def test_workspace_safety(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "requires --fixture"):
            self.invoke("evaluate", "--predictions", PREDICTIONS)
        outside = self.work / "existing.txt"
        outside.write_text("keep")
        (self.work / "fixture-heldout.json").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symbolic"):
            self.invoke("evaluate", "--fixture", "--predictions", PREDICTIONS)
        self.assertEqual(outside.read_text(), "keep")

    def test_edited_review_status_needs_receipt(self):
        path = self.work / "examples.json"
        draft = cli.read(path)
        for row in draft["rows"]:
            row["review"] = {"status": "approved", "reviewer": "invented"}
        path.write_text(json.dumps(draft))
        with self.assertRaisesRegex(ValueError, "receipts"):
            self.invoke("split")

    def test_report_recomputes_metrics(self):
        self.prepare()
        self.invoke("evaluate", "--fixture", "--predictions", PREDICTIONS)
        path = self.work / "fixture-heldout.json"
        result = cli.read(path)
        result["overall"]["adapter"]["task_success"]["correct"] = 99
        del result["sha256"]
        cli.seal(result)
        path.write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "summary"):
            self.invoke("report", "--fixture")

    def test_repeat_run_preserves_history(self):
        self.prepare()
        for _ in range(2):
            self.invoke("evaluate", "--fixture", "--predictions", PREDICTIONS)
            self.invoke("report", "--fixture")
        self.assertEqual(len(list(self.work.glob("fixture-heldout-*.md"))), 1)

    def test_explorer_is_standalone_and_escapes_predictions(self):
        self.prepare()
        predictions = cli.read(Path(PREDICTIONS))
        predictions["How long is the film Blaze?"]["base"] = '</pre><script>alert("bad")</script>'
        path = self.work / "custom.json"
        path.write_text(json.dumps(predictions))
        self.invoke("evaluate", "--fixture", "--predictions", str(path))
        self.invoke("report", "--fixture", "--html")
        html = (self.work / "fixture-heldout.html").read_text()
        for marker in ("Scripted fixtures", "Wrong arguments", "screening: expected 63, got 31",
                       "Prompt &amp; tool schemas", "Stress test", "20 matched pairs", "Invalid JSON",
                       "default-src 'none'", "&lt;script&gt;alert", "cinema-3"):
            self.assertIn(marker, html)
        self.assertEqual(html.count("<article "), 6)
        self.assertEqual(html.count("<script>"), 1)
        self.assertNotIn("src=", html)
        self.invoke("evaluate", "--fixture", "--predictions", PREDICTIONS)
        self.assertFalse((self.work / "fixture-heldout.html").exists())
        self.assertEqual(len(list(self.work.glob("fixture-heldout-*.html"))), 1)

    def test_probe_cli_is_reproducible_and_verified(self):
        self.prepare()
        first = self.invoke("probe")
        self.assertEqual(self.invoke("probe"), first)
        self.assertEqual(len(json.loads(first)["cases"]), 20)
        path = self.work / "manifest.json"
        manifest = cli.read(path)
        manifest["heldout"] = manifest["train"]
        path.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            self.invoke("probe")

    def test_validation_explorer_excludes_heldout_probes_in_model_mode(self):
        self.prepare()

        def load(output, fingerprint):
            return (lambda messages, adapter: "{}"), {"fingerprint": fingerprint}

        with patch.object(model, "load", side_effect=load):
            self.invoke("evaluate", "--split", "validation")
        self.invoke("report", "--split", "validation", "--html")
        html = (self.work / "model-validation.html").read_text()
        self.assertIn("Model inference", html)
        self.assertIn("weather-0", html)
        self.assertNotIn("Stress test", html)
        self.assertNotIn("seats_left", html)

    def test_external_replay_separate_from_fixture_and_model(self):
        self.prepare()
        prompts = json.loads(self.invoke("export"))
        self.assertEqual(len(prompts), 6)
        responses = {case["id"]: {"base": "invalid", "adapter": '{"abstain":"no_tool"}'}
                     for case in prompts}
        path = self.work / "outputs.json"
        path.write_text(json.dumps(responses))
        with patch.object(model, "load") as loader:
            self.invoke("evaluate", "--external", "--predictions", str(path))
            loader.assert_not_called()
        for options in [[], ["--html"]]:
            self.invoke("report", "--external", *options)
        run = cli.read(self.work / "external-heldout.json")
        self.assertEqual(run["overall"]["base"]["schema_valid"]["correct"], 0)
        self.assertEqual(run["overall"]["adapter"]["task_success"]["correct"], 1)
        self.assertEqual(run["metadata"]["responses_sha256"], cli.digest(responses))
        html = (self.work / "external-heldout.html").read_text()
        self.assertIn("Imported outputs", html)
        self.assertNotIn("Model inference", html)
        self.assertFalse((self.work / "model-heldout.json").exists())
        self.assertFalse((self.work / "fixture-heldout.json").exists())

    def test_support_benchmark(self):
        self.work = self.work / "support"
        folder = ROOT / "samples/support"
        self.invoke("import", str(ROOT / "services"), str(folder / "services"))
        self.invoke("generate")
        self.invoke("review", APPROVALS)
        with self.assertRaises(ValueError):
            self.invoke("split", "--seed", "7")
        self.invoke("review", str(folder / "approvals.json"))
        self.invoke("split", "--seed", "7")
        self.assertIn("heldout orders", self.invoke("check"))
        self.invoke("evaluate", "--fixture", "--predictions", str(folder / "predictions.json"))
        self.invoke("report", "--fixture", "--html")
        html = (self.work / "fixture-heldout.html").read_text()
        self.assertIn("Refund $25 from order ORD-4821", html)
        self.assertIn("amount_usd: expected 25, got 250", html)
        self.assertEqual(len(json.loads(self.invoke("export"))), 8)
        self.assertEqual(len(json.loads(self.invoke("probe"))["cases"]), 26)
