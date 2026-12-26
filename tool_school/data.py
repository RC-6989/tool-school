"""Version 1 service contracts, synthetic examples and family holdouts."""
import hashlib
import json
import random
import re
from copy import deepcopy
from pathlib import Path


def _check_json(value, depth=0):
    """Keep JSON safe to encode, copy and render in downstream artifacts."""
    if depth > 64:
        raise ValueError("JSON nesting exceeds 64 levels")
    if isinstance(value, str):
        if re.search(r"[\ud800-\udfff]", value):
            raise ValueError("unpaired Unicode surrogate")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_json(key, depth + 1)
            _check_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_json(item, depth + 1)


def _digest(value):
    _check_json(value)
    encoded = json.dumps(value, sort_keys=True, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _keys(value, names):
    return isinstance(value, dict) and set(value) == set(names.split())


def _name(value):
    return isinstance(value, str) and re.fullmatch("[a-z][a-z0-9_]*", value)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _schema(schema):
    """Fail closed on JSON Schema keywords outside the v1 profile."""
    _require(_keys(schema, "type properties required additionalProperties")
             and schema["type"] == "object" and schema["additionalProperties"] is False,
             "expected a closed object schema")
    props = schema["properties"]
    required = schema["required"]
    _require(isinstance(props, dict) and props and all(map(_name, props))
             and isinstance(required, list) and all(map(_name, required))
             and len(required) == len(props) and set(required) == set(props),
             "all parameters must be required exactly once")
    for key, spec in props.items():
        _require(_keys(spec, "type enum") and spec["type"] in ("integer", "string"),
                 f"expected integer or string enum for {key}")
        options = spec["enum"]
        _require(isinstance(options, list) and options
                 and all((_text(x) if spec["type"] == "string" else type(x) is int)
                         for x in options) and len(set(options)) == len(options),
                 f"invalid enum for {key}")


def validate(service, call):
    """Validate one predicted action against an imported service."""
    if _keys(call, "abstain") and call["abstain"] in ("clarify", "no_tool"):
        return
    _require(_keys(call, "tool arguments"), "expected tool and arguments or abstain")
    tool = next((t for t in service["tools"] if t["name"] == call["tool"]), None)
    _require(tool, "unknown tool")
    _schema(tool["parameters"])
    props = tool["parameters"]["properties"]
    args = call["arguments"]
    _require(isinstance(args, dict) and args.keys() == props.keys(),
             "missing or extra arguments")
    for key, value in args.items():
        options = props[key]["enum"]
        _require(type(value) is type(options[0]) and value in options,
                 f"invalid type or value for {key}")


def execute(service, call):
    """Resolve an exact fixture only. Never dispatch the supplied name."""
    validate(service, call)
    _require("tool" in call, "cannot execute abstention")
    for fixture in service["fixtures"]:
        if fixture["call"] == call:
            return deepcopy(fixture["result"])
    raise ValueError("no fixture for arguments")


def _render(fixture):
    question = fixture["template"]
    _require(_text(question), "empty template")
    args = fixture["call"]["arguments"]
    token = re.compile(r"{([a-z][a-z0-9_]*)}")
    _require(set(token.findall(question)) == args.keys(),
             "template placeholders must match arguments")
    literal = token.sub("", question)
    _require("{" not in literal and "}" not in literal, "invalid template")
    # Single pass so a value containing braces cannot introduce new slots.
    return token.sub(lambda match: str(args[match[1]]), question)


def _services(services):
    _require(isinstance(services, dict) and services, "no services")
    names = set()
    questions = set()
    for family, service in services.items():
        _require(_keys(service, "version family tools fixtures ambiguous no_tool")
                 and type(service["version"]) is int and service["version"] == 1
                 and _name(family) and family == service["family"],
                 f"invalid service or version: {family}")
        tools, fixtures = service["tools"], service["fixtures"]
        _require(isinstance(tools, list) and tools and isinstance(fixtures, list),
                 "expected tools and fixtures lists")
        for tool in tools:
            _require(_keys(tool, "name description parameters") and _name(tool["name"])
                     and tool["name"] not in names and _text(tool["description"]),
                     "invalid tool or duplicate tool name across services")
            names.add(tool["name"])
            _schema(tool["parameters"])
        seen = set()
        covered = set()
        prompts = [service["ambiguous"], service["no_tool"]]
        for fixture in fixtures:
            _require(_keys(fixture, "template call result"), "invalid fixture")
            call = fixture["call"]
            validate(service, call)
            _require("tool" in call and _digest(call) not in seen, "invalid or duplicate fixture call")
            seen.add(_digest(call))
            covered.add(call["tool"])
            prompts.append(_render(fixture))
        _require(covered == {t["name"] for t in tools}, "missing tool fixtures")
        for question in prompts:
            _require(_text(question), "empty question")
            normalized = " ".join(question.casefold().split())
            _require(normalized not in questions, "duplicate question across examples")
            questions.add(normalized)
    _digest(services)


def _unique(pairs):
    _require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def read_services(directory):
    """Load one family per JSON file. Filenames must match family names."""
    directory = Path(directory)
    _require(directory.is_dir(), f"expected a service directory: {directory}")
    services = {}
    for path in sorted(directory.glob("*.json")):
        try:
            service = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
            _services({path.stem: service})
        except RecursionError as exc:
            raise ValueError(f"{path}: JSON nesting too deep") from exc
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        services[path.stem] = service
    _services(services)
    return services


def generate(services, seed):
    """Render all fixtures and abstentions, then seed the row order."""
    _services(services)
    _require(type(seed) is int, "seed must be an integer")
    rows = []
    for family, service in sorted(services.items()):
        examples = [("call", _render(f), f["call"]) for f in service["fixtures"]]
        examples.extend([("ambiguous", service["ambiguous"], {"abstain": "clarify"}),
                         ("no_tool", service["no_tool"], {"abstain": "no_tool"})])
        service_hash = _digest(service)
        for index, (kind, question, target) in enumerate(examples):
            source = f"fixtures/{index}" if kind == "call" else kind
            provenance = dict(service_sha256=service_hash, seed=seed,
                              generator="templates-v1", source=source)
            rows.append(dict(id=f"{family}-{index}", family=family, question=question,
                             kind=kind, target=deepcopy(target), provenance=provenance,
                             review={"status": "pending", "reviewer": None}))
    random.Random(seed).shuffle(rows)
    return rows


def validate_rows(services, rows):
    """Rebuild all targets and provenance, permitting only review edits."""
    _require(isinstance(rows, list) and rows, "empty or invalid example set")
    try:
        seed = rows[0]["provenance"]["seed"]
    except (KeyError, TypeError) as exc:
        raise ValueError("missing generation seed") from exc
    expected = generate(services, seed)
    _require(len(rows) == len(expected), "incomplete or duplicated example set")
    for row, draft in zip(rows, expected):
        _require(isinstance(row, dict), "invalid example")
        mark = row.get("review")
        _require(_keys(mark, "status reviewer") and
                 (mark == draft["review"] or
                  (mark["status"] == "approved" and _text(mark["reviewer"]))),
                 f"invalid review for {draft['id']}")
        draft["review"] = mark
        _require(_digest(row) == _digest(draft), f"example mismatch at {draft['id']}")


def review(services, rows, ids, reviewer):
    """Return a reviewed copy after checking the entire draft dataset."""
    validate_rows(services, rows)
    _require(_text(reviewer) and isinstance(ids, list) and ids and all(map(_text, ids)),
             "provide reviewer and nonempty list of ids")
    _check_json(reviewer)
    selected = set(ids)
    _require(len(selected) == len(ids) and selected <= {row["id"] for row in rows},
             "unknown or duplicate review ids")
    approved = deepcopy(rows)
    for row in approved:
        if row["id"] in selected:
            row["review"] = dict(status="approved", reviewer=reviewer)
    return approved


def split(services, rows, seed):
    """Reserve one whole family each for validation and final testing."""
    validate_rows(services, rows)
    _require(all(row["review"]["status"] == "approved" for row in rows),
             "all examples must be approved before splitting")
    _require(type(seed) is int and len(services) >= 3, "need integer seed and at least three families")
    families = sorted(services)
    random.Random(seed).shuffle(families)
    return dict(version=1, seed=seed, train=families[:-2], validation=families[-2:-1],
                heldout=families[-1:], services_sha256=_digest(services),
                rows_sha256=_digest(rows))


def verify(services, rows, manifest):
    """Reconstruct the canonical split to reject leakage or changed inputs."""
    _require(isinstance(manifest, dict), "invalid manifest")
    expected = split(services, rows, manifest.get("seed"))
    _require(_digest(expected) == _digest(manifest),
             "manifest mismatch: possible leakage, changed data or review")
