# Check recorded calls offline

Save one JSON object per line. Choose a stable case ID before inference and use the same ID for each run. IDs and optional group names must be printable, nonblank strings up to 256 characters. Keep these labels and all field names free of private data.

## Record a response

For a completed SDK response that supports `model_dump`, write the response envelope alongside its case ID. Redact private content first. A different provider can use the same ID in a second file.

```python
import json

def record(stream, case_id, response):
    row = {"id": case_id, "response": response.model_dump(mode="json")}
    stream.write(json.dumps(row, allow_nan=False) + "\n")
```

Tool School reads [OpenAI Chat Completions, Responses and Anthropic Messages](providers.md). OpenAI Batch result lines can be used directly. Their `custom_id` identifies each case and the response body must carry a supported completion. Streaming chunks, provider-hosted tools and multiple choices are unsupported. Text answers and refusals both represent zero tool calls.

For a compact reference or a new provider, write `{"id": case_id, "group": suite, "calls": calls}` where `calls` is a list of `{"name": function_name, "arguments": argument_object}` dictionaries. An empty list expects no tool. Omit `group` to use the default group, `all`. Each line contains either `calls` or `response`. See [extract](../tool_school/providers.py) for the provider boundary.

## Validate against an API

```sh
python3 -m tool_school validate api.json recorded.jsonl -o repos/get --json
python3 -m tool_school diff api.json proposed.json -o repos/get --calls recorded.jsonl --json
```

Use the names and argument groups produced by [build](openapi.md). A call that passes the schema can still be the wrong action. For that question, compare with reviewed answers.

## Compare with a reference

```sh
python3 -m tool_school compare reviewed.jsonl candidate.jsonl
python3 -m tool_school compare reviewed.jsonl candidate.jsonl --baseline previous.jsonl \
  --max-regressions 0 --max-failures 3 --json results/check.json --junit results/check.xml
```

Without a baseline every difference fails by default. Set `--max-failures` to tolerate a specific number. With a baseline the default policy blocks newly failing cases and tolerates existing failures. The optional total cap still applies. A known-good provider export can stand in for the reference. That measures agreement, and cannot establish correctness independently.

- Order, duplicate counts, argument types, nested values and no-call decisions must agree. Use `--unordered` only for independent calls. Nested arrays remain ordered. Case order in the file does not matter.
- JSON reports give the first difference per case, group totals from the reference, settings and SHA-256 hashes of the exact input bytes. A pointer such as `/0/arguments/body/name` identifies the first call’s body field. JUnit marks **every** mismatch as a failure even if thresholds let the CLI pass.
- Exit 0 means the gate passed. Exit 1 includes any missing candidate or invalid provider response regardless of thresholds. These count separately from ordinary regressions. Invalid reference or baseline responses, incomplete baselines, malformed JSONL, invalid compact calls, extra IDs and duplicate keys or IDs exit 2.
- The CLI retains normalized calls in memory. `--limit` bounds console details, not the saved reports. `--show-values` exposes differing values in all outputs. By default reports still contain IDs, groups and field paths. Report files are replaced on rerun. Use dedicated paths outside source control.

These checks never run a model or send a tool request. They do not assess text quality, latency or real side effects.
