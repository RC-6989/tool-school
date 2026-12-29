# Tool School

Tool School is a Python library and CLI for teams building AI agents. It turns OpenAPI endpoints into tool definitions, validates the calls an agent proposes and checks whether an API upgrade would break existing integrations.

Use it before dispatching a tool call or in CI when an API, prompt or model changes. It runs locally with Python 3.9+ and the standard library. No credentials or inference are required.

[OpenAPI support](docs/openapi.md) · [Recorded calls](docs/recordings.md) · [API coverage](docs/coverage.md) · [Live checks](docs/live-checks.md) · [Contributing](CONTRIBUTING.md)

## Check an API upgrade

GitHub removed the `permission` field from team creation and stopped accepting string repository IDs when setting a Dependabot organization secret. This check uses [two excerpts of GitHub’s REST API definitions](examples/github/), included in the repository. The [full comparison](examples/github/README.md) checks 1,307 operations and identifies six breaking changes.

```sh
git clone https://github.com/RC-6989/tool-school.git
cd tool-school
python3 -m tool_school diff examples/github/2022-11-28.json examples/github/2026-03-10.json --all
```

```text
BREAK dependabot_create-or-update-org-secret "/body/selected_repository_ids/0" branch_removed
BREAK teams_create "/body/permission" property_removed
3/3 operations checked, 2 breaking changes
```

Exit **1** means at least one existing call could break. The two affected tools need different fixes. Remove `body.permission` from team creation and pass repository IDs as integers to Dependabot. The third operation, `repos/get`, is unchanged.

## Check your API

```sh
python3 -m tool_school catalog openapi.json --check
python3 -m tool_school catalog openapi.json --check --examples --json > audit.json
```

The first command lists operations that cannot be compiled and explains why. The second also validates request examples embedded in the specification. A mismatch can reveal stale documentation before anyone copies it into an integration.

The [coverage check](docs/coverage.md) compiled 6,703 operations across five API specifications, counting GitHub’s newer version once. [32 operations need review](docs/schema-warnings.md). For example, three Vercel DNS record types require a field their own schema forbids. Add `--fail-on-warning` to stop a build when a selected operation has a warning.

[Live checks](docs/live-checks.md) verified one read each against GitHub, the National Weather Service, Cloudflare and Vercel. Stripe returned 401 without credentials. The checks run separately from the CLI and never send a write request.

## Generate tools for an assistant

List the available operations, then choose which ones the assistant can see. Replace the input file with your own OpenAPI 3.0 or 3.1 JSON document.

```sh
spec=examples/github/2026-03-10.json
python3 -m tool_school catalog "$spec"
python3 -m tool_school build "$spec" -o repos/get --format responses > tools.json
```

`tools.json` contains the array for the OpenAI Responses API’s `tools` parameter. The generated `repos_get` function requires `path.owner` and `path.repo`. Repeat `-o` for more functions. Choose `chat`, `anthropic` or `mcp` for other clients, or `contract` to keep the HTTP method and path template alongside each schema.

## Check calls inside an agent

Create a `Toolset` once at startup. The same allowlist supplies the model’s tool definitions and checks its response before your application runs a handler.

```python
from tool_school import Toolset

tools = Toolset.from_openapi(
    "examples/github/2026-03-10.json", ["repos/get"], fail_on_warning=True
)
definitions = tools.definitions("responses")

def checked_calls(response):
    return tools.validate_response(response.model_dump(mode="json"), max_calls=1)
```

Already have tool definitions? Pass an array of OpenAI, Anthropic or MCP function descriptors directly to `Toolset`. There is no OpenAPI conversion step.

```python
import json
from tool_school import Toolset

with open("tools.json", encoding="utf-8") as source:
    tools = Toolset(json.load(source))

def check_call(name, arguments):
    tools.validate(name, arguments)
```

An unknown name or invalid argument raises `ValueError`. A response containing several calls passes only when every call passes. No tool runs during validation. The application still handles permissions, user intent and dispatch. See [Python integration](docs/integration.md) for response formats, batching and error handling.

## Check a release in CI

Use the operation IDs your integration exposes. No API keys, inference or recordings are needed for a schema check.

```sh
python3 -m tool_school diff current.json proposed.json -o repos/get -o teams/create --json > changes.json
```

| Exit | Meaning |
| --- | --- |
| 0 | All selected operations passed |
| 1 | Breaking change, failed check or warning blocked by policy |
| 2 | Input error or incomplete coverage. With `--all`, inspect `unsupported` in the JSON report |

If you have [saved responses](docs/recordings.md), add `--calls calls.jsonl` to the diff to see which previously valid calls would fail. You can also validate a single run or compare proposed calls against reviewed answers.

```sh
python3 -m tool_school validate tools.json calls.jsonl --definitions
python3 -m tool_school validate proposed.json calls.jsonl -o repos/get -o teams/create
python3 -m tool_school compare reviewed.jsonl candidate.jsonl --baseline previous.jsonl \
  --json results/check.json --junit results/check.xml
```

The comparison matches cases by ID. A new failure blocks the change even if another case was fixed. Reports omit argument values by default. Keep recordings and reports private.

## Setup and development

Run from the checkout as shown above, or use `python3 -m pip install .` in a virtual environment for the `tool-school` command. Installing the package may fetch build tools. For a missing module error, run from the repository root with the same Python interpreter. For an unsupported operation, use `catalog openapi.json --check --json` to locate the constraint, then select only the operations your application needs.

```sh
python3 -m tool_school --help
python3 -S -m unittest discover -s tests -v
```

The separate [model evaluation workflow](docs/experiments.md) builds reviewed training data from local mock services and reserves entire services for testing. It supports optional [LoRA training](docs/model.md). Its scripted predictions test the scorer only. No model performance or training improvement is claimed.

[Architecture](docs/architecture.md) · [Data guide](docs/data.md) · [Model card](docs/model.md) · [MIT license](LICENSE)
