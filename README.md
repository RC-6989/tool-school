# Tool School

**A tool call can pass validation, execute successfully, and still answer the wrong question.**

Ask for seats at screening **63** and a call for screening **31** returns a perfectly valid number. Tool School traces that mistake from the proposed JSON to the mock response. It also lets you test a harder question: can a small language model use a whole API family excluded from fine-tuning?

[Open the live demo](https://rohitchavali.com/tool-school) · [Run locally](#run-the-demo) · [Inspect the experiment](docs/probe.md) · [Train a LoRA adapter](#train-and-evaluate-a-real-adapter) · [Architecture](docs/architecture.md)

[![Tool School browser report showing two valid calls for different cinema screenings. Only the call for screening 63 answers the question. Scripted predictions, no model run.](docs/assets/cinema.png)](https://rohitchavali.com/tool-school)

## Run the demo

From this checkout, use Python 3.9+ and a POSIX shell. No install, GPU, account, server or model download is required.

```sh
sh scripts/demo.sh
```

Open **`runs/demo/fixture-heldout.html`** in your browser. On macOS run `open runs/demo/fixture-heldout.html`. The report is one self-contained file with no external assets. It uses local JavaScript for navigation.

1. **Cases** opens on screening 63. Both calls are valid. Compare the mock results (15 versus 8), then expand **Raw output** and **Prompt & tool schemas** to trace each decision.
2. Filter to **Any failure**. Try the film runtime question for malformed JSON, or the request with no screening number for a missed clarification.
3. **Scorecard** separates tool choice, argument accuracy, abstention, validation and task success. **Stress test** shows how the scorer handles deliberate mistakes across all five families.

**The two demo columns use [scripted predictions](samples/predictions.json).** The terminal prints 3/6 and 4/6 because the scripts contain different mistakes. No model ran. The repository makes no claim about LoRA improvement.

## What the checks establish

| Check | Evidence | Limit |
| --- | --- | --- |
| Family separation | 18 training examples from transit, library and parcel. Six validation examples from weather. All six cinema requests stay held out. | This controls adapter exposure. Base pretraining exposure is unknown. |
| Scorer behavior | All 20 reviewed calls and all 20 single-argument swaps validated and executed. Only the 20 originals passed the task check. | Swaps deliberately use executable alternatives. This tests the evaluator, not model quality. |
| Model generalization | A pinned Transformers/PEFT recipe compares the same base with LoRA disabled and enabled. | Real training and paired inference remain unmeasured. |

Reproduce the [argument-swap experiment](docs/probe.md) after the demo. The JSON includes each control, its mutation, the two mock results and counts by family. Run the offline suite separately.

```sh
python3 -m tool_school probe > runs/demo/probe.json
python3 -S -m unittest discover -s tests -v
```

## How it works

Tool School is a Python workbench for API authors and ML engineers. A random row split can expose the same endpoint in training and testing. Tool School groups related endpoints into families, then gives both predictors only the current tool definitions and the request at inference. The [Hugging Face Agents Course](https://huggingface.co/learn/agents-course/bonus-unit1/fine-tuning) covers prior work on fine-tuning for tool use. This project focuses on reusable data preparation, family-level holdouts and inspectable scoring.

[Data card and extension guide](docs/data.md) · [Model card](docs/model.md) · [Scoring definitions](docs/architecture.md#scoring) · [Contributing](CONTRIBUTING.md)

## Run the pipeline one step at a time

Run from the checkout root so relative paths resolve. The module works directly. Optional `python3 -m pip install -e .` adds a `tool-school` command. Use `python3 -m tool_school --help` for subcommands.

```sh
python3 -m tool_school import services
python3 -m tool_school generate --seed 42
python3 -m tool_school inspect
python3 -m tool_school review samples/approvals.json
python3 -m tool_school split --seed 42
python3 -m tool_school check
python3 -m tool_school evaluate --fixture
python3 -m tool_school report --fixture
python3 -m tool_school report --fixture --html
```

1. **Import** validates and snapshots five versioned services. Each exposes two tools and a local lookup table.
2. **Generate** renders 20 calls, five ambiguous requests and five general questions. **Inspect** prints row hashes and examples. **Review** matches the included AI review against the exact pending rows. Changed content needs fresh review. See [adding a service](docs/data.md#add-a-service).
3. **Split** writes a seeded manifest for 18 training, six validation and six held-out rows. **Check** rebuilds the examples and partitions. Incomplete reviews, edited rows and reassigned families fail verification.
4. **Evaluate** scores both arms and saves raw predictions. **Report** writes Markdown by default and an interactive report with `--html`. Use `--split validation` on both commands for weather. The included predictions cover all five families. For a custom family supply `--fixture --predictions path/to/file.json` during evaluation, following the sample question-to-string mapping.

The default workspace is `runs/demo/`. For a different experiment put `--work runs/experiment-2` **before each subcommand**, starting with import. For the shell demo use `TOOL_SCHOOL_WORK=runs/experiment-2 sh scripts/demo.sh`. Use a fresh directory for changed inputs or training recipes. Repeating evaluation archives the previous JSON, Markdown and HTML under filenames containing the previous evaluation hash. Repeated imports and generation preserve unchanged inputs and approvals. Keep run directories private.

## Train and evaluate a real adapter

Use Python 3.11 on Linux or macOS. Prepare the default workspace through `check` above. The [default configuration](configs/default.json) pins Apache-2.0 Qwen2.5-0.5B-Instruct and its tokenizer at `7ae557604adf67be50417f59c2c2f167def9a775`. It uses CPU float32 and cached files by default. Plan for roughly 8–16 GB RAM or an NVIDIA GPU with about 8 GB free VRAM, plus disk for dependencies and model files. These are estimates. CPU runs can be slow.

The following optional commands install dependencies and allow the first download of the public checkpoint. For a cached run omit the config-copy command and use `--config configs/default.json`. For CUDA set `device` to `"cuda"` in the copied config before training.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s tests -p test_model.py -v
python3 -c 'import json; c=json.load(open("configs/default.json")); c["local_files_only"]=False; print(json.dumps(c))' > runs/demo/hub.json
python3 -m tool_school train --config runs/demo/hub.json
python3 -m tool_school evaluate --split validation
python3 -m tool_school report --split validation
# Freeze the recipe before measuring the unseen family.
python3 -m tool_school evaluate
python3 -m tool_school report
python3 -m tool_school report --html
cat runs/demo/model-heldout.md
```

The adapter uses rank 8, alpha 16, three epochs, learning rate 0.0002 and seed 42. Only the JSON answer and EOS contribute to loss. The tokenizer applies its native chat template. Evaluation toggles LoRA on the same base with greedy decoding and a 128-token budget. Omitting `--fixture` requires real artifacts.

## Reading and reproducing a run

- Keep the code revision, `manifest.json`, reviewed `examples.json`, `services.json` and exact environment together. Record `git rev-parse HEAD` and `python3 -m pip freeze` in your private experiment notes. The [model card](docs/model.md) explains seeds, timing boundaries and peak memory.
- `adapter/metadata.json` records the real training configuration, fingerprint, template, environment, losses and resources. The evaluation JSON records both arms, per-family counts, latency, failures, UTC time and a source-code hash. Reporting verifies the checksum and recomputes scores from the stored predictions. The [metric definitions](docs/architecture.md#scoring) explain denominators.
- One held-out family and six questions are a smoke test. Templates, shared wording, finite enums and possible pretraining exposure limit conclusions. Family names alone cannot catch semantic duplicates. Review related endpoints together. Exact mock execution says little about production reliability or multi-step planning.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Missing files or stale manifest | Use the same workspace for every step. Run `check`. Start in a fresh directory if inputs changed. |
| Approval mismatch | Use generation seed 42 with the original services or inspect and review changed examples. |
| Missing predictions | Use the demo split and fixture file, or supply strings for every question and both arms. |
| Missing adapter metadata | Use `--fixture` on both offline commands, or train in this workspace first. |
| Model unavailable or CUDA error | Check the pinned cache, optional requirements and device. Use CPU if CUDA is unavailable. |
| Context budget exceeded | Shorten schemas or increase `max_tokens` within the base model context, retaining room for `max_new_tokens`. |

Contributions are welcome, especially diverse synthetic families and regression tests. See [CONTRIBUTING.md](CONTRIBUTING.md). Project code and sample data use [MIT](LICENSE). Upstream model terms are separate.
