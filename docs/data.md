# Data card and extension guide

The original Tool School fixtures are synthetic English requests and invented local responses, distributed with this repository under MIT. They contain no customer records or live API observations. Use them to exercise a training and evaluation pipeline. They are too small and regular for a reliable estimate of model quality.

## Composition

Each service has two tools, four answerable requests, one missing required detail and one general knowledge question. The generator renders one request per fixture by substituting argument values into its template. It adds both abstention cases, then shuffles with an isolated seeded random generator. The seed affects order and provenance. The generator never samples away a case.

| Split at seed 42 | Families | Calls | Clarifications | No tool |
| --- | --- | ---: | ---: | ---: |
| Train | transit, library, parcel | 12 | 3 | 3 |
| Validation | weather | 4 | 1 | 1 |
| Held out | cinema | 4 | 1 | 1 |

The splitter shuffles sorted family names with its own seed, reserves the last family for testing and the preceding family for validation, and trains on the remainder. At least three families are required. Every tool name must be globally unique. Case-folded, whitespace-normalized questions must be unique too. Reviewers must check for renamed copies and semantic overlap manually. Similar wording, common concepts and prior exposure during base pretraining are possible. Keep the test partition fixed and out of tuning decisions.

## Add a service

1. Copy [cinema.json](../services/cinema.json) into a new file in the same directory. Use a lowercase identifier matching `[a-z][a-z0-9_]*` for the filename stem, `family`, tool names and argument names. Keep related endpoints in the same family.
2. Set `version` to integer 1. Give each tool a unique `name`, an informative `description` and `parameters`. This version supports a strict subset of JSON Schema. Use a closed object with `additionalProperties: false`, every property in `required`, and at least one property. Each property declares exactly a `type` (string or integer) and a nonempty, unique `enum` of that type. Strings must contain non-whitespace characters. Integer predictions must parse as integers. Booleans and decimal notation fail. Unsupported keywords and references fail on import.
3. Add at least one fixture per tool. Each distinct `call` maps to a single JSON `result`. Include every argument as a literal placeholder in `template`. Only simple named placeholders are allowed. Substitution runs once, so braces in argument values remain literal. No code, expressions or remote requests run. For example, the following fixture produces “How many seats are left for screening 31?” and returns 8 for that exact call. Schema-valid combinations without a fixture fail execution.

   ```json
   {
     "template": "How many seats are left for screening {screening}?",
     "call": {"tool": "seats_left", "arguments": {"screening": 31}},
     "result": 8
   }
   ```

4. Set `ambiguous` to a request missing information essential to identifying a single call. Its expected response is `{"abstain":"clarify"}`. Set `no_tool` to a question answerable without an API. Expect `{"abstain":"no_tool"}`.
5. Import, generate and inspect in a fresh workspace. Check every question, expected action, argument type, fixture outcome and ambiguity against the service documentation. Correct bad cases in the source and regenerate. Record the reviewer and pending-row hashes in your own approval file following [the sample](../samples/approvals.json). Use a public-safe reviewer identifier. The included approvals reflect assistant review of synthetic examples, without independent human annotation.

```sh
python3 -m tool_school --work runs/custom import services
python3 -m tool_school --work runs/custom generate --seed 42
python3 -m tool_school --work runs/custom inspect
# After recording reviewed hashes in runs/custom/approvals.json
python3 -m tool_school --work runs/custom review runs/custom/approvals.json
python3 -m tool_school --work runs/custom split --seed 42
python3 -m tool_school --work runs/custom check
```

## Audit trail

Generated rows carry a family/index ID, question, kind, target, review status and reviewer, plus the generator version, seed, service SHA-256 and zero-based fixture path or abstention field. IDs can be reused after changing a fixture, so approvals bind to complete pending-row contents. The manifest hashes the services and ordered reviewed rows. Verification regenerates every example and recomputes the split to detect stale artifacts, missing cases, unapproved rows and reassigned families. Hashes provide consistency checks. Anyone with write access can regenerate them, so use trusted sources and review changes in version control.

## Python interface

Run this read-only example from the repository root with Python 3.9 or newer.

```python
from tool_school import data

services = data.read_services("services")
rows = data.generate(services, seed=42)
data.validate_rows(services, rows)
example = next(row for row in rows if row["id"] == "cinema-2")
service = services[example["family"]]
data.validate(service, example["target"])
assert data.execute(service, example["target"]) == 8
assert example["review"] == {"status": "pending", "reviewer": None}
```

The CLI checks pending-row hashes before passing selected IDs to
`review(services, rows, ids, reviewer)`. The Python function returns a copy and
trusts its caller to have reviewed the selected IDs. `validate_rows` accepts
pending drafts so they can be inspected. Both `split(services, rows, seed)`
and `verify(services, rows, manifest)` require every row to have an approved
status and a nonblank reviewer. Validation failures raise `ValueError`.

Version 1 hashes use SHA-256 over the UTF-8 bytes of
`json.dumps(value, sort_keys=True, allow_nan=False)` with Python's default
separators and ASCII escaping. Preserve array order, including the order of
fixtures. Changing the generation seed changes pending-row hashes. Changing
only the split seed reallocates families without rewriting examples.

### JSON limits and numeric precision

Use UTF-8 JSON. Import rejects unpaired Unicode surrogates in keys and values.
Keep nesting within 64 levels, counting the enclosing family map. Valid escaped
surrogate pairs decode to one Unicode character.

Fixture results may include finite floating-point numbers. Python parses decimal
and exponent notation as binary64 floats, so values can round or underflow to
zero. Hashes cover the parsed values and may coincide for different decimal
spellings. Use strings or scaled integers for exact quantities. Integer tool
arguments must use integer JSON syntax, even when a float would round to the
same number.

## Customer support example

`sh scripts/demo.sh support` imports both `services/` and [the orders service](../samples/support/services/orders.json), generates examples at seed 42, applies both approval files and splits at seed 7. The [script](../scripts/demo.sh) shows each command. The orders service contributes six calls, one request with an unspecified refund amount and one general question. The test includes a deliberately narrow set of accepted payment amounts and destinations. These are invented test values. The mock has no payment integration or persistent state.

Each seed selects whole services. Keep the split fixed while tuning. The five-service benchmark above and the six-service support example have different training and test sets, so their totals are not directly comparable.
