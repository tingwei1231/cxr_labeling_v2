"""Paired, synthetic-only replay of one historical_quote retry per arm."""
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import sys

from cxr_benchmark import HISTORY, historical_quote, local, rejection_reason, reports

# Deliberately narrow: never extend a mask into unpunctuated free text.
PAST = {
    "tuberculosis": re.compile(r"\bh/o pulmonary tb(?:, completed treatment)?(?=[.;]|$)", re.I),
    "pneumonia": re.compile(r"\bhistory of pneumonia last month(?=[.;]|$)", re.I),
}


@dataclass(frozen=True)
class Case:
    name: str
    key: str
    text: str
    evidence: str = ""
    cue: str = ""


def cases():
    data = reports()
    tb, pn = "tuberculosis", "pneumonia"
    current = "pulmonary tb with cavitation at right perihilar region."
    return [
        Case("row-294", tb, data[292], current),
        Case("row-4", tb, data[2]),
        Case("row-156", pn, data[154]),
        Case("tb-negative", tb, "H/O pulmonary TB. No active pulmonary TB.", "No active pulmonary TB", "absent"),
        Case("tb-possible", tb, "Possible pulmonary TB. H/O pulmonary TB.", "Possible pulmonary TB", "possible"),
        Case("pn-present", pn, "History of pneumonia last month. Pneumonia is present.",
             "Pneumonia is present", "present"),
        Case("pn-negative", pn, "No pneumonia. History of pneumonia last month.", "No pneumonia", "absent"),
        Case("pn-possible", pn, "History of pneumonia last month; possible pneumonia.",
             "possible pneumonia", "possible"),
    ]


def history_span(case):
    matches = list(PAST[case.key].finditer(case.text))
    if len(matches) != 1:
        raise ValueError(f"{case.name}: expected one bounded history fragment")
    return matches[0].span()


def masked(case):
    start, end = history_span(case)
    view = case.text[:start] + " " * (end - start) + case.text[end:]
    if case.evidence and view.count(case.evidence) != 1:
        raise ValueError(f"{case.name}: check current evidence")
    return view


def rejection_detail(case, view, start, end):
    """Only offsets and booleans. Keep rejected spans out of candidate fields."""
    quote = case.text[start:end]
    hidden = view[start:end] != quote
    historical = historical_quote(case.text, quote)
    if not hidden and not historical:
        return None
    mask = history_span(case) if view != case.text else None
    overlap = max(0, min(end, mask[1]) - max(start, mask[0])) if mask else 0
    if hidden:
        reason = "inside_mask" if overlap == len(quote) else "crosses_mask"
    elif HISTORY.search(quote):
        reason = "history_in_quote"
    elif re.match(r"\s*[.;!?\n]", quote):
        reason = "history_before_boundary"
    else:
        reason = "history_in_prefix"
    return dict(outcome=reason, diagnostic=dict(
        quote_span=[start, end], mask_span=list(mask) if mask else None,
        overlap_chars=overlap, visible=not hidden, history_match=historical))


def validate_quote(case, view, reply):
    reason = rejection_reason(case.text, reply, case.key) if isinstance(reply, dict) else "invalid_response"
    if reason:
        return dict(outcome=reason)
    value = reply[case.key]
    if not value:
        return dict(outcome="empty")
    cue, _, quote = value.partition("|")
    start = case.text.index(quote)
    end = start + len(quote)
    rejection = rejection_detail(case, view, start, end)
    audit = {}
    if rejection:
        info = rejection["diagnostic"]
        # Only the period left immediately after a verified mask can be removed.
        boundary = re.match(r"\.[ \t]+(?=[A-Za-z])", quote)
        if (rejection["outcome"] != "history_before_boundary" or not boundary
                or not info["mask_span"] or info["mask_span"][1] != start
                or info["overlap_chars"] or not info["visible"]):
            return rejection
        start += boundary.end()
        quote = quote[boundary.end():]
        audit = dict(original_span=info["quote_span"], normalized_span=[start, end],
                     mask_span=info["mask_span"])
        reason = rejection_reason(case.text, {case.key: cue + "|" + quote}, case.key)
        if reason:
            return dict(outcome=reason, normalization=audit)
        rejection = rejection_detail(case, view, start, end)
        if rejection:
            return dict(rejection, normalization=audit)
    result = dict(cue=cue, span=[start, end])
    if audit:
        result["normalization"] = audit
    return dict(result, outcome="quoted")


def evaluate(case, view, reply):
    result = validate_quote(case, view, reply)
    if result["outcome"] == "empty":
        return dict(outcome="missed" if case.evidence else "history_only_empty")
    if result["outcome"] != "quoted":
        return result
    start, end = result["span"]
    cue = result["cue"]
    quote = case.text[start:end]
    if not case.evidence:
        return dict(result, outcome="unexpected_candidate")
    left = case.text.index(case.evidence)
    right = left + len(case.evidence)
    if not (left <= start and end <= right + int(case.text[right:right+1] == ".")):
        return dict(result, outcome="outside_evidence")
    if case.cue and cue != case.cue:
        return dict(result, outcome="cue_mismatch")
    # No physician label for row 294. Score only the specified evidence text.
    if case.evidence.rstrip(".") not in quote:
        return dict(result, outcome="partial_evidence")
    return dict(result, outcome="evidence_match")


def pilot(root, send=local):
    inputs = [(case, masked(case)) for case in cases()]
    counts = {"full": Counter(), "masked": Counter()}
    details = []
    for index, (case, view) in enumerate(inputs):
        row = dict(case=case.name, finding=case.key, decision_status="NEEDS_REVIEW")
        arms = [("full", case.text), ("masked", view)]
        for arm, report in (arms[::-1] if index % 2 else arms):
            try:
                reply = send(report, [case.key], feedback={case.key: "historical_quote"})
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                result = dict(outcome="request_error", error=type(exc).__name__)
            else:
                result = evaluate(case, report, reply)
            row[arm] = result
            counts[arm][result["outcome"]] += 1
        details.append(row)
        print(row, flush=True)
    output = dict(counts=counts, cases=details)
    (root / "mask-pilot.json").write_text(json.dumps(output, indent=2) + "\n")
    print(counts)
    if any(c["request_error"] for c in counts.values()):
        raise RuntimeError("Incomplete pilot, inspect mask-pilot.json")


if __name__ == "__main__":
    pilot(Path(sys.argv[1]))
