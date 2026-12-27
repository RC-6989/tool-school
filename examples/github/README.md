# GitHub REST API input audit

The two JSON documents here contain the inputs for `repos/get` and `teams/create` from [GitHub’s API descriptions, revision 969698b](https://github.com/github/rest-api-description/tree/969698b2f8d0d511d3ed208a3868d0772d4f5df6/descriptions/api.github.com). GitHub publishes them under the [MIT license](LICENSE.md). The [extraction script](../../scripts/extract_github.py) retains operation IDs, summaries, parameter definitions, JSON request schemas and success descriptions. It omits response bodies, examples outside the schema and unrelated operations.

## Reproduce the full check

From the repository root, retrieve both versioned JSON documents at the same revision. This optional step uses the network to read public data. The script checks both SHA-256 hashes before regenerating the excerpts.

```sh
mkdir -p runs/github
base=https://raw.githubusercontent.com/github/rest-api-description/969698b2f8d0d511d3ed208a3868d0772d4f5df6/descriptions/api.github.com
for version in 2022-11-28 2026-03-10; do
  curl -fsSL "$base/api.github.com.$version.json" -o "runs/github/$version.json"
done
python3 -S scripts/extract_github.py runs/github
git diff --exit-code -- examples/github
python3 -S -m tool_school diff runs/github/2022-11-28.json runs/github/2026-03-10.json --all --json > runs/github/report.json
```

The last command exits **2** because the audit is partial. The version 0.2.0 check compared 1,222 of 1,307 operation IDs. The other 85 have unsupported inputs such as regular expressions, schema-valued `additionalProperties` or overlapping `oneOf` branches. The report includes a reason per unsupported operation and the two input hashes.

| Operation | Field removed from the generated tool |
| --- | --- |
| `actions/create-workflow-dispatch` | `/body/return_run_details` |
| `issues/create` | `/body/assignee` |
| `issues/update` | `/body/assignee` |
| `orgs/update` | `/body/secret_scanning_push_protection_custom_link_enabled` |
| `teams/create` | `/body/permission` |

Run the following narrower check for just the five affected operations. It exits **1**.

```sh
python3 -S -m tool_school diff runs/github/2022-11-28.json runs/github/2026-03-10.json \
  -o actions/create-workflow-dispatch -o issues/create -o issues/update -o orgs/update -o teams/create
```

The audit compares the generated input contracts. Tool School closes the top level of a JSON request body unless the spec explicitly allows additional fields. A removed property can therefore break the generated tool even if a server would ignore it. This audit excludes response changes, undocumented behavior, model inference, and all 85 unsupported operations.
