# Reading recorded function calls

Pass one completed provider response to `tool_school.providers.extract`.
It preserves call order and duplicates. A text answer returns an empty list,
even if the prose looks like a command. The parser never contacts a provider,
executes a tool or checks the calls against a service schema.

```python
from tool_school.providers import extract

response = {
    "status": "completed",
    "output": [
        {"type": "function_call", "name": "forecast", "arguments": '{"city":"Lyon"}'}
    ],
}
assert extract(response) == [{"name": "forecast", "arguments": {"city": "Lyon"}}]
```

## Supported recordings

| Format | Calls | Completion checks when present |
| --- | --- | --- |
| [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | Exactly one choice at index zero, or its assistant message directly. Each `tool_calls` entry has type `function` and a nested `function` with `name` and JSON string `arguments`. | `finish_reason` must be `tool_calls` for calls or `stop` for a text answer. |
| [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling) | Each `output` item of type `function_call` carries `name` and JSON string `arguments`. Reasoning items are ignored. Text and refusal blocks in assistant messages are accepted. | Response and item `status` must be `completed`. Errors and incomplete details fail validation. |
| [Anthropic Messages](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) | Each `content` block of type `tool_use` carries `name` and an `input` object. Text can accompany calls. Thinking blocks are ignored. | `stop_reason` must be `tool_use` for calls or `end_turn` for text. |

Keep terminal fields when recording. Compact fixtures may omit them, so extraction
cannot establish completeness if they were stripped. IDs, usage and timestamps
are unnecessary. Record only completed turns. Streaming deltas, legacy Chat
`function_call`, built-in tools, custom tool types, empty output lists and
reasoning-only turns are unsupported. One invalid item rejects the entire turn
with a short `ValueError` that omits the recorded payload.

## JSON and privacy

Use `tool_school.evaluation.parse` to decode a raw JSON object before calling
`extract`. A normal dictionary cannot recover duplicate keys discarded by an
earlier decoder. OpenAI argument strings are parsed separately and must encode
one object with unique keys and finite numbers. Anthropic input must already
be an object. Argument nesting is limited to 64 levels.

Use synthetic or redacted recordings. Remove sensitive values before saving
traces or sharing diffs. Returned calls retain the original names and arguments.
Text-only answers and refusals yield no calls, which says nothing about whether
the answer was appropriate.

Run the offline parser tests with `python3 -B -m unittest tests.test_providers -v`.
