"""Export evaluation prompts and replay paired, externally generated completions."""

from . import data, prompts


def export_cases(services, rows, manifest, split):
    """Return only the case ID and the chat messages seen by both models."""
    if split not in ("heldout", "validation"):
        raise ValueError("Expected heldout or validation split")
    data.verify(services, rows, manifest)
    return [
        {"id": row["id"], "messages": prompts.messages(services[row["family"]], row["question"])}
        for row in rows if row["family"] in manifest[split]
    ]


def predictor(services, rows, manifest, split, responses):
    """Validate the entire response set before scoring. Preserve even empty completions."""
    cases = export_cases(services, rows, manifest, split)
    if not isinstance(responses, dict):
        raise ValueError("Expected a response object keyed by case ID")
    expected = {case["id"] for case in cases}
    missing = sorted(expected - responses.keys())
    extra = sorted(map(str, responses.keys() - expected))
    if missing or extra:
        raise ValueError(f"Response IDs differ from {split}: missing {missing}, extra {extra}")

    # The evaluator alternates arm order. Match the full prompt instead of counting calls.
    lookup = {}
    for case in cases:
        pair = responses[case["id"]]
        if (not isinstance(pair, dict) or pair.keys() != {"base", "adapter"}
                or not all(isinstance(raw, str) for raw in pair.values())):
            raise ValueError(f"{case['id']} requires exactly base and adapter strings")
        key = prompts.encode(case["messages"])
        if key in lookup:
            raise ValueError("Cannot match duplicate evaluation prompts")
        lookup[key] = pair.copy()

    def predict(messages, adapter):
        if type(adapter) is not bool:
            raise ValueError("adapter must be a boolean")
        key = prompts.encode(messages)
        if key not in lookup:
            raise ValueError("Prompt does not match an exported case")
        return lookup[key]["adapter" if adapter else "base"]

    return predict
