"""Portable GitHub Markdown report. Treat model text as untrusted."""
from html import escape

from .evaluation import ARMS, METRICS
from .prompts import encode


def cell(value):
    text = escape(str(value)).replace("|", "&#124;").replace(chr(96), "&#96;")
    for char in "[]*~\\":
        text = text.replace(char, f"&#{ord(char)};")
    return "<code>" + text.replace("\n", " ").replace("\r", " ") + "</code>"


def outcome(result):
    valid = "valid" if result["metrics"]["schema_valid"] else "invalid"
    status = "pass" if result["metrics"]["task_success"] else cell(result["error"] or "failed")
    value = " → " + cell(encode(result["result"])) if "result" in result else ""
    return f'{cell(result["raw"])}{value}<br>{valid} · {status} · {result["ms"]:.2f} ms'


def render(run):
    fake = run["mode"] == "fixture"
    label = "FIXTURE · scripted predictions, no model run" if fake else "Model inference"
    if run["mode"] == "external":
        label = "External outputs · supplied pairs, origin unverified"
    lines = [f'# Tool School · {run["split"]}', "", f"**{label}**", "",
             f'Dataset and prompt fingerprint {cell(run["fingerprint"])}', "",
             f'Evaluated {cell(run["created_utc"])} · source {cell(run["source_sha256"])}', "",
             "Family | Arm | Tool | Abstention | Schema | Arguments | Task | Mean ms",
             "---|---|---|---|---|---|---|---"]
    for family, summary in [("Overall", run["overall"]), *run["by_family"].items()]:
        for arm in ARMS:
            stats = summary[arm]
            ratios = [f'{stats[k]["correct"]}/{stats[k]["total"]}' for k in METRICS]
            lines.append(" | ".join([family, arm, *ratios, f'{stats["mean_ms"]:.3f}']))
    lines += ["", "Tool and arguments use call rows. Abstention requires the right reason. "
              "Schema and task cover every row. Times include prediction only.", ""]
    if run["mode"] != "model":
        lines.append("Latency measures local lookup only.")
    else:
        meta = run["metadata"]
        for key in ("config", "training_seconds", "peak_cuda_bytes", "peak_rss_bytes",
                    "inference_peak_cuda_bytes", "inference_peak_rss_bytes"):
            lines += [f'- {key} {cell(encode(meta.get(key)))}']
    for item in run["records"]:
        row = item["example"]
        lines += ["", f'## {row["id"]} · {row["kind"]}', "", cell(row["question"]), "",
                  "Expected " + cell(encode(row["target"])), "",
                  "Base | Adapter", "---|---", " | ".join(outcome(item[a]) for a in ARMS),
                  "", "Source " + cell(encode(row["provenance"])),
                  "", "Review " + cell(encode(row["review"]))]
    return "\n".join(lines) + "\n"
