"""Opt-in public GET checks. No model, configurable destinations or API writes."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from getpass import getpass
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_network
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlencode

from tool_school import Toolset, __version__, contracts, evaluation, openapi


@dataclass(frozen=True)
class Probe:
    spec: str
    operation: str
    host: str
    target: str
    arguments: dict
    rejected: dict
    prefix: str = ""


# Only these five literal HTTPS targets are reachable. Specs cannot supply URLs.
PROBES = {
    "github": Probe("2026-03-10", "repos/get", "api.github.com", "/repos/RC-6989/tool-school",
                    {"path": {"owner": "RC-6989", "repo": "tool-school"}}, {"path": {"owner": "RC-6989"}}),
    "weather": Probe("weather", "point", "api.weather.gov", "/points/38.8951,-77.0364",
                     {"path": {"latitude": 38.8951, "longitude": -77.0364}},
                     {"path": {"latitude": 91, "longitude": -77.0364}}),
    "cloudflare": Probe("cloudflare", "cloudflare-ips-cloudflare-ip-details", "api.cloudflare.com",
                        "/client/v4/ips?networks=jdcloud", {"query": {"networks": "jdcloud"}},
                        {"query": {"networks": True}}, "/client/v4"),
    "vercel": Probe("vercel", "getTld", "api.vercel.com", "/v1/registrar/tlds/com",
                    {"path": {"tld": "com"}}, {"path": {"tld": 42}}),
    "stripe": Probe("stripe", "GetCountrySpecsCountry", "api.stripe.com", "/v1/country_specs/US",
                    {"path": {"country": "US"}}, {"path": {"country": False}}),
}


def request_target(probe, tool):
    if tool["method"] != "GET" or tool["operationId"] != probe.operation:
        raise ValueError("operation changed")
    path = tool["path"]
    for key, value in probe.arguments.get("path", {}).items():
        path = path.replace("{" + key + "}", quote(str(value), safe=""))
    query = urlencode(probe.arguments.get("query", {}))
    target = probe.prefix + path + ("?" + query if query else "")
    if target != probe.target:
        raise ValueError("route differs from reviewed GET")
    return target


def fetch(service, target, test_key):
    # Use http.client directly. No redirects, cookie jar, proxy, netrc or ambient keys.
    probe = PROBES[service]
    if target != probe.target:
        raise ValueError("unapproved target")
    headers = {"User-Agent": "Tool-School (+https://github.com/RC-6989/tool-school)",
               "Accept": "application/geo+json" if service == "weather" else "application/json",
               "Cache-Control": "no-cache"}
    if service == "stripe" and test_key:
        if not re.fullmatch(r"(?:sk|rk)_test_[a-zA-Z0-9]+", test_key):
            raise ValueError("only Stripe test keys accepted")
        headers["Authorization"] = "Bearer " + test_key
    conn = HTTPSConnection(probe.host, timeout=15)
    try:
        conn.request("GET", target, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            return response.status, None
        if response.headers.get_content_type() not in ("application/json", "application/geo+json"):
            raise ValueError("unexpected content type")
        raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("response too large")
        return response.status, evaluation.parse(raw.decode("utf8"))
    finally:
        conn.close()


def verify(service, payload):
    """Check endpoint-specific facts, not just a successful HTTP status."""
    if service == "github":
        return payload["full_name"] == "RC-6989/tool-school" and payload["private"] is False
    if service == "weather":
        return (payload["geometry"]["type"] == "Point"
                and payload["geometry"]["coordinates"][:2] == [-77.0364, 38.8951]
                and payload["properties"]["gridId"] == "LWX")
    if service == "cloudflare":
        cidrs = payload["result"]["jdcloud_cidrs"]
        return (payload["success"] is True and isinstance(cidrs, list) and bool(cidrs)
                and all(isinstance(c, str) and ip_network(c) for c in cidrs))
    if service == "vercel":
        return payload["supportedLanguageCodes"]["ENG"] == "English"
    if service == "stripe":
        return payload["object"] == "country_spec" and payload["id"] == "US" and payload["default_currency"] == "usd"
    return False


def run_one(directory, service, test_key=None):
    probe = PROBES[service]
    result = dict(service=service, operation=probe.operation, url="https://" + probe.host + probe.target,
                  outcome="failed", status=None, stage="compile")
    try:
        spec = openapi.load(directory / (probe.spec + ".json"))
        result["spec_sha256"] = spec.digest
        tools = openapi.compile_tools(spec, [probe.operation])
        name, tool = next(iter(tools.items()))
        if tool.get("warnings"):
            return result
        result["stage"] = "validate"
        # Exercise exactly the JSON an application would give a function-calling client.
        registry = Toolset(json.loads(json.dumps(openapi.definitions(tools, "responses"))))
        registry.validate(name, probe.arguments)
        try:
            registry.validate(name, probe.rejected)
        except contracts._Mismatch:
            result["negative_control_rejected"] = True
        else:
            return result
        result["stage"] = "route"
        target = request_target(probe, tool)
        result["stage"] = "http"
        status, body = fetch(service, target, test_key if service == "stripe" else None)
        result["status"] = status
        if status in (401, 403):
            result["outcome"] = "access_blocked"
        if status != 200:
            return result
        result["stage"] = "response"
        if verify(service, body):
            result["outcome"] = "passed"
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, HTTPException, RecursionError) as exc:
        result["error"] = type(exc).__name__  # Do not print remote responses or credentials.
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="local spec directory described in docs/coverage.md")
    parser.add_argument("--service", choices=PROBES, action="append", help="repeat to select services (default all)")
    parser.add_argument("--stripe-test", action="store_true", help="prompt for a Stripe sandbox key on a terminal")
    args = parser.parse_args()
    services = list(dict.fromkeys(args.service or PROBES))
    key = None
    if args.stripe_test:
        if "stripe" not in services or not sys.stdin.isatty():
            parser.error("--stripe-test requires the Stripe probe and an interactive terminal")
        key = getpass("Stripe sandbox key (hidden): ")
        if not re.fullmatch(r"(?:sk|rk)_test_[a-zA-Z0-9]+", key):
            parser.error("expected a Stripe test key")
    start = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [run_one(args.directory, service, key) for service in services]
    passed = sum(row["outcome"] == "passed" for row in rows)
    print(json.dumps(dict(version=__version__, started=start, passed=passed, total=len(rows), results=rows), indent=2))
    return int(passed != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
