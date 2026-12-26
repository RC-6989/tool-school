# Argument-swap probe

Can a call execute successfully and still answer the wrong question? In `cinema-2`, the user asks about screening 31. The mock returns 8 seats. Changing the screening to 63 returns 15 seats. Both calls pass schema validation and execute, but only the first answers the request.

Run from the repository root with the default workspace.

```sh
sh scripts/demo.sh
python3 -m tool_school probe > runs/demo/probe.json
```

The [probe](../tool_school/diagnostics.py) verifies the manifest and replays reviewed calls across **all splits**. Each control uses the expected call. Its mutation uses the first fixture for the same tool that differs in exactly one argument. Calls without a match count as skipped. Abstentions are excluded.

## Seed 42 results

Each cell shows passes per eligible call, **control → mutation**. All 20 calls were eligible. None were skipped.

| Family | Schema valid | Mock executed | Task succeeded |
| --- | --- | --- | --- |
| Cinema | 4/4 → 4/4 | 4/4 → 4/4 | 4/4 → 0/4 |
| Library | 4/4 → 4/4 | 4/4 → 4/4 | 4/4 → 0/4 |
| Parcel | 4/4 → 4/4 | 4/4 → 4/4 | 4/4 → 0/4 |
| Transit | 4/4 → 4/4 | 4/4 → 4/4 | 4/4 → 0/4 |
| Weather | 4/4 → 4/4 | 4/4 → 4/4 | 4/4 → 0/4 |
| **Total** | **20/20 → 20/20** | **20/20 → 20/20** | **20/20 → 0/20** |

The wrong values were deliberately selected to execute. Task success requires both the exact expected call and its result, so even coincidentally equal results cannot rescue a wrong argument. This checks the scorer only. It measures neither model accuracy nor how often real errors execute. Inspect `cases` in the JSON for paired calls, checks, results and outcomes.
