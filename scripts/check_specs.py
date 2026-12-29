"""Exercise public API descriptions locally. See docs/coverage.md for sources."""
import argparse
import json
from pathlib import Path

from scripts import constraint_cases, recursive_cases
from tool_school import Toolset, contracts, openapi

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


# Alternative requirements that are not declared on their enclosing object.
campaign = {"name": "Cleanup", "description": "Test", "ends_at": "2030-01-01T00:00:00Z"}
alerts = [{"repository_id": 1, "alert_numbers": [2]}]
for version in ("2022-11-28", "2026-03-10"):
    CASES[version].extend([
        ("campaigns/create-campaign",
         {"path": {"org": "example"}, "body": dict(campaign, code_scanning_alerts=alerts)},
         {"path": {"org": "example"}, "body": dict(campaign, secret_scanning_alerts=alerts)}),
        ("repos/update-information-about-pages-site",
         {"path": {"owner": "example", "repo": "site"}, "body": {"public": True}},
         {"path": {"owner": "example", "repo": "site"}, "body": {}}),
    ])

for operation, pair in constraint_cases.CASES.items():
    service = "vercel" if operation in {
        "createRecord", "updateAccessGroupProject", "createAiGatewayByokCredential",
        "createSharedEnvVariable", "deleteSharedEnvVariable",
    } else "cloudflare"
    CASES[service].append((operation, *pair))
CASES["cloudflare"].extend((k, *v) for k, v in recursive_cases.CASES.items())


def exercise(path):
    spec = openapi.load(path)
    results = openapi.audit(spec, examples=True)
    if results["unsupported"]:
        raise AssertionError(f"{path.name}: incomplete coverage: {list(results['unsupported'])}")
    for operation, accepted, rejected in CASES[path.stem]:
        tool = next(iter(openapi.compile_tools(spec, [operation]).values()))
        contracts.validate(tool["parameters"], accepted)
        try:
            contracts.validate(tool["parameters"], rejected)
        except contracts._Mismatch:
            continue
        raise AssertionError(f"{operation}: invalid input accepted")
    # Check every supported operation through all output encoders and a JSON round trip.
    tools = openapi.compile_tools(spec, list(results["supported"]))
    for target in ("chat", "responses", "anthropic", "mcp"):
        definitions = openapi.definitions(tools, target)
        decoded = json.loads(json.dumps(definitions, allow_nan=False))
        if len(definitions) != len(tools) or decoded != definitions:
            raise AssertionError(f"{path.name}: failed {target} serialization")
        # Re-import every schema, then run both sides of each contract test.
        registry = Toolset(decoded)
        for operation, valid, invalid in CASES[path.stem]:
            name = results["supported"][operation]
            registry.validate(name, valid)
            try:
                registry.validate(name, invalid)
            except contracts._Mismatch:
                continue
            raise AssertionError(f"{operation}: invalid input accepted after {target} round trip")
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
              f"{len(report['warnings'])} operations with warnings   "
              f"{report['input_pairs']} input pair(s) passed   {report['sha256']}")
