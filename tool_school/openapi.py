"""Compile selected OpenAPI operations into closed, provider-neutral tool inputs."""
import re
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import unquote

from . import contracts, data, diagnose, evaluation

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


def _resolve(doc, node, budget, chain=(), *, definitions=None, descent=0):
    """Inline acyclic references. Keep guarded back edges as local JSON Schema references."""
    budget[0] -= 1
    require(budget[0] >= 0 and len(chain) <= 48, "input reference expansion limit")
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            ref = node["$ref"]
            require(node.keys() <= {"$ref", "description", "summary"}, "reference siblings unsupported")
            require(ref.startswith("#/"), "external reference")
            # Reference labels depend on the source pointer, never on traversal order.
            label = "schema_" + sha256(ref.encode()).hexdigest()[:20]
            prior = dict(chain).get(ref)
            if prior is not None:
                require(definitions is not None and descent > prior, "non-consuming reference cycle")
                definitions.setdefault(label, None)
                return contracts.LocalRef({"$ref": "#/$defs/" + label})
            target = doc
            for token in unquote(ref[2:], errors="strict").split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                require(isinstance(target, dict) and token in target, "unresolved local reference")
                target = target[token]
            resolved = _resolve(doc, target, budget, chain + ((ref, descent),),
                                definitions=definitions, descent=descent)
            if definitions is not None and label in definitions:
                definitions[label] = resolved
            if "description" in node and isinstance(resolved, dict):
                return dict(resolved, description=node["description"])
            return resolved
        return {k: _resolve(doc, v, budget, chain, definitions=definitions,
                            descent=descent + (k in ("items", "properties", "additionalProperties")))
                for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(doc, v, budget, chain, definitions=definitions, descent=descent) for v in node]
    return node


def _closed():
    return {"type": "object", "properties": {}, "additionalProperties": False, "required": []}


def _add(schema, name, field, required):
    require(isinstance(required, bool), "required must be boolean")
    schema["properties"][name] = field
    if required:
        schema["required"].append(name)


def _body(content, notes):
    # Choose a single deterministic representation for the generated function.
    order = ("application/json", "application/x-www-form-urlencoded", "multipart/form-data",
             "text/plain", "application/octet-stream", "application/x-tar",
             "application/jsonl", "application/x-ndjson")
    choices = [m for m in content if m in order or m.endswith("+json") or m.startswith("text/")]
    require(choices, "unsupported request media type")
    name = min(choices, key=lambda m: (order.index(m) if m in order else len(order), m))
    media = content[name]
    require(isinstance(media, dict), "invalid request media type")
    schema = media.get("schema", {})
    require(isinstance(schema, dict), "invalid request body schema")
    if name.startswith("text/") or name in ("application/octet-stream", "application/x-tar"):
        require(schema.get("type", "string") == "string", "expected string media input")
        schema = dict(schema, type="string")
        if not name.startswith("text/"):
            schema.setdefault("format", "binary")
    # A request listing only object properties implies an object in OpenAPI 3.0.
    if "type" not in schema and "properties" in schema:
        schema = dict(schema, type="object")
    schema = diagnose.prepare(schema, notes, "/body")
    composite = schema.keys() & {"oneOf", "anyOf", "allOf"}
    if schema.get("type") == "object" and not composite:
        schema = {"additionalProperties": False, **schema}
    return name, contracts.normalize(schema)


def _inputs(doc, item, op, path, notes):
    definitions = {}
    budget = [50000]
    parameters = {}
    for scope in (item, op):
        seen = set()
        params = scope.get("parameters", [])
        require(isinstance(params, list), "expected parameters array")
        for param in params:
            p = _resolve(doc, param, budget, definitions=definitions)
            require(isinstance(p, dict), "invalid parameter")
            location, name = p.get("in"), p.get("name")
            require(location in ("path", "query", "header"), "unsupported parameter location")
            require(isinstance(name, str) and name.strip(), "missing parameter name")
            if location == "header":
                require(name.lower() not in {"authorization", "cookie", "proxy-authorization", "x-api-key"},
                        "keep credentials outside tool parameters")
            key = (location, name)
            require(key not in seen, "duplicate parameter")
            seen.add(key)
            parameters[key] = p
    result = _closed()
    groups = {name: _closed() for name in ("path", "query", "header")}
    for (loc, name), param in parameters.items():
        required = param.get("required", False)
        require(loc != "path" or required, "path parameters must be required")
        require("schema" in param and "content" not in param, "expected parameter schema")
        field = contracts.normalize(diagnose.prepare(param["schema"], notes, contracts._child("/" + loc, name)))
        if isinstance(param.get("description"), str):
            field["description"] = param["description"]
        _add(groups[loc], name, field, required)
    require(set(re.findall(r"{([^{}]+)}", path)) == set(groups["path"]["properties"]),
            "path template and parameters disagree")
    for loc, schema in groups.items():
        if schema["properties"]:
            _add(result, loc, schema, bool(schema["required"]))
    media_type = None
    if "requestBody" in op:
        body = _resolve(doc, op["requestBody"], budget, definitions=definitions)
        require(isinstance(body, dict) and isinstance(body.get("content"), dict), "invalid request body")
        media_type, schema = _body(body["content"], notes)
        _add(result, "body", schema, body.get("required", False))
    if definitions:
        result["$defs"] = {label: contracts.normalize(diagnose.prepare(schema, notes, "/$defs/" + label))
                           for label, schema in definitions.items()}
    return result, media_type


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
        notes = []
        try:
            parameters, media_type = _inputs(spec.document, item, op, path, notes)
        except ValueError as exc:
            raise ValueError(f"{key!r}: {exc}") from None
        summary = op.get("summary") or op.get("description") or f"{method} {path}"
        require(isinstance(summary, str), "invalid operation description")
        tools[name] = dict(method=method, path=path, operationId=key,
                           description=summary, parameters=parameters)
        if notes:
            tools[name]["warnings"] = notes
        if media_type:
            tools[name]["mediaType"] = media_type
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


def _body_examples(spec, key, tool):
    """Inspect Media Type Object examples only. Do not follow externalValue."""
    if "mediaType" not in tool:
        return
    operation = spec.operations[key][-1]
    body = _resolve(spec.document, operation["requestBody"], [50000], definitions={})
    media = body["content"][tool["mediaType"]]
    if "example" in media:
        yield "example", media["example"]
    items = media.get("examples", {})
    require(isinstance(items, dict), "invalid examples object")
    for name, item in items.items():
        if isinstance(item, dict) and "value" in item:
            yield name, item["value"]


def audit(spec, *, examples=False):
    """Compile every operation, identifying any collisions across the catalog."""
    supported, unsupported, warnings = {}, {}, {}
    names = {}
    checked = 0
    failures = []
    for key in sorted(spec.operations):
        try:
            tool = compile_tools(spec, [key])
        except ValueError as exc:
            unsupported[key] = str(exc)
            continue
        name = next(iter(tool))
        if tool[name].get("warnings"):
            warnings[key] = tool[name]["warnings"]
        if name in names:
            previous = names[name]
            reason = f"tool name collision for {name!r}"
            unsupported[key] = unsupported[previous] = reason
            supported.pop(previous, None)
        else:
            names[name] = key
            supported[key] = name
    result = dict(version=1, sha256=spec.digest, total=len(spec.operations), compiled=len(supported),
                  supported=supported, unsupported=unsupported, warnings=warnings)
    if examples:
        for key, name in supported.items():
            tool = compile_tools(spec, [key])[name]
            for label, value in _body_examples(spec, key, tool):
                checked += 1
                try:
                    contracts.validate(tool["parameters"]["properties"]["body"], value,
                                       definitions=tool["parameters"].get("$defs"))
                except ValueError as exc:
                    failures.append(dict(operationId=key, example=label, reason=str(exc)))
        result["examples"] = dict(checked=checked, passed=checked - len(failures), failures=failures)
    return result
