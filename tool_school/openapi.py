"""Compile selected OpenAPI operations into closed, provider-neutral tool inputs."""
import re
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import unquote

from . import contracts, data, evaluation

METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass
class Spec:
    document: dict
    operations: dict
    digest: str


def load(path):
    raw = path.read_bytes()
    doc = evaluation.parse(raw.decode("utf8"))
    data._check_json(doc)
    require(re.fullmatch(r"3\.[01]\.\d+", str(doc.get("openapi"))), "expected OpenAPI 3.0 or 3.1 JSON")
    paths = doc.get("paths")
    require(isinstance(paths, dict), "missing paths object")
    ops = {}
    for path, item in paths.items():
        if path.startswith("x-"):
            continue
        require(path.startswith("/") and isinstance(item, dict), "invalid path item")
        require("$ref" not in item, "path item references unsupported")
        for method in METHODS:
            if method not in item:
                continue
            op = item[method]
            require(isinstance(op, dict), "invalid operation")
            key = op.get("operationId", f"{method.upper()} {path}")
            require(isinstance(key, str) and key.strip() and key.isprintable(), "invalid operationId")
            require(key not in ops, f"duplicate operationId {key!r}")
            ops[key] = method.upper(), path, item, op
    require(ops, "no operations found")
    return Spec(doc, ops, sha256(raw).hexdigest())


def _resolve(doc, node, budget, chain=()):
    """Expand input schemas only. Never fetch URLs, read files or follow cycles."""
    budget[0] -= 1
    require(budget[0] >= 0 and len(chain) <= 48, "input reference expansion limit")
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            ref = node["$ref"]
            require(len(node) == 1, "reference siblings unsupported")
            require(ref.startswith("#/") and ref not in chain, "external or recursive reference")
            target = doc
            for token in unquote(ref[2:], errors="strict").split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                require(isinstance(target, dict) and token in target, "unresolved local reference")
                target = target[token]
            return _resolve(doc, target, budget, chain + (ref,))
        return {k: _resolve(doc, v, budget, chain) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(doc, v, budget, chain) for v in node]
    return node


def _closed():
    return {"type": "object", "properties": {}, "additionalProperties": False, "required": []}


def _add(schema, name, field, required):
    require(isinstance(required, bool), "required must be boolean")
    schema["properties"][name] = field
    if required:
        schema["required"].append(name)


def _inputs(doc, item, op, path):
    budget = [50000]
    parameters = {}
    for scope in (item, op):
        seen = set()
        params = scope.get("parameters", [])
        require(isinstance(params, list), "expected parameters array")
        for param in params:
            p = _resolve(doc, param, budget)
            require(isinstance(p, dict), "invalid parameter")
            location, name = p.get("in"), p.get("name")
            require(location in ("path", "query"), "only path and query parameters supported")
            require(isinstance(name, str) and name.strip(), "missing parameter name")
            key = (location, name)
            require(key not in seen, "duplicate parameter")
            seen.add(key)
            parameters[key] = p
    result = _closed()
    groups = {"path": _closed(), "query": _closed()}
    for (loc, name), param in parameters.items():
        required = param.get("required", False)
        require(loc != "path" or required, "path parameters must be required")
        require("schema" in param and "content" not in param, "expected parameter schema")
        field = contracts.normalize(param["schema"])
        if isinstance(param.get("description"), str):
            field["description"] = param["description"]
        _add(groups[loc], name, field, required)
    require(set(re.findall(r"{([^{}]+)}", path)) == set(groups["path"]["properties"]),
            "path template and parameters disagree")
    for loc, schema in groups.items():
        if schema["properties"]:
            _add(result, loc, schema, bool(schema["required"]))
    if "requestBody" in op:
        body = _resolve(doc, op["requestBody"], budget)
        require(isinstance(body, dict) and isinstance(body.get("content"), dict), "invalid request body")
        media = body["content"].get("application/json")
        require(isinstance(media, dict) and "schema" in media, "expected application/json schema")
        schema = media["schema"]
        if isinstance(schema, dict) and schema.get("type") == "object":
            # Model-facing bodies accept documented fields unless explicitly open.
            schema = {"additionalProperties": False, **schema}
        _add(result, "body", contracts.normalize(schema), body.get("required", False))
    return result


def compile_tools(spec, selected):
    """Return a name-indexed contract. Never skip unrepresentable selections."""
    require(selected and len(selected) == len(set(selected)), "select distinct operations")
    tools = {}
    for key in sorted(selected):
        require(key in spec.operations, f"unknown operation {key!r}")
        method, path, item, op = spec.operations[key]
        name = re.sub("[^a-zA-Z0-9_-]+", "_", key)
        if len(name) > 64:
            name = name[:51] + "_" + sha256(key.encode()).hexdigest()[:12]
        require(name not in tools, f"tool name collision for {name!r}")
        try:
            parameters = _inputs(spec.document, item, op, path)
        except ValueError as exc:
            raise ValueError(f"{key!r}: {exc}") from None
        summary = op.get("summary") or op.get("description") or f"{method} {path}"
        require(isinstance(summary, str), "invalid operation description")
        tools[name] = dict(method=method, path=path, operationId=key,
                           description=summary, parameters=parameters)
    return tools


def definitions(tools, target):
    result = []
    for name, tool in tools.items():
        fn = dict(name=name, description=tool["description"])
        if target in ("anthropic", "mcp"):
            fn["input_schema" if target == "anthropic" else "inputSchema"] = tool["parameters"]
            result.append(fn)
        elif target in ("chat", "responses"):
            fn.update(parameters=tool["parameters"], strict=False)
            result.append(dict(type="function", function=fn) if target == "chat" else dict(type="function", **fn))
        else:
            raise ValueError("unknown provider format")
    return result
