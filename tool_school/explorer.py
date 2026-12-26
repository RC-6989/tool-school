"""Standalone, escaped HTML view of a verified evaluation."""
import json
from html import escape
from pathlib import Path

from . import data, diagnostics, evaluation, prompts

WEB = Path(__file__).with_name("web")
ARMS = evaluation.ARMS
KINDS = {"call": "Tool call", "ambiguous": "Clarification", "no_tool": "No tool"}


def code(value):
    return escape(json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True))


def action(value):
    if "abstain" in value:
        return "abstain(" + escape(value["abstain"]) + ")"
    args = ", ".join(f"{escape(k)}={code(v)}" for k, v in value["arguments"].items())
    return f'{escape(value["tool"])}({args})'


def status(result):
    return "pass" if result["metrics"]["task_success"] else "fail"


def card(record, arm, index):
    result = record[arm]
    valid = result["metrics"]["schema_valid"]
    state = status(result)
    reason = diagnostics.outcome(result, record["example"]["target"])
    raw = escape(result["raw"])
    try:
        parsed = evaluation.parse(result["raw"])
    except (ValueError, RecursionError):
        parsed = None
    proposal = raw or "No output"
    if parsed is not None:
        proposal = code(parsed)
        if valid and "tool" in parsed:
            args = ",\n".join(f'    <span>{escape(k)}</span>=<b>{code(v)}</b>'
                               for k, v in parsed["arguments"].items())
            proposal = f'<strong>{escape(parsed["tool"])}</strong>(\n{args}\n)'
        elif valid:
            proposal = f'<strong>abstain</strong>(<b>{code(parsed["abstain"])}</b>)'
    execution = "Skipped"
    if "result" in result:
        execution = code(result["result"])
    elif valid:
        execution = "No call" if "abstain" in parsed else "Lookup failed"
    explanation = reason
    if reason == "Wrong arguments":
        expected = record["example"]["target"]["arguments"]
        differences = [f"{escape(k)}: expected {code(v)}, got {code(parsed['arguments'][k])}"
                       for k, v in expected.items() if v != parsed["arguments"][k]]
        explanation = " · ".join(differences)
    elif reason == "Pass":
        explanation = "Matched the reviewed action"
    elif result["error"] and result["error"] != "wrong action or mock outcome":
        explanation = escape(result["error"])
    validation = "Valid" if valid else "Invalid"
    tone = "pass" if valid else "fail"
    return f"""<section class="card {state}">
    <div class="pair"><h3>{arm.title()}</h3><span class="badge {state}">{reason}</span></div>
    <pre class="proposal">{proposal}</pre>
    <div class="pair line">Schema validation <strong class="{tone}">{validation}</strong></div>
    <div class="pair line">Mock result <code>{execution}</code></div>
    <div class="note {state}">{explanation}</div>
    <details><summary>Raw output</summary><pre>{raw}</pre></details>
    <button class="replay" data-test="{index}" data-arm="{ARMS.index(arm)}">Edit in tester →</button></section>"""


def case(record, service, index):
    row = record["example"]
    target = row["target"]
    expected = action(target)
    if "tool" in target:
        expected += " → " + code(data.execute(service, target))
    prompt = prompts.messages(service, row["question"])
    trace = {"id": row["id"], "provenance": row["provenance"], "review": row["review"]}
    start = "" if index == 0 else "hidden"
    return f"""<article id="case-{index}" {start}>
    <div class="eyebrow">{escape(row['id'])} &nbsp; / &nbsp; {KINDS[row['kind']]}</div>
    <h2>{escape(row['question'])}</h2>
    <div class="expected">Expected <code>{expected}</code></div>
    <div class="grid">{''.join(card(record, a, index) for a in ARMS)}</div>
    <details class="trace"><summary>Prompt &amp; tool schemas</summary>
    <h4>Chat messages before tokenization</h4><pre>{code(prompt)}</pre>
    <h4>Available tools</h4><pre>{code(service['tools'])}</pre></details>
    <details class="trace"><summary>Review &amp; provenance</summary><pre>{code(trace)}</pre></details>
    </article>"""


def priority(record):
    outcomes = [diagnostics.outcome(record[a], record["example"]["target"]) for a in ARMS]
    return ("Wrong arguments" not in outcomes, outcomes.count("Pass") != 1, record["example"]["id"])


def picker(record, index):
    row = record["example"]
    states = [status(record[arm]) for arm in ARMS]
    flags = "".join(f'<span class="dot {s}" aria-label="{a} {s}" title="{a} {s}"></span>'
                    for a, s in zip(ARMS, states))
    return f"""<button class="pick" aria-controls="case-{index}" data-case="{index}"
        data-state="{'mixed' if 'fail' in states else 'both'}" aria-pressed="{str(index == 0).lower()}">
        <span>{escape(row['question'])}</span>{flags}</button>"""


def table(headers, rows):
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>"
                   for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def scorecard(run):
    rows = []
    for family, summary in run["by_family"].items():
        for arm in ARMS:
            results = summary[arm]
            ratios = [f'{results[k]["correct"]}/{results[k]["total"]}' for k in evaluation.METRICS]
            rows.append([family, arm.title(), *ratios, f'{results["mean_ms"]:.4f}'])
    scores = table(["Family", "Arm", "Tool", "Abstain", "Schema", "Arguments", "Task", "Mean ms"], rows)
    counts = diagnostics.breakdown(run["records"])
    names = sorted(set(counts["base"]) | set(counts["adapter"]))
    errors = table(["Outcome", "Base", "Adapter"],
                   [[name, *(f'{counts[a][name]}/{len(run["records"])}' for a in ARMS)] for name in names])
    note = ("Times measure fixture lookup. The scripted differences have no predictive meaning."
            if run["mode"] == "fixture" else "Times include decoding without warm-up. Order alternates by row.")
    if run["mode"] == "external":
        note = "Times measure replay of supplied outputs. Their source is unverified."
    return f"""<h2>Per-family scores</h2>{scores}
    <p>Tool and arguments use call requests. Abstention requires the right reason.
    Schema and task cover every request. {note}</p>
    <h2>Outcome breakdown</h2>{errors}
    <p>Each prediction counts once. The first failed stage takes precedence over a wrong action.</p>"""


def stress(audit):
    rows, examples = [], []
    for family, group in audit["by_family"].items():
        n = group["eligible"]
        ratios = [f'{group[k][m]}/{n}' for k, m in (("control", "task"), ("mutation", "schema"),
                                                    ("mutation", "executed"), ("mutation", "task"))]
        rows.append([family, *ratios, group["skipped"]])
    for case_data in audit["cases"]:
        examples.append(f'<details><summary>{escape(case_data["question"])}</summary>'
                        f'<pre>{code(case_data)}</pre></details>')
    results = table(["Family", "Original passes", "Swap valid", "Swap executes", "Swap passes", "Skipped"], rows)
    return f"""<h2>Can a wrong call still execute?</h2>
    <p>Scorer test across all families · {len(examples)} matched pairs · no model involved</p>
    <p>Take each reviewed call and change one argument to another documented value
    with a mock response. Keep the original question and tool. Check the schema,
    execute the mock and compare with the reviewed action.</p>{results}
    <p>Only calls with a matching alternative qualify. Swaps execute by design.
    This measures the evaluator's behavior, not how frequently models make mistakes.</p>
    <h3>Inspect the probes</h3>{''.join(examples)}"""


def render(run, services, audit=None):
    fake = run["mode"] == "fixture"
    records = sorted(run["records"], key=priority)
    manifest = run["manifest"]
    label = "Scripted fixtures · No model run" if fake else "Model inference"
    title = ", ".join(manifest[run["split"]]).title()
    if run["mode"] == "external":
        label = "Imported outputs · Unverified origin"
    split = "Held-out" if run["split"] == "heldout" else "Validation"
    rail = "".join(picker(r, i) for i, r in enumerate(records))
    cases = "".join(case(r, services[r["example"]["family"]], i) for i, r in enumerate(records))
    panels = {"Call tester": (WEB / "tester.html").read_text(encoding="utf8"),
              "Compare runs": f"""
    <div class="intro"><div><h1>Compare runs</h1>
    <p>{escape(title)} · {split} service · {label}. Edits in the tester stay separate.</p></div>
    <button id="download">Export prompts ↓</button></div>
    <div class="runstrip">{''.join(f'<b>{a.title()} · {run["overall"][a]["task_success"]["correct"]}/{len(records)} passed</b>' for a in ARMS)}
    <button id="to-scores">View scorecard →</button></div>
    <div class="workspace"><aside>
    <div class="railhead"><strong>Requests ({len(records)})</strong>
    <select id="filter" aria-label="Filter requests"><option value="all">All cases</option>
    <option value="mixed">Any failure</option><option value="both">Both pass</option></select></div>
    <div class="legend"><span>Input</span><span>B</span><span>A</span></div>{rail}
    <div class="key">B &nbsp; Base &nbsp; / &nbsp; A &nbsp; Adapter</div></aside>
    <div class="focus">{cases}<p id="empty" hidden>No matching requests.</p></div></div>""",
              "Scorecard": scorecard(run)}
    if audit is not None:
        panels["Stress test"] = stress(audit)
    meta = {key: v for key, v in run.items() if key not in ("records", "overall", "by_family")}
    panels["Run details"] = f"""<h2>Split &amp; reproducibility</h2>
        <p>All endpoints from a family stay together. The model sees the current tool descriptions
        and schemas at inference. Held-out requests are excluded from adapter training and validation.
        Pretraining exposure is unknown.</p><pre>{code(meta)}</pre>"""
    tabs, views = [], []
    for i, (name, content) in enumerate(panels.items()):
        tabs.append(f'<button aria-controls="view-{i}" aria-pressed="{str(i == 0).lower()}">{name}</button>')
        views.append(f'<section id="view-{i}" class="view" {"" if i == 0 else "hidden"}>{content}</section>')
    payload = []
    for r in records:
        row = r["example"]
        service = services[row["family"]]
        payload.append({"id": row["id"], "family": row["family"], "question": row["question"],
                        "target": row["target"], "messages": prompts.messages(service, row["question"]),
                        "outputs": [r[a]["raw"] for a in ARMS]})
    bundle = {"cases": payload, "services": {f: services[f] for f in manifest[run["split"]]},
              "mode": run["mode"], "split": split}
    # Never let a question or a completion terminate the script element.
    packed = json.dumps(bundle, ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    css = (WEB / "style.css").read_text(encoding="utf8")
    js = "\n".join((WEB / name).read_text(encoding="utf8")
                   for name in ("scorer.js", "explorer.js", "tester.js"))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Tool School · {escape(title)} · {label}</title><style>{css}</style></head>
    <body><header><div class="wrap pair"><div class="brand">
    <svg width="31" height="32" viewBox="0 0 32 32" aria-hidden="true">
    <path fill="#ff784a" d="M0 4h32v6H0zm4 10h10v15H8v-9H4zm14 0h10v6h-4v9h-6z"/></svg>Tool School</div>
    <nav aria-label="Report sections">{''.join(tabs)}</nav>
    <a class="repo" rel="noreferrer" href="https://github.com/RC-6989/tool-school">GitHub ↗</a></div></header>
    <main class="wrap"><noscript>Enable JavaScript for local scoring and navigation.</noscript>
    {''.join(views)}
    <footer>{label} · No live API calls
    <a href="https://github.com/RC-6989/tool-school#quickstart" rel="noreferrer">Run locally ↗</a></footer>
    </main><script>const bundle = {packed};\n{js}</script></body></html>"""
