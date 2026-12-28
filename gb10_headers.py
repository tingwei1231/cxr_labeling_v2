"""Compare conservative line-heading handling in the synthetic clause-ID adapter."""
import json
from pathlib import Path
import re
from tempfile import mkdtemp

from gb10_check import fetch
from gb10_clause_id import by_id, PROMPT
from gb10_context import cases, POS, NEG
from gb10_smoke import MODEL
from inference import clause_offsets

HEADER = re.compile(r"(?:(?:current|final|overall|radiographic)[ \t]+assessment|"
                    r"(?:(?:radiology|exam|study|chest)[ \t]+)?report|"
                    r"(?:study|exam|findings|radiology)[ \t]+summary)[ \t]*[:：][ \t]*", re.I)


def heading_offsets(text):
    result = []
    for clause in clause_offsets(text):
        start, end = clause["start"], clause["end"]
        line_start = text.rfind("\n", 0, start) + 1
        if not text[line_start:start].strip():
            match = HEADER.match(text, start, end)
            if match:
                start = match.end()
        if start < end:
            result.append(dict(start=start, end=end, text=text[start:end]))
    return result


ARMS = {"original": clause_offsets, "heading": heading_offsets}


def fixtures():
    for i, (_, text, names, gold) in enumerate(cases()):
        if i % 15 in (2, 13, 14):
            label, phrase = gold[names[0]]
            yield "previous", text, names[0], label, phrase
    for name in ("alpha", "beta"):
        for i, title in enumerate(("Final assessment:", "RADIOLOGY REPORT :", "Exam summary：",
                                   "Overall assessment:", "Chest report:", "Radiology summary:")):
            phrase = (f"{name.title()} is clearly demonstrated" if i % 2 == 0
                      else f"There is no sign of {name}")
            text = "Comparison: Earlier image available.\n  " + title + "  " + phrase + "."
            yield "new", text, name, POS if not i % 2 else NEG, phrase
        for prefix, phrase, label in (
            ("", f"At 12:30 the image shows {name}", POS),
            ("", f"Observation at 09:15 shows no {name}", NEG),
            ("", f"{name.title()}: present on this image", POS),
            ("", f"Review of the report: no {name} is visible", NEG),
            ("Findings: ", f"The report: {name} is again visible", POS),
            ("Findings: First image clear. ", f"Report: no {name} today", NEG),
        ):
            yield "colon", prefix + phrase + ".", name, label, phrase


def run():
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    model = dict(generation=dict(temperature=0, max_tokens=256, chat_template_kwargs={"enable_thinking": False}))
    root = Path(mkdtemp(prefix="gb10-headers-", dir="work"))
    print(root, flush=True)
    (root / "settings.json").write_text(json.dumps(dict(model=MODEL, prompt=PROMPT, **model), indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, (group, text, target, _, _) in enumerate(fixtures()):
            for j in range(2):
                arm = tuple(ARMS)[(i+j) % 2]
                result = by_id(model, text, [target], ARMS[arm])
                print(json.dumps(dict(index=i, group=group, arm=arm, **result)), file=out, flush=True)
            print(i+1, flush=True)


if __name__ == "__main__":
    run()
