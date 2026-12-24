"""Compare F and G on the same masked synthetic replies. No automatic relabeling."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

from cxr_mask_pilot import Case, cases, evaluate, local, masked

TARGETS = {
    "pneumonia": r"pneumonia",
    "tuberculosis": r"(?:active )?(?:pulmonary )?(?:tb|tuberculosis)",
}


def cue_check(key, text, span, cue):
    """Use the complete clause containing the span, never the fixture answer."""
    start, end = span
    while end > start and text[end-1] in ".;!? \t\n":
        end -= 1
    if start >= end:
        return "unclassified"
    left = re.split(r"[.;!?\n]", text[:start])[-1]
    right = re.split(r"[.;!?\n]", text[end:])[0]
    clause = " ".join((left + text[start:end] + right).lower().split())
    target = TARGETS[key]
    if not re.search(rf"\b{target}\b", text[start:end], re.I):
        return "unclassified"
    patterns = {
        "possible": rf"possible {target}|{target} (?:cannot be|can not be|is not) excluded",
        "absent": rf"no (?:evidence of )?{target}|{target} is (?:absent|not seen)",
        "present": rf"{target} is present",
    }
    for expected, pattern in patterns.items():
        if re.fullmatch(pattern, clause):
            return "consistent" if cue == expected else "cue_conflict"
    return "unclassified"


def expanded_cases():
    fixtures = cases()
    for name, key, phrase, cue in [
        ("pn-exclude", "pneumonia", "Pneumonia cannot be excluded", "possible"),
        ("tb-exclude", "tuberculosis", "Pulmonary TB is not excluded", "possible"),
        ("pn-no-evidence", "pneumonia", "No evidence of pneumonia", "absent"),
        ("tb-not-seen", "tuberculosis", "Pulmonary TB is not seen", "absent"),
        ("tb-present", "tuberculosis", "Pulmonary TB is present", "present"),
        ("pn-other", "pneumonia", "Pneumonia is present", "present"),
    ]:
        history = "H/O pulmonary TB." if key == "tuberculosis" else "History of pneumonia last month."
        if name == "pn-other":
            history += " No effusion."
        fixtures.append(Case(name, key, f"{history} {phrase}.", phrase, cue))
    return fixtures


def compare_case(case, result):
    check = "no_candidate"
    if "span" in result:
        check = cue_check(case.key, case.text, result["span"], result["cue"])
    return dict(case=case.name, finding=case.key, decision_status="NEEDS_REVIEW",
                masked=result, check=check)


def summarize(rows):
    checks = Counter(row["check"] for row in rows)
    outcomes = Counter(row["masked"]["outcome"] for row in rows)
    metrics = Counter()
    for row in rows:
        outcome = row["masked"]["outcome"]
        flagged = row["check"] == "cue_conflict"
        if outcome == "cue_mismatch":
            metrics["flagged_mismatch" if flagged else "missed_mismatch"] += 1
        elif flagged:
            metrics["other_flags"] += 1
    return dict(outcomes=outcomes, checks=checks, metrics=metrics)


def pilot(root, send=local):
    inputs = [(case, masked(case)) for case in expanded_cases()]
    rows = []
    for case, view in inputs:
        try:
            reply = send(view, [case.key], feedback={case.key: "historical_quote"})
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            result = dict(outcome="request_error", error=type(exc).__name__)
        else:
            result = evaluate(case, view, reply)
        rows.append(compare_case(case, result))
        print(rows[-1], flush=True)
    summary = summarize(rows)
    (root / "cue-pilot.json").write_text(json.dumps(dict(summary=summary, cases=rows), indent=2) + "\n")
    print(summary)
    if summary["outcomes"]["request_error"]:
        raise RuntimeError("Incomplete pilot, inspect cue-pilot.json")


if __name__ == "__main__":
    pilot(Path(sys.argv[1]))
