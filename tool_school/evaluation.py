"""Paired evaluation with explicit scoring populations and strict JSON."""
import json
import math
import time

from . import data
from .prompts import encode, messages

ARMS = ("base", "adapter")
METRICS = ("tool_choice", "abstention", "schema_valid", "arguments", "task_success")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def parse(raw):
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def score(service, target, raw):
    call = "tool" in target
    metrics = dict(tool_choice=False if call else None, abstention=None if call else False,
                   schema_valid=False, arguments=False if call else None, task_success=False)
    record = dict(raw=raw, metrics=metrics, error=None)
    stage = "parse"
    try:
        action = parse(raw)
        if call:
            metrics["tool_choice"] = action.get("tool") == target["tool"]

        stage = "schema"
        data.validate(service, action)
        metrics["schema_valid"] = True
        if call:
            metrics["arguments"] = action == target
        stage = "execution"
        if "tool" in action:
            record["result"] = data.execute(service, action)
            success = call and action == target and encode(record["result"]) == encode(
                data.execute(service, target))
        else:
            success = action == target
            if not call:
                metrics["abstention"] = success
        metrics["task_success"] = success
        if not success:
            record["error"] = "wrong action or mock outcome"
    except (ValueError, RecursionError) as exc:
        record["error"] = f"{stage}: {exc}"
    return record


def summarize(records):
    summary = {}
    for arm in ARMS:
        results = [r[arm] for r in records]
        totals = {}
        for key in METRICS:
            values = [x["metrics"][key] for x in results if x["metrics"][key] is not None]
            totals[key] = {"correct": sum(values), "total": len(values)}
        totals["mean_ms"] = sum(x["ms"] for x in results) / len(results)
        summary[arm] = totals
    return summary


def evaluate(services, rows, families, predict):
    records = []
    for row in rows:
        if row["family"] not in families:
            continue
        service = services[row["family"]]
        record = {"example": row}
        for arm in (ARMS if len(records) % 2 == 0 else reversed(ARMS)):
            prompt = messages(service, row["question"])
            start = time.perf_counter()
            try:
                raw = predict(prompt, arm == "adapter")
                if not isinstance(raw, str):
                    raise ValueError("predictor must return a string")
            except Exception as exc:
                # A failed generation still counts as one attempted task.
                latency = (time.perf_counter() - start) * 1000
                failure = score(service, row["target"], "")
                failure.update(error=f"inference: {type(exc).__name__}: {exc}", ms=latency)
                record[arm] = failure
                continue
            latency = (time.perf_counter() - start) * 1000
            record[arm] = dict(score(service, row["target"], raw), ms=latency)
        records.append(record)
    return aggregate(records, families)


def aggregate(records, families):
    by_family = {f: summarize([r for r in records if r["example"]["family"] == f])
                 for f in families}
    return dict(records=records, overall=summarize(records), by_family=by_family)


def verify_scores(services, rows, families, run):
    """Recompute action outcomes and counts without running inference again."""
    records = run["records"]
    expected = [row for row in rows if row["family"] in families]
    if encode([r["example"] for r in records]) != encode(expected):
        raise ValueError("missing, reordered or edited evaluation cases")
    for record in records:
        row = record["example"]
        for arm in ARMS:
            result = record[arm]
            if not isinstance(result["raw"], str) or not 0 <= result["ms"] < math.inf:
                raise ValueError("invalid prediction or latency")
            replay = score(services[row["family"]], row["target"], result["raw"])
            if not result["raw"] and str(result["error"]).startswith("inference:"):
                replay["error"] = result["error"]
            if encode(dict(replay, ms=result["ms"])) != encode(result):
                raise ValueError("saved outcome differs from prediction")
    totals = aggregate(records, families)
    for key in ("overall", "by_family"):
        if encode(totals[key]) != encode(run[key]):
            raise ValueError("saved summary differs from predictions")
