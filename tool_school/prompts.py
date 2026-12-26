"""One prompt contract for supervision and both inference arms."""
import json

from . import data

SYSTEM = (
    'Return only one JSON object. Use {"tool":"name","arguments":{...}} for a '
    'documented call. If a required value is missing use {"abstain":"clarify"}. '
    'If no tool is needed use {"abstain":"no_tool"}. Never guess. Tools: '
)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def messages(service, question):
    return [
        {"role": "system", "content": SYSTEM + encode(service["tools"])},
        {"role": "user", "content": question},
    ]


def samples(services, rows, manifest, partition):
    data.verify(services, rows, manifest)
    if partition not in ("train", "validation"):
        raise ValueError("held-out examples cannot become training pairs")
    families = manifest[partition]
    return [(messages(services[r["family"]], r["question"]), encode(r["target"]))
            for r in rows if r["family"] in families]
