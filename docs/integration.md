# Validating calls in an agent

Use Python 3.9 or later. The library uses only the standard library. Load the tools your application authorizes for this task and keep that set independent of the model’s response.

## Start with existing tools

`Toolset(definitions)` takes a nonempty list of function definitions. Supported input fields are OpenAI Responses `parameters`, Chat Completions `function.parameters`, Anthropic `input_schema` and MCP `inputSchema`. Provide object input schemas and unique names. For an MCP tool list, pass the descriptors in its `tools` array. SDK objects should be converted to JSON-compatible dictionaries.

```python
from tool_school import Toolset

def prepare(definitions):
    tools = Toolset(definitions)
    return tools, tools.definitions("anthropic")
```

Use `tools.names` to inspect the allowlist. Exported definitions are detached copies. Conversion preserves function names, descriptions and supported input constraints. It does not preserve provider-specific settings, authorization or output metadata. Review the [schema subset](openapi.md) before converting.

## Start with OpenAPI

```python
from tool_school import Toolset

tools = Toolset.from_openapi(
    "examples/github/2026-03-10.json",
    ["repos/get"],
    fail_on_warning=True,
)
tools.validate("repos_get", {"path": {"owner": "RC-6989", "repo": "tool-school"}})
```

Select operations explicitly. Use `tools.warnings` to review compiler diagnostics if you allow warnings. OpenAPI inputs are grouped by request location. Existing function definitions retain their original argument shape.

## Check a completed response

```python
def review_turn(tools, response):
    try:
        calls = tools.validate_response(response, require_call=False, max_calls=3)
    except ValueError as error:
        return {"accepted": False, "reason": str(error)}
    return {"accepted": True, "calls": calls}
```

Pass a complete [supported response](providers.md). A valid result is an ordered list of name and arguments dictionaries. Text and refusals yield an empty list. Set `require_call=True` where a text reply cannot finish the task. The call limit applies per response. One malformed, unknown or invalid call rejects the entire batch. Keep the original response for provider call IDs. Use `tools.validate(name, arguments)` for a single decoded function call, including an MCP request.

Tool School never runs the handler. Apply application authorization, rate limits, user confirmation and idempotency rules before dispatch. Schema validation cannot tell whether the user meant a particular amount or destination. Errors may contain field names. Keep diagnostics private.

## Check existing logs

```sh
python3 -m tool_school validate tools.json calls.jsonl --definitions --json > validation.json
```

Use a JSON array of function definitions and [one recording per line](recordings.md). The exit status is 1 for failed calls or no calls and 2 for invalid inputs. In OpenAPI workflows use `validate api.json calls.jsonl -o repos/get --fail-on-warning` to enforce the original compiler warnings.
