# Architecture

## API contracts

[Toolset](integration.md) is the application entry point. It accepts native function descriptors or selected OpenAPI operations. [Schema diagnostics](../tool_school/diagnose.py) record conservative interpretations of inconsistent specifications. Recursive input types use local definitions and finite validation budgets. The application controls dispatch.

`openapi.load` indexes operations in a local JSON document. `compile_tools` resolves selected input references and groups arguments by location. `contracts.normalize` defines the validation subset. The provider renderers and the migration checker both consume the resulting name-indexed contracts.

- [api_cli.py](../tool_school/api_cli.py) coordinates discovery, builds, migration checks and validation. [compat.py](../tool_school/compat.py) compares the two contracts recursively.
- [traces.py](../tool_school/traces.py) indexes JSONL by case ID. [providers.py](../tool_school/providers.py) extracts calls without dispatch. The same records feed contract validation and the [paired regression check](../tool_school/regression.py).
- Extend an output format in `openapi.definitions` and an input format in `providers.extract`. Add a constraint to normalization, validation and compatibility analysis together. Include examples of narrowing, widening and invalid input in tests.

## Reviewed model experiments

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
                              per-row JSON → verified Markdown or HTML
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

Timing uses wall-clock milliseconds around prediction, excluding setup and scoring. The first arm alternates by row, starting with the base. There is no warmup or repeated sampling, so means are descriptive and sensitive to caching. Failed generations also contribute time. Reports check the evaluation checksum, compare the saved examples with the requested partition and replay the raw predictions against the mocks. Recomputed scores must match at both row and summary level. The [HTML explorer](../tool_school/explorer.py) and Markdown renderer both use verified records. The HTML view reconstructs the pre-tokenization messages from the fingerprinted service snapshot and request. It escapes arbitrary outputs, embeds its own CSS and JavaScript and needs no server. Tool calls are formatted for readability. Expand Raw output to see the exact string. Safeguard reports like their source data.

## Failure analysis

The scorecard counts one [outcome](../tool_school/diagnostics.py) per prediction. An inference exception, parse failure, schema rejection or mock lookup failure takes priority. Otherwise a valid action can still choose the wrong tool, supply wrong arguments, miss a call, call unnecessarily or abstain for the wrong reason. Each arm’s counts sum to the number of evaluated requests. The default case highlights a wrong argument if present, then prioritizes cases where one arm succeeds. This display order does not change scoring.

The separate [argument-swap probe](probe.md) deliberately uses reviewed answers across all partitions to check the scorer. Run it via `python3 -m tool_school probe` after checking the manifest. Fixture HTML includes the same diagnostics under Stress test. Model reports exclude this panel so validation review does not expose held-out probes. Never use probe examples as training inputs or tuning feedback.

## Testing a proposed call

The call tester runs a [JavaScript implementation of the scoring rules](../tool_school/web/scorer.js) on the displayed case. It never executes a supplied function name. The service definition and response table are embedded in the HTML. Local changes leave the original comparison and its checksum untouched. The browser rejects integer arguments outside the JavaScript safe integer range. [Parity tests](../tests/test_browser_scorer.py) use Node.js when available to compare browser and Python outcomes.

## External comparisons

`export` emits a list of case IDs and chat messages for the selected partition. Collect one raw string per arm for every ID and use `evaluate --external --predictions responses.json`, followed by `report --external --html`. Add `--split validation` to all three commands for validation. The [external predictor](../tool_school/external.py) joins responses by case ID and matches complete prompts during replay. External runs store the response file’s content hash and use a separate filename prefix. The caller is responsible for recording the inference environment and ensuring both systems received the exported prompts.
