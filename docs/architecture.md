# Architecture and scoring

```text
services/*.json → import → services.json → generate → examples.json
                                            review ↗       ↓
                                             split → manifest.json
                                                         ↓ verify
               train families → LoRA ← validation loss   │
                                   ↓                     ↓
scripted strings OR frozen model ± adapter → paired predictions
                                             ↓
                              parse → validate → fixture lookup
                                             ↓
                              per-row JSON → Markdown report
```

The [CLI](../tool_school/cli.py) owns persistence. The [data module](../tool_school/data.py) enforces a versioned, closed JSON Schema profile and resolves exact calls in memory. There is no shell, dynamic function dispatch, code evaluation or live API executor. Model loading is a separate, optional operation.

[Prompts](../tool_school/prompts.py) contain only instructions, public tool definitions and the request. Targets, reviews, fixture responses and split labels stay outside inference. The CLI stores receipts beside rows in `examples.json` and replays them on regenerated drafts before trusting review statuses. The training boundary verifies the entire manifest before selecting only training or validation pairs. The SHA-256 fingerprint covers the manifest and rendered message lists. The manifest in turn binds ordered rows, service snapshots and assignments. These checks detect drift in trusted local files. They provide no authentication against malicious writers.

## Scoring

[Evaluation](../tool_school/evaluation.py) calls `predict(messages, adapter: bool) -> str` once per arm per question. Implement that interface to try a different local predictor. For a custom fixture, use the exact question as key and two strings named `base` and `adapter`. A missing fixture is a setup error. Predictor exceptions and malformed outputs count as failures. Setup errors stop the run.

| Metric | Population | Pass condition |
| --- | --- | --- |
| Tool choice | Expected calls | Parsed tool name matches even if arguments fail |
| Arguments | Expected calls | Correct tool and exact typed arguments in a schema-valid call |
| Abstention | Expected non-calls | Exact valid reason, clarify for missing information or no_tool for general questions |
| Schema | All | One JSON object satisfying the action contract and service schema |
| Task | All | Exact validated call and expected mock result, or correct abstention |

No repair or extraction is attempted. Duplicate keys, nonfinite numbers, prose and extra JSON values fail parsing. Unknown tools and invalid fields fail validation. A valid call with no response fixture fails execution. A wrong call returning the same value still fails. Each result retains the raw text, any actual response, elapsed prediction time and error. Numerators and denominators are pooled across examples and also grouped by family. A 0/0 entry means no applicable cases.

Timing uses wall-clock milliseconds around prediction, excluding setup and scoring. The first arm alternates by row, starting with the base. There is no warmup or repeated sampling, so means are descriptive and sensitive to caching. Failed generations also contribute time. Reports check the evaluation checksum, compare the saved examples with the requested partition and replay the raw predictions against the mocks. Recomputed scores must match at both row and summary level. Markdown reports show the paired cases. Use the JSON for further analysis.
