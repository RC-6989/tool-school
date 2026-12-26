"""CPU-only contract tests. Optional end-to-end smoke test uses random weights."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from tool_school import model

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "configs/default.json").read_text())
MESSAGES = [{"role": "user", "content": "hello"}]


def save_stub(path, **kwargs):
    saved = dict(base_model_name_or_path=CONFIG["model"], revision=CONFIG["revision"])
    (Path(path) / "adapter_config.json").write_text(json.dumps(saved))
    (Path(path) / "adapter_model.safetensors").touch()


def fake_adapter(output):
    network = MagicMock()
    network.save_pretrained.side_effect = save_stub
    model._save(network, output, dict(fingerprint="test", config=CONFIG, chat_template="chat"))


class Tokenizer:
    eos_token_id = 99

    def apply_chat_template(self, messages, tokenize, add_generation_prompt):
        if messages != MESSAGES or not tokenize or not add_generation_prompt:
            raise AssertionError("Mismatched chat template invocation")
        return [1, 2, 3]

    def encode(self, target, add_special_tokens):
        if add_special_tokens or target != "{}":
            raise AssertionError("Target changed")
        return [4, 5]


class ModelTests(unittest.TestCase):
    def test_mask_and_budget(self):
        sample = (MESSAGES, "{}")
        ids, labels = model._encode(Tokenizer(), sample, CONFIG)
        self.assertEqual(ids, [1, 2, 3, 4, 5, 99])
        self.assertEqual(labels, [-100, -100, -100, 4, 5, 99])
        for changes in (dict(max_new_tokens=2), dict(max_tokens=130)):
            with self.assertRaises(ValueError):
                model._encode(Tokenizer(), sample, {**CONFIG, **changes})

    def test_config(self):
        model._validate(CONFIG)
        for key, bad in (("revision", "main"), ("seed", True), ("device", "magic"),
                         ("learning_rate", float("nan")), ("epochs", 0), ("unknown", 0)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                model._validate({**CONFIG, key: bad})

    def test_mismatch_before_model_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "metadata.json").write_text('{"fingerprint":"old"}')
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                model.load(path, "new")
            with self.assertRaisesRegex(ValueError, "fresh"):
                model.train([1], [2], path, "new", CONFIG)

    def test_pinned_load_options(self):
        torch, peft, hf = MagicMock(), MagicMock(), MagicMock()
        tokenizer = hf.AutoTokenizer.from_pretrained.return_value
        tokenizer.chat_template = "chat"
        base = hf.AutoModelForCausalLM.from_pretrained.return_value.to.return_value
        base.config.max_position_embeddings = 2048
        with patch.dict("sys.modules", torch=torch, peft=peft, transformers=hf):
            model._base(CONFIG)
        hf.set_seed.assert_called_once_with(CONFIG["seed"])
        for loader in (hf.AutoTokenizer, hf.AutoModelForCausalLM):
            args, kwargs = loader.from_pretrained.call_args
            self.assertEqual(args, (CONFIG["model"],))
            self.assertEqual(kwargs["revision"], CONFIG["revision"])
            self.assertTrue(kwargs["local_files_only"])
            self.assertFalse(kwargs["trust_remote_code"])
        options = hf.AutoModelForCausalLM.from_pretrained.call_args.kwargs
        self.assertTrue(options["use_safetensors"])

    def test_training_loop_contract(self):
        torch, peft = MagicMock(), MagicMock()
        tokenizer = Tokenizer()
        tokenizer.chat_template = "chat"
        network = peft.get_peft_model.return_value
        network.return_value.loss.item.return_value = 1.0
        parameter = MagicMock(requires_grad=True)
        parameter.numel.return_value = 8
        network.parameters.return_value = [parameter, MagicMock(requires_grad=False)]

        def save(path, **kwargs):
            self.assertTrue(kwargs["safe_serialization"])
            save_stub(path)

        network.save_pretrained.side_effect = save
        runtime = (torch, peft, None, tokenizer, object())
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "adapter"
            pairs = [(MESSAGES, "{}")]
            with patch.object(model, "_base", return_value=runtime), patch.object(
                model, "_environment", return_value={}
            ):
                meta = model.train(pairs * 2, pairs, output, "test", dict(CONFIG, epochs=2))
            self.assertEqual(meta, json.loads((output / "metadata.json").read_text()))
            self.assertEqual(meta["steps"], 4)
            self.assertEqual(meta["trainable_parameters"], 8)
            self.assertEqual(meta["supervised_tokens_per_epoch"], 6)
            self.assertEqual(meta["validation_tokens_per_epoch"], 6)
            self.assertEqual(torch.optim.AdamW.call_args.args[0], [parameter])
            self.assertEqual(torch.optim.AdamW.return_value.step.call_count, 4)
            self.assertEqual(network.call_count, 6)
            self.assertEqual(network.return_value.loss.backward.call_count, 4)

    def test_metadata_rejected_before_loading(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(model, "_base") as loader:
            output = Path(tmp) / "adapter"
            fake_adapter(output)
            path = output / "metadata.json"
            original = path.read_text()
            for key, value in (("revision", "a" * 40), ("model", "other/model"),
                               ("local_files_only", False), ("chat_template", "other")):
                meta = json.loads(original)
                target = meta if key == "chat_template" else meta["config"]
                target[key] = value
                path.write_text(json.dumps(meta))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "metadata"):
                    model.load(output, "test")
                if key in ("model", "revision"):
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    (output / "metadata.sha256").write_text(digest)
                    with self.assertRaisesRegex(ValueError, "PEFT"):
                        model.load(output, "test")
            loader.assert_not_called()

    def test_failed_save_leaves_no_partial_output(self):
        network = MagicMock()
        network.save_pretrained.side_effect = OSError("disk full")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "adapter"
            with self.assertRaisesRegex(OSError, "disk full"):
                model._save(network, output, {})
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_paired_decoding_contract(self):
        torch, peft, hf, tokenizer, base = (MagicMock() for _ in range(5))
        tokenizer.chat_template = "chat"
        tokenizer.eos_token_id = 99
        tokenizer.apply_chat_template.return_value = [1, 2, 3]
        tokenizer.decode.return_value = "output"
        torch.inference_mode.return_value = lambda fn: fn
        network = peft.PeftModel.from_pretrained.return_value.eval.return_value
        network.generate.return_value[0, 3:].tolist.return_value = [4, 5, 99]
        states = []
        enabled = True

        @contextmanager
        def disabled():
            nonlocal enabled
            enabled = False
            try:
                yield
            finally:
                enabled = True

        network.disable_adapter.side_effect = disabled
        network.generate.side_effect = lambda **kw: states.append(enabled) or network.generate.return_value
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "adapter"
            fake_adapter(output)
            runtime = (torch, peft, hf, tokenizer, base)
            with patch.object(model, "_base", return_value=runtime), patch.object(
                model, "_environment", return_value={}
            ):
                predict, details = model.load(output, "test")
                for adapter in (False, True):
                    self.assertEqual(predict(MESSAGES, adapter), "output")
                self.assertEqual(states, [False, True])
                self.assertIsNone(details["inference_peak_cuda_bytes"])
                self.assertIn("inference_peak_rss_bytes", details)
                tokenizer.chat_template = "changed"
                with self.assertRaisesRegex(ValueError, "template"):
                    model.load(output, "test")
                (output / "adapter_config.json").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "adapter files"):
                    model.load(output, "test")
        network.disable_adapter.assert_called_once_with()
        self.assertEqual(network.generate.call_count, 2)
        first, second = network.generate.call_args_list
        self.assertEqual(first, second)
        self.assertEqual(torch.tensor.call_args_list[0], torch.tensor.call_args_list[1])
        self.assertEqual(hf.GenerationConfig.call_args.kwargs["num_beams"], 1)
        self.assertFalse(hf.GenerationConfig.call_args.kwargs["do_sample"])
        self.assertEqual(tokenizer.decode.call_args.args[0], [4, 5])

    @unittest.skipUnless(all(importlib.util.find_spec(p) for p in
                             ("torch", "peft", "transformers")), "optional ML dependencies")
    def test_tiny_cpu(self):
        import peft
        import torch
        import transformers as hf

        class TinyTokenizer(Tokenizer):
            chat_template = "test"

            def decode(self, tokens, **kwargs):
                return str(tokens)

        def tiny_base(config):
            hf.set_seed(config["seed"])
            base = hf.Qwen2ForCausalLM(hf.Qwen2Config(
                vocab_size=100, hidden_size=16, intermediate_size=32, num_hidden_layers=1,
                num_attention_heads=2, num_key_value_heads=2, eos_token_id=99, bos_token_id=1,
            ))
            base.name_or_path = config["model"]
            return torch, peft, hf, TinyTokenizer(), base

        with tempfile.TemporaryDirectory() as tmp, patch.object(model, "_base", tiny_base):
            output = Path(tmp) / "adapter"
            samples = [(MESSAGES, "{}")]
            config = dict(CONFIG, max_new_tokens=4, epochs=1)
            meta = model.train(samples, samples, output, "test", config)
            self.assertEqual(meta["steps"], 1)
            predict, _ = model.load(output, "test")
            baseline = predict(MESSAGES, False)
            self.assertIsInstance(predict(MESSAGES, True), str)
            self.assertEqual(predict(MESSAGES, False), baseline)
            (output / "adapter_model.safetensors").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "adapter files"):
                model.load(output, "test")
