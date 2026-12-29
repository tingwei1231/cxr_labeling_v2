"""Paired synthetic comparison of joint vs serial single-target requests."""
import json
from pathlib import Path
from tempfile import mkdtemp

from gb10_check import fetch
from gb10_clause_id import PROMPT, by_id
from gb10_context import POS, NEG
from gb10_headers import heading_offsets
from gb10_schema import cases, response_schema
from gb10_smoke import MODEL

ARMS = ("joint", "split")
GENERATION = dict(temperature=0, max_tokens=256, chat_template_kwargs={"enable_thinking": False})


def batch():
    for i, (group, text, targets, gold) in enumerate(cases()):
        if len(targets) == 2:
            yield i, group, text, targets, gold
    for j, (a, b) in enumerate((("alpha", "beta"), ("beta", "alpha"))):
        for k, (phrase, label) in enumerate(((f"No {a} or {b} is seen", NEG),
                                             (f"Both {a} and {b} are present", POS))):
            yield 42 + j*2 + k, "shared", f"Final assessment: {phrase}.", [b, a], {
                name: (label, phrase) for name in (a, b)}


def requests_for(targets, arm):
    return [targets] if arm == "joint" else [[name] for name in targets]


def settings():
    schemas = {",".join(names): response_schema(names) for _, _, _, targets, _ in batch()
               for arm in ARMS for names in requests_for(targets, arm)}
    return dict(model=MODEL, prompt=PROMPT, generation=GENERATION, schemas=schemas)


def run():
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    root = Path(mkdtemp(prefix="gb10-split-", dir="work"))
    print(root, flush=True)
    config = settings()
    (root / "settings.json").write_text(json.dumps(config, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, group, text, targets, _ in batch():
            for arm in (ARMS if i % 2 == 0 else reversed(ARMS)):
                for names in requests_for(targets, arm):
                    fmt = config["schemas"][",".join(names)]
                    result = by_id(config, text, names, heading_offsets, response_format=fmt)
                    print(json.dumps(dict(index=i, group=group, arm=arm, targets=names, **result)),
                          file=out, flush=True)
                    if result["attempts"][-1].get("error") == "HTTPError":
                        raise RuntimeError("HTTPError")


if __name__ == "__main__":
    run()
