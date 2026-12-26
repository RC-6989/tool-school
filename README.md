# Tool School

**Can a compact model learn to use an API it never saw during fine-tuning?**

Tool School is a small Python workbench for ML engineers, students and API authors. Write a tool description, a constrained JSON Schema and deterministic local responses. Generate and review examples, train a LoRA adapter, then compare it with the frozen model on an entire service family excluded from training.

A random row split can put the same endpoints on both sides of the experiment. Here the default training set covers transit, library and parcel services. Weather is reserved for validation. Cinema stays out of both sets. At inference time both systems receive the cinema tool definitions and the same request.

**Experiment status** — The offline demo uses scripted predictions. No trained adapter, measured model scores or evidence of improvement ships with this project. The [Hugging Face Agents Course](https://huggingface.co/learn/agents-course/bonus-unit1/fine-tuning) covers prior work on fine-tuning for tool use. Tool School focuses on reusable data preparation and service-level evaluation.

[Data card and extension guide](docs/data.md) · [Model card](docs/model.md) · [Architecture and metrics](docs/architecture.md) · [Contributing](CONTRIBUTING.md)

## Quickstart without a model

Use Python 3.9+ and a POSIX shell. From a fresh terminal, clone once or start in your existing checkout. No package installation, GPU, credentials, paid API or model files are needed after checkout.

```sh
git clone https://github.com/RC-6989/tool-school.git
cd tool-school
python3 -S -m unittest discover -s tests -v
sh scripts/demo.sh
cat runs/demo/fixture-heldout.md
```

The optional ML smoke test skips when its libraries are absent. The demo prints these key lines, interspersed with artifact paths.

```text
30 approved examples
train transit, library, parcel
validation weather
heldout cinema
FIXTURE: scripted predictions only, no model inference
base task success 3/6
adapter task success 4/6
```

Those counts come from [scripted strings](samples/predictions.json) with deliberate mistakes. For example, for “Count unsold seats at screening 63,” both predictions are valid calls. Only one answers the question.

| Scripted base | Scripted adapter |
| --- | --- |
| `{"tool":"seats_left","arguments":{"screening":63}}` | `{"tool":"seats_left","arguments":{"screening":31}}` |
| Valid · mock returns 15 · pass | Valid · mock returns 8 · wrong arguments |

The [cinema fixture](services/cinema.json) supplies both responses. The generated Markdown includes all six side-by-side cases with source hashes, approvals, validation, outcomes and errors. The adjacent JSON contains machine-readable results. Fixture latency measures dictionary lookup.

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
```

1. **Import** validates and snapshots five versioned services. Each exposes two tools and a local lookup table.
2. **Generate** renders 20 calls, five ambiguous requests and five general questions. **Inspect** prints row hashes and examples. **Review** matches the included AI review against the exact pending rows. Changed content needs fresh review. See [adding a service](docs/data.md#add-a-service).
3. **Split** writes a seeded manifest for 18 training, six validation and six held-out rows. **Check** rebuilds the examples and partitions. Incomplete reviews, edited rows and reassigned families fail verification.
4. **Evaluate** scores both arms and saves raw predictions. **Report** creates a Markdown comparison. Use `--split validation` on both commands for weather. The included predictions cover all five families. For a custom family supply `--fixture --predictions path/to/file.json` during evaluation, following the sample question-to-string mapping.

The default workspace is `runs/demo/`. For a different experiment put `--work runs/experiment-2` **before each subcommand**, starting with import. For the shell demo use `TOOL_SCHOOL_WORK=runs/experiment-2 sh scripts/demo.sh`. Use a fresh directory for changed inputs or training recipes. Repeating evaluation archives the previous JSON and Markdown under filenames containing the previous evaluation hash. Repeated imports and generation preserve unchanged inputs and approvals. Keep run directories private.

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
