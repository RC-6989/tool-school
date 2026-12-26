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
