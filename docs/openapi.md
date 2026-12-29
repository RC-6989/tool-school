# Generating and checking tools

Use a trusted local [OpenAPI 3.0](https://spec.openapis.org/oas/v3.0.3.html) or [3.1](https://spec.openapis.org/oas/v3.1.0.html) document in UTF-8 JSON. Export YAML as JSON first. Tool School reads the parts that describe function inputs. Validate the original API document separately.

## Select operations

```sh
api=examples/github/2026-03-10.json
python3 -m tool_school catalog "$api" --check --json
python3 -m tool_school build "$api" -o repos/get -o teams/create --format contract
```

Catalog lists IDs, methods and paths, including operations whose inputs may be unsupported. Without an operation ID, use the quoted method and path from the catalog. Use `--check` to compile every operation and return the supported tool names, input digest and reasons for exclusions. Exit 2 indicates incomplete coverage. Add `--examples` to validate inline media-type examples against the generated body schemas. With complete coverage, a mismatch or zero examples exits 1. The check reads `example` and `examples.*.value` on the selected media type. It never fetches external examples. The report includes example labels and error paths, so treat it as private.

Build requires an explicit selection. It rejects name collisions and unsupported selections before emitting any output.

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

- Arguments are grouped under `path`, `query`, `header` and `body`. Required parameters make the corresponding group required. An operation parameter overrides the path-level declaration of the same name and location. Cookie parameters and common credential headers are rejected. Keep credentials outside model inputs.
- The contract’s `mediaType` specifies the chosen request representation. JSON takes priority, then URL-encoded forms, multipart, plain text, binary, tar, JSON Lines and other supported text or +json types. Forms use logical fields. The caller handles wire encoding. Text uses strings and binary fields take base64. Tool School never opens a filename or reads an upload. Missing body schemas impose no value constraint.
- Path, query and header groups reject undeclared fields. A top-level object body defaults to closed unless the spec explicitly permits extra fields. Composite bodies retain their branch rules. Nested objects default to open. A map may provide a schema for each extra value. Read-only object properties are prohibited on input and excluded from required fields. This includes fields declared read-only in a sibling `allOf` branch on the same object. A read-only annotation on a standalone parameter does not remove that parameter.
- Validation checks types, enums, constants, required fields, inclusive and exclusive bounds, multiples, string lengths, unique arrays and size limits. Integer syntax is strict. Decimal numbers use Python binary64 precision. `multipleOf` uses exact ratios of the resulting decimal strings.
- All `allOf` branches must pass, at least one `anyOf` branch must pass and exactly one `oneOf` branch must pass. Sibling constraints still apply. Type-disjoint alternatives can use `anyOf` without changing the result. `not` excludes matching inputs. Discriminator metadata does not override branch validation.
- [Pattern matching](../tool_school/patterns.py) supports a bounded subset of regular expressions including classes, groups, alternation, repetition, lookahead and single-literal negative lookbehind. Flags, backreferences and most lookbehind are unsupported. Limits are 512 pattern characters, 32 group levels, 4,096 for explicit repeat bounds, 65,536 input characters and two million position visits. Unsupported syntax and work limits produce errors.
- The compiler resolves local object references within a depth and expansion budget. Local cycles that descend through properties, array items or map values retain their recursive rules as `$defs` and `$ref`. External references, non-consuming cycles, path item references and constraint siblings on references are rejected. The validator limits input nesting to 64 levels and evaluation to 100,000 schema visits per call. Descriptions and summaries may accompany a reference. There is no external reference loader.
- Descriptions, titles, defaults and most formats are annotations. Tool School checks input structure and routes. It cannot predict permission changes, server defaults, response compatibility or how a model interprets descriptions. Use trusted specifications. [Coverage measurements](coverage.md) list known exceptions.

## Schema warnings

The compiler reports each interpretation of inconsistent input schemas. `catalog --check --json` indexes warnings by operation ID. `build --format contract` retains them on each tool. Other build formats send warnings to standard error so the definition array remains valid JSON. `diff` reports warnings for both versions. Use `--fail-on-warning` with these commands or `validate` to exit 1 on a warning. A blocked build emits no definitions. Exit 2 still takes priority for unsupported input.

- If a required body key has no property schema and the source permits extra fields, the generated contract requires its presence. The source gives no rule for the value. If a closed alternative forbids one of its own required fields, it stays impossible. An entire set of impossible alternatives fails compilation.
- A string enum containing null on a non-nullable field accepts only its string members. This preserves the intersection of type and enum.
- A numeric or length bound placed on the wrong type is interpreted as a count for arrays, a length for strings or a numeric bound for numbers. The tighter of two bounds wins. Misplaced item counts and uniqueness on an item apply to its enclosing array. These conservative choices may reject values the server accepts. Review the warning or fix the specification.
- A redundant list of required keys on an array is removed only when the object item schema enforces the same keys.

Each warning gives the schema path and reason. Where applicable, `fields` names affected keys, `variant` identifies a single record type and `applied` reports the effective bound. A declaration in another unconditional `allOf` branch counts for that object. An alternative cannot use a sibling alternative’s declaration. See the [warning inventory](schema-warnings.md) for examples.

The compiler does not change the input document. Use your own reviewed version of the specification if a warning conflicts with the API’s documented intent. Provider-specific arrays contain schemas only. Save the contract or the catalog report to preserve warnings.

## Migration policy

```sh
python3 -m tool_school diff examples/github/2022-11-28.json examples/github/2026-03-10.json \
  -o repos/get --json
```

Use the current version first. Removed tools, route or media type changes, new required fields, closed-field removals and tighter constraints are breaking. Default changes are advisory. Complex composition, multiple and pattern changes are flagged conservatively for review. Local comparisons can flag a change masked by another constraint. A JSON Pointer identifies the field, with `/0` representing an array element and the empty string representing the whole input.

Use `--all` for discovery. The report includes exact input hashes, coverage, changes and unsupported operation IDs. Incomplete coverage exits 2 even if other operations have breaking changes. With explicit selection an unsupported input is a command error. A missing ID on one side represents an addition or removal. An ID absent from both documents is an error.

Add `--calls file.jsonl` to check [recorded inputs](recordings.md) against both catalogs. The denominator for newly invalid calls is the number valid under the current contract. Previously invalid inputs, unrecognized tools, invalid responses and runs with no calls also fail the recording check. This prevents an unusable recording from passing a migration. A static breaking change still fails even if no recorded call exercises it.
