"""100 synthetic reports for the hybrid adapter. Never load external cases."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

from gb10_check import fetch
from gb10_context import ABS, NEG, POS
from gb10_headers import heading_offsets
from gb10_hybrid import cases as previous, config, predict
from gb10_smoke import MODEL

WORKERS = 8
UNC = "UNCERTAIN"


def cases():
    for i, _, text, targets, gold in previous():
        yield i, "previous", text, targets, gold
    for j, (a, b) in enumerate((("alpha", "beta"), ("beta", "alpha"))):
        for k, (label, first) in enumerate((
            (NEG, f"No convincing evidence of {a}"),
            (NEG, f"The current view shows no {a}"),
            (NEG, f"{a.title()} is absent today"),
            (UNC, f"Cannot exclude {a}"),
            (UNC, f"Subtle {a} remains possible"),
            (UNC, f"Equivocal evidence for {a}"),
            (POS, f"Definite {a} is seen"),
            (POS, f"{a.title()} is confirmed today"),
            (POS, f"The image demonstrates {a}"),
            (NEG, f"There is no sign of {a}"),
        )):
            i = 50 + 10*j + k
            targets = [a, b] if k % 2 else [b, a]
            other, second = ((UNC, f"Possible {b}"), (NEG, f"No {b} is evident"),
                             (POS, f"{b.title()} is visible"))[k % 3]
            gold = {a: (label, first), b: (other, second)}
            mixed = f"{first}, whereas {second.lower()}"
            yield i, "contrast", f"Findings: {mixed}.", targets, {a: (label, mixed), b: (other, mixed)}
            history = f"History: Prior {b} and suspected {a}.\nFindings: {first}."
            yield i+20, "history", history, targets, {a: (label, first), b: (ABS, None)}
            text = f"Findings: {first}.\nImpression: {second}."
            yield i+40, "sections", text, targets, gold
            lines = [f"Image {n+1} was acquired with adequate exposure and reviewed for positioning"
                     for n in range(30)]
            lines.insert(3*k, first)
            lines.insert(30-3*k, second)
            yield i+60, "long", "Findings: " + ". ".join(lines) + ".", targets, gold


def checked_batch():
    return validate_batch(cases(), 30, 100)


def validate_batch(rows, start, size):
    batch = sorted(rows)
    if len(batch) != size or len({r[2] for r in batch}) != size or [r[0] for r in batch] != list(range(start, start+size)):
        raise ValueError("INVALID_BATCH")
    for _, _, text, targets, gold in batch:
        clauses = [c["text"] for c in heading_offsets(text)]
        if set(targets) != set(gold) or len(targets) != 2:
            raise ValueError("INVALID_TARGETS")
        for label, phrase in gold.values():
            if (label == ABS) != (phrase is None) or (phrase and clauses.count(phrase) != 1):
                raise ValueError("INVALID_REFERENCE")
    return batch


def settings():
    return dict(config(), arms=["hybrid"], workers=WORKERS)


def infer(cfg, text, targets):
    rows = []
    for row in predict(cfg, text, targets, "hybrid"):
        if row["attempts"][-1].get("error") == "HTTPError":
            raise RuntimeError("HTTPError")
        rows.append(row)
    return rows


def run():
    run_batch(checked_batch(), "gb10-stress-", settings())


def run_batch(batch, prefix, cfg):
    fetch("127.0.0.1", 8000, "/health")
    if MODEL not in [m["id"] for m in json.loads(fetch("127.0.0.1", 8000, "/v1/models"))["data"]]:
        raise ValueError("MODEL_NAME_MISMATCH")
    root = Path(mkdtemp(prefix=prefix, dir="work"))
    print(root, flush=True)
    (root / "settings.json").write_text(json.dumps(cfg, indent=2))
    start = perf_counter()
    with (root / "predictions.jsonl").open("x") as out, ThreadPoolExecutor(WORKERS) as pool:
        jobs = {pool.submit(infer, cfg, text, targets): (i, group)
                for i, group, text, targets, _ in batch}
        try:
            for job in as_completed(jobs):
                i, group = jobs[job]
                for row in job.result():
                    print(json.dumps(dict(index=i, group=group, arm="hybrid", **row)), file=out, flush=True)
        finally:
            for job in jobs:
                job.cancel()
    (root / "timing.json").write_text(json.dumps(dict(seconds=perf_counter()-start)))


if __name__ == "__main__":
    run()
