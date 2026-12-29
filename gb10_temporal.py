"""Synthetic-only Comparison time course trial, with a second current finding."""
from hashlib import sha256
import json

from gb10_context import ABS, NEG, POS
from gb10_stress import run_batch, settings, validate_batch


def cases():
    for j, (a, b) in enumerate((("alpha", "beta"), ("beta", "alpha"))):
        groups = (
            ("past", ABS, (f"The earlier film showed {a}", f"Prior examination demonstrated {a}",
                           f"{a.title()} was noted last year", f"Previously documented {a}")),
            ("resolved", NEG, (f"{a.title()} has resolved", f"Previously seen {a} is no longer visible",
                               f"Interval resolution of {a}", f"{a.title()} has cleared since the last study")),
            ("stable", POS, (f"{a.title()} persists unchanged", f"Stable {a} is again seen",
                             f"No interval change in {a}", f"{a.title()} remains visible today")),
            ("new", POS, (f"New {a} is present", f"{a.title()} has developed since the prior study",
                          f"Interval appearance of {a}", f"{a.title()} is now evident")),
        )
        for g, (group, label, phrases) in enumerate(groups):
            for k, phrase in enumerate(phrases):
                other = f"No {b} is seen today" if k % 2 else f"{b.title()} is present today"
                text = f"Comparison: {phrase}.\nFindings: {other}."
                targets = [a, b] if k < 2 else [b, a]
                yield 162 + 8*g + 4*j + k, group, text, targets, {
                    a: (label, None if label == ABS else phrase), b: (NEG if k % 2 else POS, other)}


def batch():
    return validate_batch(cases(), 162, 32)


def config():
    inputs = [(i, text, targets) for i, _, text, targets, _ in batch()]
    return dict(settings(), input_sha256=sha256(json.dumps(inputs).encode()).hexdigest())


if __name__ == "__main__":
    run_batch(batch(), "gb10-temporal-", config())
