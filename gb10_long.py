"""Synthetic-only comparison of three input strategies using the same offset prompt."""
import json
from pathlib import Path
import re
from tempfile import mkdtemp
from time import perf_counter

from core import sections
from gb10_check import fetch
from gb10_paired import cases, classify
from gb10_smoke import MODEL
from inference import clause_offsets, validate_model

ARMS = ("full", "sections", "clause")
NEW = (
    ("POSITIVE", "There is clear evidence of alpha"),
    ("NEGATIVE", "There is no evidence of alpha"),
    ("POSITIVE", "Alpha is plainly visible"),
    ("UNCERTAIN", "The appearance could represent alpha"),
    ("POSITIVE", "The study confirms alpha"),
    ("NEGATIVE", "Alpha is not evident"),
    ("POSITIVE", "Definite alpha is noted"),
    ("UNCERTAIN", "The presence of alpha remains uncertain"),
)


def reports():
    # Repeat all old long positives as a separate regression stratum.
    for group, text, gold in cases():
        if group == "long" and gold["alpha"][0] == "POSITIVE":
            yield "regression", text, *gold["alpha"]
    filler = "The synthetic reference image was obtained using the same projection. "
    for i in range(24):
        label, phrase = NEW[i % len(NEW)]
        before = (i // 8) * 9 + 2
        body = filler * before + phrase + ". " + filler * (22 - before)
        heading = "Findings" if i % 3 else "Impression"
        text = (f"Comparison: New synthetic series {i+1}.\nHistory: " + filler * (6 + i % 9)
                + f"\n{heading}: " + body)
        yield "new", text, label, phrase


def prepare(text, arm):
    if arm not in ARMS:
        raise ValueError("UNKNOWN_ARM")
    if arm == "full":
        return text, 0, False
    parts = [(name, a, b) for name, a, b in sections(text) if name in ("findings", "impression")]
    if len(parts) == 1:
        name, a, b = parts[0]
        if arm == "clause":
            hits = [c for c in clause_offsets(text) if a <= c["start"] < b
                    and re.search(r"\balpha\b", c["text"], re.I)]
            if len(hits) != 1:
                return text, 0, True
            a, b = hits[0]["start"], hits[0]["end"]
        prefix = name.title() + ": "
        return prefix + text[a:b] + ("." if arm == "clause" else ""), a - len(prefix), False
    return text, 0, True


def predict(model, text, arm):
    start = perf_counter()
    view, shift, fallback = prepare(text, arm)
    result = classify(model, view, ["alpha"])
    last = result["attempts"][-1]
    span = None
    label = None
    if "error" not in last:
        entry = last["reply"][0]
        label = entry["label"]
        if entry["start"] is not None:
            a, b = entry["start"], entry["end"]
            if (0 <= a + shift < b + shift <= len(text)
                    and text[a+shift:b+shift] == view[a:b]):
                span = [a + shift, b + shift]
    return dict(attempts=result["attempts"], seconds=perf_counter()-start, shift=shift,
                fallback=fallback, chars=len(view), label=label, span=span)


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
    root = Path(mkdtemp(prefix="gb10-long-", dir="work"))
    print(root, flush=True)
    (root / "settings.json").write_text(json.dumps(model, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, (group, text, _, _) in enumerate(reports()):
            if len(text) > model["max_report_chars"]:
                raise ValueError("REPORT_LIMIT")
            for j in range(3):
                arm = ARMS[(i+j) % 3]
                row = predict(model, text, arm)
                print(json.dumps(dict(index=i, group=group, arm=arm, **row)), file=out, flush=True)
            print(i+1, flush=True)


if __name__ == "__main__":
    run()
