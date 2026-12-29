"""Exercise public API descriptions locally. See docs/coverage.md for sources."""
import argparse
import json
from pathlib import Path

from tool_school import contracts, openapi

# Deliberately constructed contract tests, not recorded model or server responses.
CASES = {
    "stripe": [
        ("PostPaymentIntents", {"body": {"amount": 1200, "currency": "usd"}},
         {"body": {"amount": "1200", "currency": "usd"}}),
        ("PostCustomers", {"body": {"metadata": {"tier": "standard"}}},
         {"body": {"metadata": {"tier": False}}}),
    ],
    "weather": [
        ("point", {"path": {"latitude": 38.8951, "longitude": -77.0364}},
         {"path": {"latitude": 38.89512, "longitude": -77.0364}}),
        ("gridpoint_forecast", {"path": {"wfo": "LWX", "x": 97, "y": 71},
                                "header": {"Feature-Flags": ["forecast_temperature_qv"]}},
         {"path": {"wfo": "LWX", "x": 97, "y": 71}, "header": {"Feature-Flags": ["invalid"]}}),
        ("alerts_active_zone", {"path": {"zoneId": "CAZ041"}}, {"path": {"zoneId": "CAZ41"}}),
    ],
    "cloudflare": [
        ("zones-get", {"query": {"status": "active", "page": 1}}, {"query": {"page": 0}}),
    ],
    "vercel": [
        ("getProject", {"path": {"idOrName": "project"}}, {"path": {"idOrName": 42}}),
    ],
    "2022-11-28": [
        ("markdown/render-raw", {"body": "# Heading"}, {"body": {"text": "# Heading"}}),
    ],
    "2026-03-10": [
        ("repos/upload-release-asset", {"path": {"owner": "org", "repo": "repo", "release_id": 1},
                                       "query": {"name": "note.txt"}, "body": "YWJj"},
         {"path": {"owner": "org", "repo": "repo", "release_id": 1},
          "query": {"name": "note.txt"}, "body": "/tmp/not-a-file"}),
    ],
}


def exercise(path):
    spec = openapi.load(path)
    results = openapi.audit(spec, examples=True)
    for operation, accepted, rejected in CASES[path.stem]:
        tool = next(iter(openapi.compile_tools(spec, [operation]).values()))
        contracts.validate(tool["parameters"], accepted)
        try:
            contracts.validate(tool["parameters"], rejected)
        except ValueError:
            continue
        raise AssertionError(f"{operation}: invalid input accepted")
    # Check every supported operation through all output encoders and a JSON round trip.
    tools = openapi.compile_tools(spec, list(results["supported"]))
    for target in ("chat", "responses", "anthropic", "mcp"):
        definitions = openapi.definitions(tools, target)
        if len(definitions) != len(tools) or json.loads(json.dumps(definitions, allow_nan=False)) != definitions:
            raise AssertionError(f"{path.name}: failed {target} serialization")
    results["input_pairs"] = len(CASES[path.stem])
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory of public JSON specs")
    args = parser.parse_args()
    for name in CASES:
        report = exercise(args.directory / (name + ".json"))
        examples = report["examples"]
        print(f"{name:14}  {report['compiled']}/{report['total']} compiled   "
              f"{examples['passed']}/{examples['checked']} inline examples matched   "
              f"{report['input_pairs']} input pair(s) passed   {report['sha256']}")
