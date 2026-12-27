"""Read one reviewed tool-call sequence or recorded response per JSONL line."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Optional

from . import data, evaluation, providers


@dataclass
class Trace:
    group: str
    calls: Optional[list]
    error: Optional[str] = None


@dataclass
class Run:
    records: dict
    sha256: str


def label(value):
    return (isinstance(value, str) and 0 < len(value) <= 256 and value == value.strip()
            and value.isprintable())


def _invalid(group, reason, strict):
    if strict:
        raise ValueError(reason)
    return Trace(group, None, reason)


def _record(obj, strict):
    group = obj.get("group", "all")
    if not label(group):
        raise ValueError("group must be a nonblank printable string (up to 256 characters)")
    if "custom_id" in obj:
        # OpenAI Batch results also have a provider-assigned id, unrelated to case identity.
        key = obj["custom_id"]
        envelope = obj.get("response")
        if "calls" in obj or "response" not in obj:
            raise ValueError("expected a Batch output envelope")
        if (obj.get("error") is not None or not isinstance(envelope, dict)
                or envelope.get("status_code") != 200):
            return key, _invalid(group, "provider_error", strict)
        response = envelope.get("body")
    else:
        key = obj.get("id")
        fields = obj.keys() - {"id", "group"}
        if fields == {"calls"}:
            calls = obj["calls"]
            if not isinstance(calls, list) or not all(
                isinstance(c, dict) and set(c) == {"name", "arguments"} and label(c["name"])
                and isinstance(c["arguments"], dict) for c in calls
            ):
                raise ValueError("calls must be a list of name and arguments objects")
            return key, Trace(group, calls)
        if fields != {"response"}:
            raise ValueError("expected id, optional group, and exactly one of calls or response")
        response = obj["response"]
    try:
        if not isinstance(response, dict):
            raise ValueError("expected a response object")
        calls = providers.extract(response)
    except (ValueError, RecursionError):
        return key, _invalid(group, "invalid_response", strict)
    return key, Trace(group, calls)


def load(path, *, strict=False):
    """Stream input, retaining only comparison data. Never echo provider payloads."""
    records = {}
    digest = sha256()
    with Path(path).open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            digest.update(raw)
            if not raw.strip():
                continue
            location = f"{path}:{number}"
            try:
                obj = evaluation.parse(raw.decode("utf8"))
                # Reject escaped lone surrogates before generating terminal or XML output.
                data._check_json(obj)
            except (ValueError, RecursionError):
                raise ValueError(f"{location}: invalid UTF-8 JSON object or duplicate key") from None
            try:
                key, record = _record(obj, strict)
                if not label(key):
                    raise ValueError("expected a printable, nonblank case ID (up to 256 characters)")
                if key in records:
                    raise ValueError("duplicate case ID")
            except ValueError as exc:
                raise ValueError(f"{location}: {exc}") from None
            records[key] = record
    if not records:
        raise ValueError(f"{path}: no cases found")
    return Run(records, digest.hexdigest())
