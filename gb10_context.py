"""Synthetic-only context-loss challenge for the previous section extractor."""
import json
from pathlib import Path
import re
from tempfile import mkdtemp
from time import perf_counter

from core import sections
from gb10_check import fetch
from gb10_long import prepare
from gb10_paired import classify
from gb10_smoke import MODEL
from inference import validate_model

GROUPS = ("negation", "history", "conflict", "multiple", "unheaded")
ARMS = ("full", "sections")
# Cases are built before inference. Only text and requested finding names reach the adapter.
POS, NEG, ABS = "POSITIVE", "NEGATIVE", "NOT_MENTIONED"


def cases():
    for target in ("Alpha", "Beta"):
        other = "Beta" if target == "Alpha" else "Alpha"
        key = target.lower()
        names = [key]
        negative = f"No {key} on the current study"
        positive = f"{target} is visible today"
        history = f"History: Previous {key}.\n"
        neutral = "Findings: The image is clear."
        for header in ("", "Comparison: ", "Current assessment: "):
            yield "negation", header + negative + ".\n" + neutral, names, {key: (NEG, negative)}
        for clause, label in [(positive, POS), (negative, NEG), ("No interval findings", ABS)]:
            yield "history", history + "Findings: " + clause + ".", names, {
                key: (label, None if label == ABS else clause)}
        for first, second in [("Findings", "Impression"), ("Impression", "Findings"),
                              ("Findings", "Findings")]:
            yield "conflict", f"{first}: {positive}.\n{second}: {negative}.", names, None
        other_neg = f"No {other.lower()} on the current study"
        gold = {key: (POS, positive), other.lower(): (NEG, other_neg)}
        for text in [f"Comparison: Prior images available.\nFindings: {positive}. {other_neg}.",
                     f"{other_neg}.\nImpression: {positive}.",
                     f"Findings: {positive}.\nImpression: {other_neg}."]:
            yield "multiple", text, list(gold), gold
        for prefix, clause, label in [("", positive, POS), ("Report: ", negative, NEG),
                                      ("Study summary: ", positive, POS)]:
            yield "unheaded", prefix + clause + ".", names, {key: (label, clause)}


def route(text, targets):
    """Conservative synthetic policy. Review ambiguous structure before inference."""
    parts = list(sections(text))
    read = [(a, b) for name, a, b in parts if name in ("findings", "impression")]
    if len(read) != 1:
        return "review"
    a, b = read[0]
    if not text[a:b].strip():
        return "review"
    for name, start, stop in parts:
        if (start, stop) == (a, b):
            continue
        fragment = text[start:stop]
        if name == "unknown" and fragment.strip():
            return "full"
        if any(re.search(r"\b" + re.escape(k) + r"\b", fragment, re.I) for k in targets):
            return "full"
    return "sections"


def run():
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    model = dict(adapter="local", engine="vllm", model=MODEL,
                 endpoint="http://127.0.0.1:8000/v1/chat/completions", clause_offsets=True,
                 model_revision="unverified", tokenizer_revision="unverified",
                 quantization="unverified", max_report_chars=3000,
                 generation=dict(temperature=0, max_tokens=256,
                                 chat_template_kwargs={"enable_thinking": False}))
    validate_model(model)
    root = Path(mkdtemp(prefix="gb10-context-", dir="work"))
    print(root, flush=True)
    (root / "settings.json").write_text(json.dumps(model, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, (group, text, targets, _) in enumerate(cases()):
            for j in range(2):
                arm = ARMS[(i+j) % 2]
                start = perf_counter()
                view, shift, fallback = prepare(text, arm)
                result = classify(model, view, targets)
                result.update(index=i, group=group, arm=arm, shift=shift, fallback=fallback,
                              seconds=perf_counter()-start)
                print(json.dumps(result), file=out, flush=True)
            print(i+1, flush=True)


if __name__ == "__main__":
    run()
