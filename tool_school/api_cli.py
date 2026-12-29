"""Offline API contract commands. Exit 1 for failed gates, 2 for invalid usage."""
import json
import sys
from hashlib import sha256
from pathlib import Path

from . import Toolset, compat, contracts, evaluation, openapi, traces


def add_parsers(subs):
    for name, help_text in (
        ("catalog", "list operation IDs and routes in an OpenAPI JSON document"),
        ("build", "generate tool definitions from selected OpenAPI operations"),
        ("diff", "check for breaking changes to selected tools between API versions"),
        ("validate", "validate recorded calls against OpenAPI operations or a native tool array"),
    ):
        parser = subs.add_parser(name, help=help_text, description=help_text)
        parser.add_argument("spec", type=Path)
        parser.add_argument("--fail-on-warning", action="store_true",
                            help="exit 1 on schema diagnostics, suppress build output")
        if name == "catalog":
            parser.add_argument("--examples", action="store_true",
                                help="also validate inline request body examples (requires --check)")
            parser.add_argument("--check", action="store_true",
                                help="compile every operation and report coverage without writing tools")
        if name == "diff":
            parser.add_argument("proposed", type=Path)
            parser.add_argument("--calls", type=Path, help="check recorded calls against both versions")
        if name == "validate":
            parser.add_argument("recordings", type=Path)
        if name != "catalog":
            options = parser.add_mutually_exclusive_group(required=True)
            if name == "validate":
                options.add_argument("--definitions", action="store_true",
                                     help="read a JSON array of native tool definitions instead of OpenAPI")
            if name == "diff":
                options.add_argument("--all", action="store_true", help="audit all operations, report unsupported inputs")
            options.add_argument("-o", "--operation", action="append",
                                help="operationId from catalog (repeatable)")
        if name == "build":
            parser.add_argument("--format", choices=["chat", "responses", "anthropic", "mcp", "contract"],
                                default="responses")
        else:
            parser.add_argument("--json", action="store_true", help="emit machine-readable output")


def _print(value):
    print(json.dumps(value, indent=2, sort_keys=True, allow_nan=False))


def _warnings(tools):
    return {name: tool["warnings"] for name, tool in tools.items() if tool.get("warnings")}


def _show(warnings):
    for key, entries in warnings.items():
        for entry in entries:
            context = {k: v for k, v in entry.items() if k not in ("path", "reason")}
            print("WARN", json.dumps(key), json.dumps(entry["path"]), entry["reason"],
                  json.dumps(context) if context else "", file=sys.stderr)


def _diff(args, spec):
    proposed = openapi.load(args.proposed)
    selected = args.operation or sorted(spec.operations.keys() | proposed.operations.keys())
    if len(set(selected)) != len(selected):
        raise ValueError("select distinct operations")
    old, new, skipped = {}, {}, {}
    for key in sorted(selected):
        if key not in spec.operations and key not in proposed.operations:
            raise ValueError(f"unknown operation {key!r}")
        try:
            left = openapi.compile_tools(spec, [key]) if key in spec.operations else {}
            right = openapi.compile_tools(proposed, [key]) if key in proposed.operations else {}
        except ValueError as exc:
            if not args.all:
                raise
            skipped[key] = str(exc)
            continue
        if old.keys() & left.keys() or new.keys() & right.keys():
            raise ValueError(f"tool name collision for {key!r}")
        old.update(left)
        new.update(right)
    checked = len(selected) - len(skipped)
    changes = compat.compare(old, new)
    for name in sorted(old.keys() & new.keys()):
        if old[name]["operationId"] != new[name]["operationId"]:
            changes.append(dict(tool=name, reason="operation_replaced", path="", breaking=True))
    warnings = {"current": _warnings(old), "proposed": _warnings(new)}
    blocked = args.fail_on_warning and any(warnings.values())
    count = sum(c["breaking"] for c in changes)
    impact = _assess(traces.load(args.calls), new, old) if args.calls else None
    if args.json:
        _print(dict(version=1, warnings=warnings, impact=impact, current=spec.digest, proposed=proposed.digest, changes=changes,
                    operations=sorted(selected), checked=checked, unsupported=skipped, breaking=count))
    else:
        for side, issues in warnings.items():
            _show({side + "/" + name: value for name, value in issues.items()})
        for change in changes:
            label = "BREAK" if change["breaking"] else "INFO"
            print(label, change["tool"], json.dumps(change["path"]), change["reason"])
        suffix = "" if count == 1 else "s"
        print(f"{checked}/{len(selected)} operations checked, {count} breaking change{suffix}")
        if skipped:
            print(f"{len(skipped)} unsupported operations (use --json for details)")
        if impact:
            _render_calls(impact)
    return 2 if skipped else int(blocked or count > 0 or bool(impact and not impact["passed"]))


def _error(tools, call):
    try:
        if isinstance(tools, Toolset):
            tools.validate(call["name"], call["arguments"])
        elif call["name"] not in tools:
            return "unknown tool"
        else:
            contracts.validate(tools[call["name"]]["parameters"], call["arguments"])
    except ValueError as exc:
        return str(exc)
    return None


def _assess(run, tools, old=None):
    failures = []
    total = valid = eligible = broken = 0
    for key, record in sorted(run.records.items()):
        if record.error:
            failures.append(dict(id=key, error=record.error))
            continue
        for index, call in enumerate(record.calls):
            total += 1
            error = _error(tools, call)
            valid += error is None
            before = _error(old, call) if old is not None else None
            if old is not None and before is None:
                eligible += 1
                broken += error is not None
            if error or before:
                item = dict(id=key, index=index, error=error)
                if old is not None:
                    item.update(previous_error=before, newly_invalid=before is None)
                failures.append(item)
    result = dict(recordings=run.sha256, records=len(run.records), calls=total,
                  valid_calls=valid, failures=failures, passed=total > 0 and not failures)
    if old is not None:
        result.update(previously_valid=eligible, newly_invalid=broken)
    return result


def _render_calls(result):
    for error in result["failures"][:20]:
        print(json.dumps(error, sort_keys=True))
    print(f"{result['valid_calls']}/{result['calls']} calls valid across {result['records']} records, "
          f"{len(result['failures'])} findings")
    if "newly_invalid" in result:
        print(f"{result['newly_invalid']}/{result['previously_valid']} previously valid calls would fail")
    if not result["calls"]:
        print("no calls to validate")


def _validate(args, digest, tools):
    result = _assess(traces.load(args.recordings), tools)
    result["warnings"] = tools.warnings if isinstance(tools, Toolset) else _warnings(tools)
    if args.fail_on_warning and result["warnings"]:
        result["passed"] = False
    result.update(version=1, operations=sorted(args.operation or tools.names), spec=digest)
    if args.json:
        _print(result)
    else:
        _show(result["warnings"])
        _render_calls(result)
    return int(not result["passed"])


def run(args):
    if args.command == "validate" and args.definitions:
        raw = args.spec.read_bytes()
        entries = json.loads(raw.decode("utf8"), object_pairs_hook=evaluation._unique,
                             parse_float=evaluation._finite, parse_constant=evaluation._finite)
        return _validate(args, sha256(raw).hexdigest(), Toolset(entries))
    spec = openapi.load(args.spec)
    if args.command == "catalog":
        if args.fail_on_warning and not args.check:
            raise ValueError("--fail-on-warning requires --check")
        if args.examples and not args.check:
            raise ValueError("--examples requires --check")
        if args.check:
            report = openapi.audit(spec, examples=args.examples)
            examples = report.get("examples")
            if args.json:
                _print(report)
            else:
                print(f"{report['compiled']}/{report['total']} operations compiled")
                _show(report["warnings"])
                for key, problem in report["unsupported"].items():
                    print(json.dumps(key), json.dumps(problem))
                if examples:
                    print(f"{examples['passed']}/{examples['checked']} inline body examples passed")
                    for failure in examples["failures"]:
                        print(json.dumps(failure))
            if report["unsupported"]:
                return 2
            if args.fail_on_warning and report["warnings"]:
                return 1
            return int(bool(examples and (examples["failures"] or not examples["checked"])))
        rows = [dict(operationId=k, method=m, path=p) for k, (m, p, _, _) in sorted(spec.operations.items())]
        if args.json:
            _print(rows)
        else:
            for row in rows:
                print(row["operationId"], row["method"], row["path"], sep="\t")
        return 0
    if args.command == "diff":
        return _diff(args, spec)
    tools = openapi.compile_tools(spec, args.operation)
    if args.command == "build":
        warnings = _warnings(tools)
        _show(warnings)
        if warnings and args.fail_on_warning:
            return 1
        _print(tools if args.format == "contract" else openapi.definitions(tools, args.format))
        return 0
    return _validate(args, spec.digest, tools)
