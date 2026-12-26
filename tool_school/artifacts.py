"""Content checks for trusted local experiments. No executable serialization."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import data, evaluation


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def read(path):
    return evaluation.parse(path.read_text(encoding="utf8"))


def save(path, value):
    content = value if isinstance(value, str) else json.dumps(
        value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    Path(tmp.name).replace(path)
    print(path)


def archive(path):
    """Keep prior measurements and reports together by evaluation digest."""
    reports = [path.with_suffix(ext) for ext in (".md", ".html")]
    if not path.exists():
        if any(p.exists() for p in reports):
            raise ValueError("orphaned report; use a fresh workspace")
        return
    old = read(path)
    verify_result(old)
    previous = path.with_name(f"{path.stem}-{old['sha256']}")
    for src in (path, *reports):
        if src.exists():
            dst = previous.with_suffix(src.suffix)
            if dst.is_symlink() or (dst.exists() and dst.read_bytes() != src.read_bytes()):
                raise ValueError("conflicting archive; use a fresh workspace")
            src.replace(dst)


def apply_receipt(services, rows, receipt):
    approved = receipt["approved"]
    drafts = data.generate(services, rows[0]["provenance"]["seed"])
    pending = {r["id"]: digest(r) for r in drafts}
    if not isinstance(approved, dict) or any(
            k not in pending or pending[k] != v for k, v in approved.items()):
        raise ValueError("approval does not match pending content; inspect the new rows")
    for row in rows:
        mark = row["review"]
        if (row["id"] in approved and mark["status"] == "approved"
                and mark["reviewer"] != receipt["reviewer"]):
            raise ValueError("cannot overwrite an existing reviewer")
    return data.review(services, rows, list(approved), receipt["reviewer"])


def verified_examples(services, path):
    examples = read(path)
    rows = examples["rows"]
    data.validate_rows(services, rows)
    rebuilt = data.generate(services, rows[0]["provenance"]["seed"])
    for receipt in examples["receipts"]:
        rebuilt = apply_receipt(services, rebuilt, receipt)
    if digest(rebuilt) != digest(rows):
        raise ValueError("review statuses do not match saved receipts")
    return rows, examples["receipts"]


def seal(result):
    files = Path(__file__).parent.glob("*.py")
    result.update(version=1, created_utc=datetime.now(timezone.utc).isoformat(),
                  source_sha256=digest({p.name: p.read_text(encoding="utf8") for p in files}))
    result["sha256"] = digest(result)


def verify_result(result):
    expected = digest({k: v for k, v in result.items() if k != "sha256"})
    if result.get("sha256") != expected or result.get("version") != 1:
        raise ValueError("evaluation changed; rerun evaluate in a fresh workspace")
    meta = result["metadata"]
    if result["mode"] == "fixture":
        if set(meta) != {"predictions_sha256"}:
            raise ValueError("expected scripted prediction provenance")
    elif result["mode"] == "external":
        if set(meta) != {"responses_sha256"}:
            raise ValueError("expected external response provenance")
    elif result["mode"] != "model" or meta.get("fingerprint") != result["fingerprint"]:
        raise ValueError("missing matching model provenance")
