"""Filesystem workflow. All artifacts stay under the selected workspace."""
import argparse
import json
import sys
from pathlib import Path

from . import data, diagnostics, evaluation, explorer, external, model, prompts, report
from . import __version__, api_cli, regression
from .artifacts import apply_receipt, archive, digest, read, save, seal, verified_examples, verify_result


def parser():
    root = argparse.ArgumentParser(prog="python3 -m tool_school")
    root.add_argument("--version", action="version", version="Tool School " + __version__)
    root.add_argument("--work", type=Path, default=Path("runs/demo"))
    subs = root.add_subparsers(dest="command", required=True)
    api_cli.add_parsers(subs)
    regression.add_parser(subs)
    imp = subs.add_parser("import", help="validate and snapshot services")
    imp.add_argument("directories", type=Path, nargs="+")
    export = subs.add_parser("export", help="print evaluation prompts without reference answers")
    export.add_argument("--split", choices=("heldout", "validation"), default="heldout")
    for name, description in (("generate", "render pending examples"),
                              ("split", "reserve disjoint service families")):
        subs.add_parser(name, help=description).add_argument("--seed", type=int, default=42)
    subs.add_parser("inspect", help="print examples and review hashes")
    subs.add_parser("review", help="apply content-bound approvals").add_argument("approvals", type=Path)
    subs.add_parser("check", help="verify all reviews and family assignments")
    subs.add_parser("probe", help="emit a deterministic all-family argument-swap audit as JSON")
    train = subs.add_parser("train", help="fit an adapter on verified pairs")
    train.add_argument("--config", type=Path, default=Path("configs/default.json"))
    for name, description in (("evaluate", "score paired calls and abstentions"),
                              ("report", "render saved scores as Markdown")):
        sub = subs.add_parser(name, help=description)
        sub.add_argument("--split", choices=("heldout", "validation"), default="heldout")
        source = sub.add_mutually_exclusive_group()
        source.add_argument("--fixture", action="store_true", help="select scripted predictions")
        source.add_argument("--external", action="store_true", help="use previously collected outputs")
        if name == "evaluate":
            sub.add_argument("--predictions", type=Path, help="fixture strings by question or external outputs by ID")
        else:
            sub.add_argument("--html", action="store_true", help="write a standalone interactive report")
    return root


def fixture_predictor(predictions):
    def predict(messages, adapter):
        question = messages[-1]["content"]
        arm = "adapter" if adapter else "base"
        raw = predictions.get(question, {}).get(arm)
        if not isinstance(raw, str):
            raise ValueError(f"missing fixture prediction for {arm} on {question!r}")
        return raw
    return predict


def run(args):
    if args.command in ("catalog", "build", "diff", "validate"):
        return api_cli.run(args)
    if args.command == "compare":
        return regression.run(args)
    work = args.work
    cmd = args.command
    source = work / "services.json"
    examples = work / "examples.json"
    plan = work / "manifest.json"
    adapter = work / "adapter"
    if work.is_symlink() or any(p.is_symlink() for p in (source, examples, plan, adapter)):
        raise ValueError("workspace and data artifacts must not be symbolic links")
    if cmd == "import":
        services = {}
        for folder in args.directories:
            batch = data.read_services(folder)
            if batch.keys() & services.keys():
                raise ValueError("duplicate service family across input directories")
            services.update(batch)
        data.generate(services, 0)  # Check shared names and requests across directories.
        if work.exists() and any(work.iterdir()):
            if source.is_file() and digest(read(source)) == digest(services):
                print("Reusing existing service snapshot", source)
                return
            raise ValueError("import needs a fresh --work directory")
        return save(source, services)
    services = read(source)
    if cmd == "generate":
        generated = data.generate(services, args.seed)
        if examples.exists():
            existing, _ = verified_examples(services, examples)
            if existing[0]["provenance"]["seed"] != args.seed:
                raise ValueError("choose a fresh --work directory for a new generation seed")
            print("Reusing existing examples and reviews", examples)
            return
        return save(examples, {"rows": generated, "receipts": []})
    rows, receipts = verified_examples(services, examples)
    if cmd == "inspect":
        for row in rows:
            print(digest(row), prompts.encode(row))
        return
    if cmd == "review":
        receipt = read(args.approvals)
        reviewed = apply_receipt(services, rows, receipt)
        if receipt not in receipts:
            receipts.append(receipt)
            return save(examples, {"rows": reviewed, "receipts": receipts})
        print("Already reviewed", examples)
        return
    if cmd == "split":
        proposed = data.split(services, rows, args.seed)
        if plan.exists() and read(plan) != proposed:
            raise ValueError("manifest differs; choose a fresh --work directory")
        return save(plan, proposed)
    manifest = read(plan)
    data.verify(services, rows, manifest)
    if cmd == "export":
        cases = external.export_cases(services, rows, manifest, args.split)
        print(json.dumps(cases, indent=2, ensure_ascii=True))
        return
    if cmd == "probe":
        print(json.dumps(diagnostics.probe(services, rows, manifest), sort_keys=True, indent=2))
        return
    if cmd == "check":
        print(f"{len(rows)} approved examples")
        for key in ("train", "validation", "heldout"):
            print(key, ", ".join(manifest[key]))
        return
    fingerprint = digest([manifest, [prompts.messages(services[r["family"]], r["question"])
                                     for r in rows]])
    if cmd == "train":
        model.train(prompts.samples(services, rows, manifest, "train"),
                    prompts.samples(services, rows, manifest, "validation"),
                    adapter, fingerprint, read(args.config))
        print(adapter / "metadata.json")
        return
    mode = "external" if args.external else "fixture" if args.fixture else "model"
    prefix = work / f"{mode}-{args.split}"
    path = prefix.with_suffix(".json")
    if any(prefix.with_suffix(ext).is_symlink() for ext in (".json", ".md", ".html")):
        raise ValueError("evaluation artifacts must not be symbolic links")
    if cmd == "report":
        if not path.is_file():
            flag = f" --{mode}" if mode != "model" else ""
            raise FileNotFoundError(f"missing {path}; run evaluate{flag} --split {args.split} first")
        result = read(path)
        if (result["fingerprint"], result["mode"], result["split"]) != (fingerprint, mode, args.split):
            raise ValueError("stale or mismatched report input; evaluate again")
        verify_result(result)
        evaluation.verify_scores(services, rows, manifest[args.split], result)
        if result["manifest"] != manifest:
            raise ValueError("report split no longer matches the manifest")
        destination = prefix.with_suffix(".html" if args.html else ".md")
        if args.html:
            audit = diagnostics.probe(services, rows, manifest) if args.fixture else None
            rendered = explorer.render(result, services, audit)
        else:
            rendered = report.render(result)
        if destination.exists() and destination.read_text(encoding="utf8") != rendered:
            raise ValueError("report already exists with different content; preserve it before rendering")
        return save(destination, rendered)
    if args.external:
        if not args.predictions:
            raise ValueError("--external requires --predictions with paired JSON strings by ID")
        if args.predictions.resolve() == path.resolve():
            raise ValueError("prediction input and evaluation output must differ")
        responses = read(args.predictions)
        predict = external.predictor(services, rows, manifest, args.split, responses)
        meta = {"responses_sha256": digest(responses)}
        print("EXTERNAL: replaying supplied predictions; times measure lookup only")
    elif args.fixture:
        predictions_path = args.predictions or Path("samples/predictions.json")
        if predictions_path.resolve() == path.resolve():
            raise ValueError("prediction input and evaluation output must differ")
        predictions = read(predictions_path)
        predict = fixture_predictor(predictions)
        for row in rows:
            if row["family"] in manifest[args.split]:
                for adapter_enabled in (False, True):
                    predict([{"content": row["question"]}], adapter_enabled)
        meta = {"predictions_sha256": digest(predictions)}
        print("FIXTURE: scripted predictions only, no model inference")
    else:
        if args.predictions:
            raise ValueError("--predictions requires --fixture or --external")
        try:
            predict, meta = model.load(adapter, fingerprint)
        except FileNotFoundError as exc:
            raise ValueError("missing adapter files; train first or use evaluate --fixture") from exc
    result = evaluation.evaluate(services, rows, manifest[args.split], predict)
    result.update(mode=mode, split=args.split, manifest=manifest, fingerprint=fingerprint,
                  metadata=meta, python=sys.version)
    seal(result)
    verify_result(result)
    archive(path)
    save(path, result)
    for arm, stats in result["overall"].items():
        task = stats["task_success"]
        print(f'{arm} task success {task["correct"]}/{task["total"]}')


def main():
    root = parser()
    try:
        return run(root.parse_args())
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, ImportError,
            AttributeError, RecursionError) as exc:
        root.error(str(exc))
