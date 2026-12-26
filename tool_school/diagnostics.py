"""Replayable scorer diagnostics. No model calls or predictions are needed."""
from collections import Counter

from . import data, evaluation
from .prompts import encode


def outcome(result, target):
    """Classify the first failed stage, then the semantic mismatch."""
    if result["metrics"]["task_success"]:
        return "Pass"
    for stage, name in (("inference", "Inference error"), ("parse", "Invalid JSON"),
                        ("schema", "Invalid schema"), ("execution", "Execution error")):
        if result["error"].startswith(stage + ":"):
            return name
    action = evaluation.parse(result["raw"])
    if "abstain" in target:
        return "Wrong reason" if "abstain" in action else "Unexpected call"
    if "abstain" in action:
        return "Missed call"
    return "Wrong tool" if action["tool"] != target["tool"] else "Wrong arguments"


def breakdown(records):
    return {arm: Counter(outcome(r[arm], r["example"]["target"]) for r in records)
            for arm in evaluation.ARMS}


def alternative(target, service):
    """First documented sibling differing in exactly one argument, if any."""
    for fixture in service["fixtures"]:
        other = fixture["call"]
        if target["tool"] == other["tool"]:
            changed = [k for k, v in target["arguments"].items() if v != other["arguments"][k]]
            if len(changed) == 1:
                return other
    return None


def probe(services, rows, manifest):
    """Measure acceptance by three gates on matched controls and wrong calls."""
    data.verify(services, rows, manifest)
    groups = {}
    cases = []
    for row in sorted(rows, key=lambda r: r["id"]):
        if row["kind"] != "call":
            continue
        family, correct = row["family"], row["target"]
        service = services[family]
        group = groups.setdefault(family, {"eligible": 0, "skipped": 0, "control": Counter(),
                                           "mutation": Counter()})
        wrong = alternative(correct, service)
        if wrong is None:
            group["skipped"] += 1
            continue
        group["eligible"] += 1
        record = {"id": row["id"], "question": row["question"]}
        for name, call in (("control", correct), ("mutation", wrong)):
            result = evaluation.score(service, correct, encode(call))
            checks = dict(schema=result["metrics"]["schema_valid"],
                          executed="result" in result, task=result["metrics"]["task_success"])
            group[name].update(checks)
            record[name] = {"call": call, "checks": checks, "result": result.get("result"),
                            "outcome": outcome(result, correct)}
        cases.append(record)
    return {"protocol": "single-argument-swap-v1", "manifest": manifest,
            "by_family": groups, "cases": cases}
