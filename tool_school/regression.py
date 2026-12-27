"""Paired regression checks on recorded tool calls, without inference or execution."""
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

from . import matching, traces


def _difference(reference, record, unordered, show_values):
    if record is None:
        return {"reason": "missing_record", "path": ""}
    if record.error:
        return {"reason": record.error, "path": ""}
    diff = matching.compare(reference.calls, record.calls, unordered)
    if diff and not show_values:
        return {"reason": diff["reason"], "path": diff["path"]}
    return diff


def _counts(rows):
    counts = Counter(row["status"] for row in rows)
    return dict(total=len(rows), passed=sum(row["difference"] is None for row in rows),
                failed=sum(row["difference"] is not None for row in rows),
                regressions=counts["regression"], fixes=counts["fixed"],
                missing=counts["missing"], invalid=counts["invalid"])


def compare_runs(reference, candidate, baseline=None, *, unordered=False,
                 show_values=False, max_failures=None, max_regressions=0):
    """A passing baseline case must keep passing, regardless of net pass rate."""
    ids = reference.records.keys()
    for role, run in (("candidate", candidate), ("baseline", baseline)):
        if run is None:
            continue
        extras = run.records.keys() - ids
        if extras:
            raise ValueError(f"{role} contains {len(extras)} unknown case ID(s)")
    if baseline is not None and ids != baseline.records.keys():
        raise ValueError("baseline must cover every reference ID")
    if baseline is None and max_failures is None:
        max_failures = 0
    rows = []
    groups = {}
    for key in sorted(ids):
        expected = reference.records[key]
        observed = candidate.records.get(key)
        diff = _difference(expected, observed, unordered, show_values)
        before = None
        if baseline is not None:
            before = _difference(expected, baseline.records[key], unordered, show_values)
        if observed is None:
            status = "missing"
        elif observed.error:
            status = "invalid"
        elif baseline is None:
            status = "failed" if diff else "passed"
        elif diff:
            status = "still_failing" if before else "regression"
        else:
            status = "fixed" if before else "passed"
        row = dict(id=key, group=expected.group, status=status, difference=diff)
        if baseline is not None:
            row["baseline_difference"] = before
        rows.append(row)
        groups.setdefault(expected.group, []).append(row)
    summary = _counts(rows)
    violations = []
    if summary["missing"] or summary["invalid"]:
        violations.append("incomplete or invalid candidate")
    if summary["regressions"] > max_regressions:
        violations.append("new regressions exceed limit")
    if max_failures is not None and summary["failed"] > max_failures:
        violations.append("total failures exceed limit")
    return dict(version=1, passed=not violations, violations=violations,
                settings=dict(unordered=unordered, show_values=show_values,
                              max_failures=max_failures, max_regressions=max_regressions),
                inputs=dict(reference=reference.sha256, candidate=candidate.sha256,
                            baseline=baseline.sha256 if baseline else None),
                summary=summary, groups={k: _counts(v) for k, v in sorted(groups.items())},
                cases=rows)


def _safe(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, allow_nan=False)


def _detail(row):
    diff = row["difference"]
    if not diff:
        return row["status"]
    parts = [row["status"], diff["reason"], _safe(diff["path"])]
    if "expected" in diff:
        parts.extend(["expected", _safe(diff["expected"]), "received", _safe(diff["actual"])])
    return " ".join(parts)


def render(result, limit):
    """Bound console output independently of the full machine-readable reports."""
    summary = result["summary"]
    label = "PASS" if result["passed"] else "FAIL"
    lines = [f"{label}  {summary['passed']}/{summary['total']} matched"]
    if result["inputs"]["baseline"]:
        lines.append(f"{summary['regressions']} regressions, {summary['fixes']} fixes")
    if len(result["groups"]) > 1:
        for group, counts in list(result["groups"].items())[:limit]:
            lines.append(f"  {_safe(group)}  {counts['passed']}/{counts['total']} matched")
    failures = sorted((r for r in result["cases"] if r["difference"]),
                      key=lambda r: r["status"] == "still_failing")
    for row in failures[:limit]:
        lines.append(f"  {_safe(row['id'])}  {_detail(row)}")
    if len(failures) > limit:
        lines.append(f"  ... {len(failures) - limit} more failures")
    lines.extend(result["violations"])
    return "\n".join(lines)


def junit(result):
    # Every mismatch remains visible in JUnit, even when a policy tolerates it.
    suite = ET.Element("testsuite", name="tool-school", tests=str(result["summary"]["total"]),
                       failures=str(result["summary"]["failed"]), errors="0")
    for row in result["cases"]:
        case = ET.SubElement(suite, "testcase", classname=row["group"], name=row["id"])
        if row["difference"]:
            ET.SubElement(case, "failure", type=row["difference"]["reason"],
                          message=_detail(row)).text = _detail(row)
    return ET.tostring(suite, encoding="unicode", xml_declaration=True) + "\n"


def _nonnegative(text):
    value = int(text)
    if value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def add_parser(subs):
    parser = subs.add_parser("compare", help="check recorded JSONL tool calls in CI",
                             description="Compare recorded calls by case ID. No model or workspace needed.")
    parser.add_argument("reference", type=Path, help="reviewed JSONL calls or a known-good export")
    parser.add_argument("candidate", type=Path, help="new JSONL run")
    parser.add_argument("--baseline", type=Path, help="previous run scored against the same reference")
    parser.add_argument("--unordered", action="store_true", help="ignore top-level call order only")
    parser.add_argument("--max-failures", type=_nonnegative, help="cap total mismatches")
    parser.add_argument("--max-regressions", type=_nonnegative,
                        help="allow N new mismatches with --baseline (default 0)")
    parser.add_argument("--limit", type=_nonnegative, default=20, help="max console failures (default 20)")
    parser.add_argument("--json", type=Path, metavar="FILE", help="write detailed JSON report")
    parser.add_argument("--junit", type=Path, metavar="FILE", help="write JUnit XML report")
    parser.add_argument("--show-values", action="store_true", help="include differing values (sensitive)")


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as tmp:
            name = Path(tmp.name)
            tmp.write(content)
        os.replace(name, path)
    finally:
        if name:
            name.unlink(missing_ok=True)


def run(args):
    if args.max_regressions is not None and not args.baseline:
        raise ValueError("--max-regressions requires --baseline")
    reserved = [p for p in (args.reference, args.candidate, args.baseline) if p]
    for output in (args.json, args.junit):
        if not output:
            continue
        alias = any(output.resolve() == p.resolve() or
                    (output.exists() and p.exists() and output.samefile(p)) for p in reserved)
        if output.is_symlink() or alias or (output.exists() and not output.is_file()):
            raise ValueError("report paths must be distinct regular files, separate from inputs")
        reserved.append(output)
    result = compare_runs(traces.load(args.reference, strict=True), traces.load(args.candidate),
                          traces.load(args.baseline, strict=True) if args.baseline else None,
                          unordered=args.unordered, show_values=args.show_values,
                          max_failures=args.max_failures, max_regressions=args.max_regressions or 0)
    if args.json:
        _write(args.json, json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")
    if args.junit:
        _write(args.junit, junit(result))
    print(render(result, args.limit))
    return 0 if result["passed"] else 1
