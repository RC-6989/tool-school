"""Rebuild the small input-only OpenAPI documents from pinned local GitHub data."""
import hashlib
import json
from pathlib import Path
import sys

DIGESTS = {
    "2022-11-28": "cd5e8999815ddd9e98e711615dce3003cf3a2bf1fda851f11e607829c42fe809",
    "2026-03-10": "8a634bfb82cca96f3daf1bd69f1af36d3970b68568c035f8d4b5c8111e945e54",
}
ROUTES = {"/orgs/{org}/teams": "post", "/repos/{owner}/{repo}": "get",
          "/orgs/{org}/dependabot/secrets/{secret_name}": "put"}


def extract(source, version):
    params = {}
    result = {
        "openapi": source["openapi"],
        "info": {"title": "GitHub REST API input excerpt", "version": version,
                 "license": source["info"]["license"]},
        "paths": {},
        "components": {"parameters": params},
    }
    for path, method in ROUTES.items():
        op = source["paths"][path][method]
        fields = {k: op[k] for k in ["operationId", "summary", "parameters"]}
        for parameter in fields["parameters"]:
            name = parameter["$ref"].split("/")[-1]
            params[name] = source["components"]["parameters"][name]
        if "requestBody" in op:
            body = op["requestBody"]
            schema = body["content"]["application/json"]["schema"]
            fields["requestBody"] = {"required": body.get("required", False),
                                     "content": {"application/json": {"schema": schema}}}
        fields["responses"] = {code: {"description": response["description"]}
                               for code, response in op["responses"].items() if code.startswith("2")}
        result["paths"][path] = {method: fields}
    return result


if __name__ == "__main__":
    for version, digest in DIGESTS.items():
        raw = (Path(sys.argv[1]) / (version + ".json")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            sys.exit(f"Unexpected source hash for {version}")
        snippet = extract(json.loads(raw), version)
        (Path("examples/github") / (version + ".json")).write_text(
            json.dumps(snippet, indent=2, sort_keys=True) + "\n", encoding="utf8")
