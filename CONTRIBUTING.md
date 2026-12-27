# Contributing

Start with a small reproducible change. Describe which behavior it improves and include a regression test. Run these from the repository root.

```sh
python3 -S -m unittest discover -s tests -v
sh scripts/demo.sh
ruff check .
```

The first two commands work without dependencies. Lint uses Ruff 0.11.12 in CI. The optional model smoke test needs the packages in requirements.txt and a normal Python invocation without `-S`. Report skips explicitly.

- For a new schema feature cover normalization, validation and migration checks. For a provider format test tool calls, abstentions and incomplete output. See [architecture](docs/architecture.md).
- Follow the [service guide](docs/data.md) for synthetic fixtures. Group related endpoints, inspect generated requests, and document approval provenance. Adding a family changes the experiment. Recompute and disclose split assignments.
- Keep core imports dependency-free, preserve fail-closed validation and add tests for malformed and adversarial inputs. Never wire model text to external execution.
- Keep real measurements separate from scripted outputs. Include denominators, config, code revision, hardware and split fingerprint with empirical claims. Use validation to tune.
- Use synthetic test inputs or licensed public specifications with documented provenance. Exclude credentials, private logs, generated reports, models and caches. Review your diff before opening a PR. Contributions are under the [MIT license](LICENSE).

The [manual CPU smoke workflow](.github/workflows/model-smoke.yml) installs the optional stack on a GitHub runner and uses randomly initialized tiny weights with Hub access disabled. It runs only when dispatched, independently of the offline push and pull request checks.
