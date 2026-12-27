# Generating and checking tools

Use a trusted local [OpenAPI 3.0](https://spec.openapis.org/oas/v3.0.3.html) or [3.1](https://spec.openapis.org/oas/v3.1.0.html) document in UTF-8 JSON. Export YAML as JSON first. Tool School reads the parts that describe function inputs. Validate the original API document separately.

## Select operations

```sh
api=examples/github/2026-03-10.json
python3 -m tool_school catalog "$api" --json
python3 -m tool_school build "$api" -o repos/get -o teams/create --format contract
```

Catalog lists IDs, methods and paths, including operations whose inputs may be unsupported. Without an operation ID, use the quoted method and path from the catalog. Build requires an explicit selection. It rejects name collisions and unsupported selections before emitting any output.

Tool names preserve ASCII letters, numbers, hyphens and underscores. Other runs of characters become one underscore. Longer names use a 51-character prefix, underscore and 12 hex characters of the original ID’s SHA-256. The contract maps each name back to its original ID, HTTP method and path template.

| Format | Output |
| --- | --- |
| `responses` (default) | [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling) function tools |
| `chat` | OpenAI Chat Completions nested functions |
| `anthropic` | [Anthropic](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) tools with `input_schema` |
| `mcp` | [MCP](https://modelcontextprotocol.io/specification/latest/server/tools) tool descriptors with `inputSchema` |
| `contract` | Name-indexed mapping with routing metadata and input schemas |

All provider formats emit an array. OpenAI definitions set `strict: false` to preserve optional fields. Check the provider’s model-specific schema and size limits. No SDK, HTTP client, MCP server or live credentials are involved. Inspect descriptions and defaults before sharing a specification with any model.

## Input rules

- Tool arguments are grouped by location under `path`, `query` and `body`. Empty parameter groups are omitted. Required parameters make their group required. An operation parameter overrides the path-level declaration of the same name and location.
- Path and query groups reject undeclared fields. JSON request bodies use `application/json`. Top-level object bodies default to closed unless `additionalProperties` is explicit. Nested objects default to open. Header and cookie parameters are unsupported. Keep authentication outside model inputs.
- The compiler resolves local object references with a depth and expansion budget. External references, recursive references, reference siblings and path item references are rejected. There is no network or filesystem reference loader.
- Types include string, integer, number, boolean, object and array. The validator supports enums, required properties, boolean `additionalProperties`, inclusive numeric bounds, string lengths, array item schemas, item and property counts, nullable types, `anyOf` and type-disjoint `oneOf`. It treats integer syntax strictly. An integral float cannot satisfy an integer field. Floating-point values use Python binary64 precision.
- Descriptions, titles, formats and defaults are annotations. Tool School neither validates formats nor fills defaults. Unsupported constraints include regular expressions, `allOf`, overlapping `oneOf`, conditional schemas and schema-valued `additionalProperties`. The compiler rejects unsupported schema constraints instead of deleting them.
- The check covers input structure and routes. It cannot predict serialization details, permission changes, server defaults, response compatibility or a model’s interpretation of documentation. Only process trusted specifications of reasonable size.

## Migration policy

```sh
python3 -m tool_school diff examples/github/2022-11-28.json examples/github/2026-03-10.json \
  -o repos/get --json
```

Use the current version first. Removed tools, route changes, new required fields, closed-field removals and tighter constraints are breaking. Default changes are advisory. Local constraint comparisons can flag a change masked by another constraint. A JSON Pointer identifies the field, with `/0` representing an array element and the empty string representing the whole input.

Use `--all` for discovery. The report includes exact input hashes, coverage, changes and unsupported operation IDs. Incomplete coverage exits 2 even if other operations have breaking changes. With explicit selection an unsupported input is a command error. A missing ID on one side represents an addition or removal. An ID absent from both documents is an error.

Add `--calls file.jsonl` to check [recorded inputs](recordings.md) against both catalogs. The denominator for newly invalid calls is the number valid under the current contract. Previously invalid inputs, unrecognized tools, invalid responses and runs with no calls also fail the recording check. This prevents an unusable recording from passing a migration. A static breaking change still fails even if no recorded call exercises it.
