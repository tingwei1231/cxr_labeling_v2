"""Paired, sequential GB10 adapter benchmark. Only built-in synthetic reports."""
from http.client import HTTPException
import json
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

from fixtures import synthetic_package
from gb10_check import fetch
from gb10_smoke import MODEL
from inference import request, validate_reply, validate_model

GROUPS = ("positive", "negative", "uncertain", "multiple", "long")
LABELS = ("POSITIVE", "NEGATIVE", "UNCERTAIN")
PHRASES = (("Alpha detected", "Alpha identified", "Alpha seen", "Alpha demonstrated"),
           ("Alpha absent", "Alpha not detected", "Alpha is absent", "Alpha not seen"),
           ("Alpha suspected", "Alpha cannot be excluded", "Questionable alpha", "Alpha may be present"))


def cases():
    for i in range(20):
        for group in GROUPS:
            kind = GROUPS.index(group) if group in GROUPS[:3] else i % 3
            phrase = PHRASES[kind][i % 4]
            prefix = f"Comparison: Synthetic study {i + 1}.\n"
            if group == "long":
                prefix += "History: " + ("Prior comparison images were available for this synthetic examination. " * (24 + i % 12)) + "\n"
            text = prefix + ("Findings: " if i % 2 == 0 else "Impression: ") + phrase + "."
            gold = {"alpha": (LABELS[kind], phrase)}
            if group == "multiple":
                beta = PHRASES[(kind + 1) % 3][i % 4].replace("Alpha", "Beta").replace("alpha", "beta")
                text += " " + beta + "."
                gold["beta"] = (LABELS[(kind + 1) % 3], beta)
            yield group, text, gold


def classify(model, text, targets):
    package = {"findings": {}}
    context = {}
    for target in targets:
        fixture = synthetic_package(target)
        package["findings"].update(fixture["findings"])
        context[target] = {"rules": sorted(fixture["rules"], key=lambda r: r["id"])}
    attempts = []
    start = perf_counter()
    for _ in range(2):
        attempt = {}
        attempts.append(attempt)
        try:
            reply = request(model, text, targets, context)
            attempt["reply"] = reply
            validate_reply(reply, targets, text, package)
            break
        except (ValueError, OSError, KeyError, IndexError, TypeError, HTTPException) as exc:
            attempt["error"] = str(exc) if str(exc).startswith("MODEL_") else type(exc).__name__
    return dict(attempts=attempts, seconds=perf_counter() - start)


def run(parent):
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    model = dict(adapter="local", engine="vllm", model=MODEL,
                 endpoint="http://127.0.0.1:8000/v1/chat/completions",
                 model_revision="unverified", tokenizer_revision="unverified",
                 quantization="unverified", max_report_chars=3000,
                 generation=dict(temperature=0, max_tokens=256,
                                 chat_template_kwargs={"enable_thinking": False}))
    validate_model(model)
    root = Path(mkdtemp(prefix="gb10-paired-", dir=parent))
    print(root, flush=True)
    (root / "settings.json").write_text(json.dumps(model, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for index, (group, text, targets) in enumerate(cases()):
            if len(text) > model["max_report_chars"]:
                raise ValueError("REPORT_LIMIT")
            for enhanced in (bool(index % 2), not bool(index % 2)):
                result = classify(dict(model, clause_offsets=enhanced), text, list(targets))
                print(json.dumps(dict(index=index, group=group, enhanced=enhanced, **result)),
                      file=out, flush=True)
            if index % 10 == 9:
                print(index + 1, flush=True)
    return root


if __name__ == "__main__":
    run(Path("work"))
