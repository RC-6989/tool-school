# Model card and experiment protocol

Tool School trains a [LoRA](https://arxiv.org/abs/2106.09685) adapter for choosing one mock call or abstaining. This is an experimental recipe. The repository contains no trained weights or measured model scores. A fixture report only tests the evaluator.

## Base and inputs

[Qwen2.5-0.5B-Instruct at 7ae5576](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/tree/7ae557604adf67be50417f59c2c2f167def9a775) is an instruction-tuned causal language model under [Apache 2.0](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/7ae557604adf67be50417f59c2c2f167def9a775/LICENSE). Its size makes single-device experiments practical. Review the upstream license and notices before redistribution. The repository MIT license covers project code.

The CLI uses [reviewed synthetic examples](data.md). The tokenizer and model share the immutable revision in [the config](../configs/default.json). The tokenizer renders the supplied messages with its native chat template and an assistant generation prefix. Supervision covers only the JSON target and EOS. The prompt labels are masked with -100. Evaluation uses the same prefix and generation budget, with greedy decoding and one beam. It removes one terminal EOS and preserves other special tokens for strict parsing.

## Running a real experiment

Use a fresh Python 3.11 environment on Linux or macOS. Run `sh scripts/demo.sh` without arguments from the repository root to prepare the five-service dataset in `runs/demo/`. The following optional commands install packages and permit the Hugging Face Hub to fetch public model files. Skip creation of hub.json and use configs/default.json instead when the exact revision is already cached.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s tests -p test_model.py -v
python3 -c 'import json; c=json.load(open("configs/default.json")); c["local_files_only"]=False; print(json.dumps(c))' > runs/demo/hub.json
python3 -m tool_school train --config runs/demo/hub.json
python3 -m tool_school evaluate --split validation
python3 -m tool_school report --split validation
# Freeze the recipe before opening the held-out results.
python3 -m tool_school evaluate
python3 -m tool_school report
```

The optional CPU smoke test exercises PEFT training, save, reload and paired decoding with a tiny random Qwen2 and a test tokenizer. It needs no Hub files. For experiments, set device to cuda in your config before training if PyTorch detects an NVIDIA GPU. The trained adapter reuses that config at evaluation. Choose a fresh work directory for each new recipe. Preserve the previous run and record the code revision and environment.

## Reproducing a run

Keep the service files, approval records, manifest, adapter directory and model evaluation JSON together. The CLI verifies the reviewed split before building the training pairs. The low-level Python API accepts already verified pairs and cannot check their review status itself. The fingerprint covers the manifest and rendered chat messages. The loader compares that fingerprint, both adapter file hashes and the native chat template before inference.

The validation report is `runs/demo/model-validation.md`. Once the recipe is frozen, inspect `runs/demo/model-heldout.md` and archive the matching JSON, which also records the evaluation environment and decoding parameters. To rerun from the local cache, use the same model, revision and settings with `local_files_only` set to `true` in a fresh run. For stricter environment reproduction, save `python3 -m pip freeze > runs/demo/packages.txt` in the original environment.

Training writes the adapter into a temporary directory beside the destination and renames it into place after validation. Keep `metadata.sha256` with `metadata.json`. The checksum covers all training metadata, including the model ID, revision, network access setting, template and adapter hashes. Before loading the base, the loader verifies the checksum and compares the PEFT base model ID and revision with the saved configuration. Older runs missing the checksum require retraining. A party that can rewrite the whole directory can also replace the checksum.

After each successful prediction the returned metadata includes `inference_peak_rss_bytes` (process lifetime on Linux/macOS) and `inference_peak_cuda_bytes` (peak allocated CUDA bytes since predictor setup, including resident weights). These are cumulative across both arms. Unavailable values remain null.

## Defaults and resources

- Float32 on CPU or one CUDA device. Budget roughly 1 GB for cached model weights and 2 GB for the frozen parameters in float32, plus packages, tokenizer, activations, gradients, logits and optimizer state. Start with 8–16 GB system RAM on CPU or 8 GB free VRAM on CUDA. These are planning estimates. CPU training and decoding can be slow.
- Seed 42 controls adapter initialization and per-epoch example shuffling. Three epochs, one sample per update, constant AdamW learning rate 0.0002, zero weight decay, gradient norm cap 1. LoRA rank 8, alpha 16 on q_proj and v_proj with zero dropout and frozen biases. The final epoch is saved. Loss history reports the mean of per-example answer token losses for training and validation.
- The 1,024-token context reserves 128 tokens for generation including EOS. Overlong inputs or targets fail explicitly. If memory is tight, shorten examples while preserving the task. Reducing the limit alone does not shrink a given input.
- adapter/metadata.json records the training fingerprint, template, config, package and hardware information, parameter and token counts, epoch history and adapter file hashes. Training wall time covers optimization and validation, excluding model setup and saving. CUDA peak allocated bytes cover that interval including resident parameters. Peak RSS on Linux/macOS is process lifetime through training. Unavailable measurements are null. Kernel, hardware and library differences can change results despite fixed seeds.

## Scope and safety

Run only trusted local experiments. Hashes detect accidental changes and cannot authenticate an untrusted adapter directory. Loading uses Transformers built-ins and safetensors. Changing the model requires a compatible causal architecture with q_proj and v_proj, a context limit, a single chat template and EOS matching the assistant turn terminator. Check the model license and tokenizer behavior before switching.

The tiny templated corpus can overfit. Unseen means excluded from adapter training by family. The base model's pretraining exposure is unknown. Correct mock execution does not establish safe or reliable real-world tool use. Keep all calls inside the evaluator. Measure both systems with the same split and inspect denominators and failures before drawing conclusions.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Missing files or stale manifest | Run `check` in the workspace used for generation. Use a fresh directory if inputs changed. |
| Approval mismatch | Use generation seed 42 with the original services or inspect and review changed examples. |
| Missing predictions | Supply both responses for each case in the selected partition. |
| Missing adapter metadata | Use `--fixture` for both demo commands, `--external` for replay or train an adapter in this workspace. |
| Model unavailable or CUDA error | Check the pinned cache, optional requirements and device. Use CPU if CUDA is unavailable. |
| Context budget exceeded | Shorten the tool descriptions or increase `max_tokens` within the model’s context limit. Reserve room for `max_new_tokens`. |
