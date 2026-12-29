# GitHub REST API input audit

The two JSON documents here contain the inputs for `repos/get`, `teams/create` and `dependabot/create-or-update-org-secret` from [GitHub’s API descriptions, revision 969698b](https://github.com/github/rest-api-description/tree/969698b2f8d0d511d3ed208a3868d0772d4f5df6/descriptions/api.github.com). GitHub publishes them under the [MIT license](LICENSE.md). The [extraction script](../../scripts/extract_github.py) retains operation IDs, summaries, parameter definitions, JSON request schemas and success descriptions. It omits response bodies, examples outside the schema and unrelated operations.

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

The last command exits **1**. Tool School 0.3.0 checked all 1,307 operation IDs and found six breaking input changes. Five fields disappeared. The sixth change narrows each repository ID in a list from a string or integer to an integer. The previous version of Tool School missed that change because it could not validate a regular expression elsewhere in the request.

| Operation | Input change |
| --- | --- |
| `dependabot/create-or-update-org-secret` | `/body/selected_repository_ids/0` now requires an integer |
| `actions/create-workflow-dispatch` | Removed `/body/return_run_details` |
| `issues/create` | Removed `/body/assignee` |
| `issues/update` | Removed `/body/assignee` |
| `orgs/update` | Removed `/body/secret_scanning_push_protection_custom_link_enabled` |
| `teams/create` | Removed `/body/permission` |

Run the following narrower check for just the six affected operations. It exits **1**.

```sh
python3 -S -m tool_school diff runs/github/2022-11-28.json runs/github/2026-03-10.json \
  -o dependabot/create-or-update-org-secret -o actions/create-workflow-dispatch -o issues/create -o issues/update -o orgs/update -o teams/create
```

The audit compares the generated input contracts. Tool School closes the top level of a JSON request body unless the spec explicitly allows additional fields. A removed property can therefore break the generated tool even if a server would ignore it. This audit excludes response changes, undocumented behavior, and model inference. See the [multi-service checks](../../docs/coverage.md) for results on other APIs.
