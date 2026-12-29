# Tool School

Tool School generates AI tool definitions from OpenAPI and checks whether an API update will break the calls an assistant makes. It runs locally with Python 3.9+ and the standard library.

An API team can change a request field without touching the code that describes it to a model. Tool School lets the team generate those definitions from the API itself, check the proposed change in CI and identify which recorded calls need updating. It never sends a request to the service.

[OpenAPI support](docs/openapi.md) · [Recorded calls](docs/recordings.md) · [API coverage](docs/coverage.md) · [Contributing](CONTRIBUTING.md)

## Check an API upgrade

GitHub removed the `permission` field from team creation and stopped accepting string repository IDs when setting a Dependabot organization secret. This check uses [two excerpts of GitHub’s REST API definitions](examples/github/), included in the repository. After cloning, all commands work offline.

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

Tool School compared **all 1,307 operations** in [two GitHub API versions](examples/github/README.md) and found six breaking input changes. It also compiled 612/612 Stripe, 71/71 National Weather Service, 549/554 Vercel and 4,106/4,159 Cloudflare operations. [Coverage and reproduction instructions](docs/coverage.md) explain what passed, what remains unsupported and how the generated tools were tested locally.

## Generate tools for an assistant

List the available operations, then choose which ones the assistant can see. Replace the input file with your own OpenAPI 3.0 or 3.1 JSON document.

```sh
spec=examples/github/2026-03-10.json
python3 -m tool_school catalog "$spec"
python3 -m tool_school build "$spec" -o repos/get --format responses > tools.json
```

`tools.json` contains the array for the OpenAI Responses API’s `tools` parameter. The generated `repos_get` function requires `path.owner` and `path.repo`. Repeat `-o` for more functions. Choose `chat`, `anthropic` or `mcp` for other clients, or `contract` to keep the HTTP method and path template alongside each schema.

To use the same definitions in Python, load the file from an application with Tool School on its import path.

```python
from pathlib import Path
from tool_school import contracts, openapi

spec = openapi.load(Path("examples/github/2026-03-10.json"))
tools = openapi.compile_tools(spec, ["repos/get"])
definitions = openapi.definitions(tools, "anthropic")

def check_call(name, arguments):
    if name not in tools:
        raise ValueError("Unknown tool")
    contracts.validate(tools[name]["parameters"], arguments)
```

The application controls authorization and execution. Tool School checks the inputs. [Supported schemas and limitations](docs/openapi.md) include local references, JSON request bodies, nested objects, arrays and unions.

## Check a release in CI

Use the operation IDs your integration exposes. No API keys, inference or recordings are needed for a schema check.

```sh
python3 -m tool_school diff current.json proposed.json -o repos/get -o teams/create --json > changes.json
```

| Exit | Meaning |
| --- | --- |
| 0 | All selected operations passed |
| 1 | A breaking change or failed call check needs attention |
| 2 | Input error or incomplete coverage. With `--all`, inspect `unsupported` in the JSON report |

If you have [saved responses](docs/recordings.md), add `--calls calls.jsonl` to the diff to see which previously valid calls would fail. You can also validate a single run or compare proposed calls against reviewed answers.

```sh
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
