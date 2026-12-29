"""Synthetic paired trial of splitting immediately after joint validation failure."""
import json
from pathlib import Path
from tempfile import mkdtemp

from gb10_check import fetch
from gb10_clause_id import by_id
from gb10_context import NEG
from gb10_headers import heading_offsets
from gb10_smoke import MODEL
from gb10_split import batch, settings

ARMS = ("joint", "split", "hybrid")


def cases():
    yield from batch()
    for j, (a, b) in enumerate((("alpha", "beta"), ("beta", "alpha"))):
        for k, phrase in enumerate((f"No {a} but possible {b}", f"Possible {b} without evidence of {a}")):
            yield 46 + 2*j + k, "mixed", f"Final assessment: {phrase}.", [b, a], {
                a: (NEG, phrase), b: ("UNCERTAIN", phrase)}


def config():
    return dict(settings(), arms=list(ARMS), hybrid_joint_retry=False)


def predict(cfg, text, targets, arm):
    def request(names, retry=True):
        fmt = cfg["schemas"][",".join(names)]
        result = by_id(cfg, text, names, heading_offsets, response_format=fmt, retry=retry)
        return dict(targets=names, **result)

    if arm != "split":
        joint = request(targets, retry=arm != "hybrid")
        yield joint
        if arm == "joint" or "reply" in joint["attempts"][-1]:
            return
    for name in targets:
        yield request([name])


def run():
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    root = Path(mkdtemp(prefix="gb10-hybrid-", dir="work"))
    print(root, flush=True)
    cfg = config()
    (root / "settings.json").write_text(json.dumps(cfg, indent=2))
    with (root / "predictions.jsonl").open("x") as out:
        for i, group, text, targets, _ in cases():
            shift = i % len(ARMS)
            for arm in ARMS[shift:] + ARMS[:shift]:
                for row in predict(cfg, text, targets, arm):
                    print(json.dumps(dict(index=i, group=group, arm=arm, **row)), file=out, flush=True)
                    if row["attempts"][-1].get("error") == "HTTPError":
                        raise RuntimeError("HTTPError")


if __name__ == "__main__":
    run()
