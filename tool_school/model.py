"""Single-device, completion-only supervised training and paired inference."""

import hashlib
import importlib.metadata
import json
import math
import platform
import random
import re
import sys
import tempfile
import time
from pathlib import Path


def _validate(config):
    keys = {
        "model", "revision", "device", "seed", "epochs", "learning_rate",
        "rank", "alpha", "max_tokens", "max_new_tokens", "local_files_only",
    }
    if not isinstance(config, dict) or config.keys() != keys:
        raise ValueError("Expected model config fields " + ", ".join(sorted(keys)))
    if not isinstance(config["model"], str) or not re.fullmatch(
        r"[\w-]+/[\w-][\w.-]*", config["model"]
    ):
        raise ValueError("Specify a Hub organization/model")
    if not isinstance(config["revision"], str) or not re.fullmatch(
        r"[0-9a-f]{40}", config["revision"]
    ):
        raise ValueError("Pin revision to a full lowercase Hub commit SHA")
    if config["device"] not in ("cpu", "cuda"):
        raise ValueError("device must be cpu or cuda")
    if type(config["local_files_only"]) is not bool:
        raise ValueError("local_files_only must be a boolean")
    for key in ("epochs", "rank", "alpha", "max_tokens", "max_new_tokens", "seed"):
        if type(config[key]) is not int or config[key] < (0 if key == "seed" else 1):
            raise ValueError(f"Invalid integer for {key}")
    rate = config["learning_rate"]
    if type(rate) not in (int, float) or not 0 < rate <= 1 or config["seed"] >= 2**32:
        raise ValueError("Expected learning_rate in (0, 1] and a 32-bit seed")
    if config["max_tokens"] <= config["max_new_tokens"]:
        raise ValueError("max_tokens must exceed max_new_tokens")


def _base(config):
    try:
        import peft
        import torch
        import transformers as hf
    except ImportError as exc:
        raise RuntimeError("Install requirements.txt for real models") from exc
    if Path(config["model"]).exists():
        raise ValueError("Local path shadows pinned Hub model")
    device = config["device"]
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable. Use device cpu or a CUDA build and GPU")
    hf.set_seed(config["seed"])
    options = dict(revision=config["revision"], local_files_only=config["local_files_only"],
                   trust_remote_code=False)
    tokenizer = hf.AutoTokenizer.from_pretrained(config["model"], **options)
    if not isinstance(tokenizer.chat_template, str) or tokenizer.eos_token_id is None:
        raise ValueError("Need one native chat template and an EOS token")
    model = hf.AutoModelForCausalLM.from_pretrained(
        config["model"], torch_dtype=torch.float32, use_safetensors=True, **options
    ).to(device)
    if config["max_tokens"] > model.config.max_position_embeddings:
        raise ValueError("max_tokens exceeds model context")
    return torch, peft, hf, tokenizer, model


def _prompt(tokenizer, messages, config):
    ids = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True)
    if len(ids) + config["max_new_tokens"] > config["max_tokens"]:
        raise ValueError("Prompt exceeds context with generation budget reserved")
    return ids


def _encode(tokenizer, sample, config):
    messages, target = sample
    prefix = _prompt(tokenizer, messages, config)
    answer = tokenizer.encode(target, add_special_tokens=False) + [tokenizer.eos_token_id]
    if len(answer) > config["max_new_tokens"]:
        raise ValueError("Target plus EOS exceeds max_new_tokens")
    return prefix + answer, [-100] * len(prefix) + answer


def _rss():
    if sys.platform.startswith("linux") or sys.platform == "darwin":
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
            1 if sys.platform == "darwin" else 1024
        )
    return None


def _environment(torch, config):
    return {
        "python": platform.python_version(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "packages": {p: importlib.metadata.version(p) for p in
                     ("torch", "transformers", "peft", "accelerate", "safetensors",
                      "tokenizers", "huggingface_hub")},
        "device": torch.cuda.get_device_name() if config["device"] == "cuda" else "cpu",
        "cuda_version": torch.version.cuda,
    }


def _hashes(output):
    return {
        name: hashlib.sha256((output / name).read_bytes()).hexdigest()
        for name in ("adapter_config.json", "adapter_model.safetensors")
    }


def _check_base(output, config):
    saved = json.loads((output / "adapter_config.json").read_text(encoding="utf8"))
    if (not isinstance(saved, dict)
            or saved.get("base_model_name_or_path") != config["model"]
            or saved.get("revision") != config["revision"]):
        raise ValueError("PEFT base model or revision mismatch")


def _save(model, output, metadata):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".adapter-") as tmp:
        stage = Path(tmp) / "adapter"
        stage.mkdir()
        model.save_pretrained(str(stage), safe_serialization=True, save_embedding_layers=False)
        _check_base(stage, metadata["config"])
        metadata["sha256"] = _hashes(stage)
        raw = json.dumps(metadata, indent=2, allow_nan=False).encode("utf8")
        (stage / "metadata.json").write_bytes(raw)
        (stage / "metadata.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
        stage.rename(output)


def train(samples, validation, output, fingerprint, config):
    """The caller supplies only verified train and validation pairs."""
    output = Path(output)
    _validate(config)
    if not samples or not validation:
        raise ValueError("Training and validation each need at least one pair")
    if output.exists():
        raise ValueError("Choose a fresh adapter output directory")
    torch, peft, _, tokenizer, base = _base(config)
    train_set = [_encode(tokenizer, pair, config) for pair in samples]
    valid_set = [_encode(tokenizer, pair, config) for pair in validation]
    adapter = peft.LoraConfig(
        task_type="CAUSAL_LM", revision=config["revision"],
        r=config["rank"], lora_alpha=config["alpha"],
        target_modules=["q_proj", "v_proj"], lora_dropout=0.0, bias="none",
    )
    model = peft.get_peft_model(base, adapter, revision=config["revision"])
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=config["learning_rate"], weight_decay=0.0)
    rng = random.Random(config["seed"])
    device = config["device"]

    def loss(pair):
        inputs, labels = (torch.tensor([seq], device=device) for seq in pair)
        value = model(input_ids=inputs, labels=labels, use_cache=False).loss
        if not math.isfinite(value.item()):
            raise ValueError("Non-finite loss. Check inputs and learning rate")
        return value

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    history = []
    for epoch in range(config["epochs"]):
        rng.shuffle(train_set)
        model.train()
        total = 0.0
        for pair in train_set:
            optimizer.zero_grad(set_to_none=True)
            value = loss(pair)
            total += value.item()
            value.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            optimizer.step()
        model.eval()
        with torch.no_grad():
            valid = sum(loss(pair).item() for pair in valid_set)
        history.append({"epoch": epoch + 1, "train_loss": total / len(train_set),
                        "validation_loss": valid / len(valid_set)})
    if device == "cuda":
        torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    metadata = {
        "config": config, "fingerprint": fingerprint, "environment": _environment(torch, config),
        "chat_template": tokenizer.chat_template, "training_seconds": elapsed,
        "peak_cuda_bytes": torch.cuda.max_memory_allocated() if device == "cuda" else None,
        "peak_rss_bytes": _rss(), "trainable_parameters": sum(p.numel() for p in params),
        "history": history, "steps": len(train_set) * config["epochs"],
        "train_tokens_per_epoch": sum(len(ids) for ids, _ in train_set),
        "supervised_tokens_per_epoch": sum(
            token != -100 for _, labels in train_set for token in labels
        ),
        "validation_tokens_per_epoch": sum(len(ids) for ids, _ in valid_set),
        "optimizer": {"name": "AdamW", "weight_decay": 0.0, "clip_norm": 1.0, "batch_size": 1},
    }
    _save(model, output, metadata)
    return metadata


def load(output, fingerprint):
    """Return one greedy predictor toggling a LoRA on the same frozen base."""
    output = Path(output)
    raw = (output / "metadata.json").read_bytes()
    checksum = output / "metadata.sha256"
    if not checksum.is_file() or checksum.read_text(encoding="ascii") != hashlib.sha256(raw).hexdigest():
        raise ValueError("Training fingerprint or metadata changed. Retrain from trusted inputs")
    meta = json.loads(raw)
    if not isinstance(meta, dict) or meta.get("fingerprint") != fingerprint or (
        meta.get("sha256") != _hashes(output)
    ):
        raise ValueError("Training fingerprint or adapter files changed")
    config = meta.get("config")
    _validate(config)
    _check_base(output, config)
    torch, peft, hf, tokenizer, base = _base(config)
    if tokenizer.chat_template != meta.get("chat_template"):
        raise ValueError("Tokenizer chat template changed")
    model = peft.PeftModel.from_pretrained(base, str(output.resolve()), is_trainable=False,
                                           local_files_only=True).eval()
    eos = tokenizer.eos_token_id
    meta["decoding"] = dict(
        max_new_tokens=config["max_new_tokens"], do_sample=False, num_beams=1,
        eos_token_id=eos, pad_token_id=eos,
    )
    decoding = hf.GenerationConfig(**meta["decoding"])
    meta["evaluation_environment"] = _environment(torch, config)

    cuda = config["device"] == "cuda"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    meta.update(inference_peak_rss_bytes=None, inference_peak_cuda_bytes=None)

    @torch.inference_mode()
    def predict(messages, adapter):
        if type(adapter) is not bool:
            raise ValueError("adapter must be a boolean")
        ids = _prompt(tokenizer, messages, config)
        inputs = torch.tensor([ids], device=config["device"])

        def generate():
            return model.generate(input_ids=inputs, attention_mask=torch.ones_like(inputs),
                                  generation_config=decoding)

        if adapter:
            generated = generate()
        else:
            with model.disable_adapter():
                generated = generate()
        suffix = generated[0, len(ids):].tolist()
        if suffix and suffix[-1] == eos:
            suffix.pop()
        text = tokenizer.decode(suffix, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        meta["inference_peak_rss_bytes"] = _rss()
        if cuda:
            meta["inference_peak_cuda_bytes"] = torch.cuda.max_memory_allocated()
        return text

    return predict, meta
