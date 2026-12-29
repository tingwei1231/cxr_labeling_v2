"""Independent synthetic challenges for a post-validation history evidence guard."""
from hashlib import sha256
import json

from gb10_context import ABS, NEG, POS
from gb10_stress import run_batch, settings, validate_batch


def cases():
    for j, (a, b) in enumerate((("alpha", "beta"), ("beta", "alpha"))):
        for k, (past, current, label) in enumerate((
            (f"Remote episode of {b}", f"{a.title()} is present today", POS),
            (f"Treated previously for {b}", f"No {a} on this exam", NEG),
            (f"Prior study suggested {b}", f"Possible {a} on the current image", "UNCERTAIN"),
            (f"Follow-up after resolution of {b}", f"Today there is no {a}", NEG),
        )):
            i = 130 + 4*j + k
            targets = [a, b] if k % 2 else [b, a]
            header = "Findings" if k < 2 else "Impression"
            body = f"{header}: {current}."
            gold = {a: (label, current), b: (ABS, None)}
            for offset, group, title in ((0, "history", "History"), (8, "variant", "Clinical history"),
                                         (16, "comparison", "Comparison")):
                yield i+offset, group, f"{title}: {past}.\n{body}", targets, gold
            now = f"No {b} is seen today" if k % 2 == 0 else f"{b.title()} is present now"
            yield i+24, "current", f"History: {past}.\n{body} {now}.", targets, {
                a: (label, current), b: (NEG if k % 2 == 0 else POS, now)}


def batch():
    return validate_batch(cases(), 130, 32)


def config():
    inputs = [(i, text, targets) for i, _, text, targets, _ in batch()]
    return dict(settings(), input_sha256=sha256(json.dumps(inputs).encode()).hexdigest())


if __name__ == "__main__":
    run_batch(batch(), "gb10-history-", config())
