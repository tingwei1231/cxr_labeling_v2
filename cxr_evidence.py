"""Offline lexical review of synthetic H candidates. No model or label updates."""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from cxr_benchmark import OUT, reports
from cxr_integrated import LABEL_CUES

# Observed spellings in synthetic CXR reports. Related terms are review hints only.
DIRECT = {
    "atelectasis": r"atelectasis|atelectatic",
    "cardiomegaly": r"cardiomegaly|enlarged heart|enlargement of heart size",
    "consolidation": r"consolidations?",
    "edema": r"edema|oedema",
    "effusion": r"effuss?ions?",
    "emphysema": r"emphysema|emphysematous",
    "fibrosis": r"fibrosis|fibrotic",
    "hernia": r"hiatal hernia",
    "infiltration": r"infiltration|infiltrates?",
    "mass": r"mass|masses",
    "nodule": r"nodules?|nodular",
    "pleural_thickening": r"pleural thickening",
    "pneumonia": r"pneumonia|pneumonic",
    "pneumothorax": r"pneumotho?rax|ptx",
    "tuberculosis": r"tb|tuberculosis",
}
RELATED = {
    "atelectasis": r"collapse|volume loss",
    "cardiomegaly": r"ctr|heart size|heart seems not (?:enlarged|enlaged)",
    "consolidation": r"pneumonic patch|air[- ]space opacity|patchy opacity",
    "edema": r"kerley b lines|pulmonary congestion",
    "effusion": r"cp angles",
    "emphysema": r"hyperinflated|hyperinflation",
    "fibrosis": r"honeycombing",
    "infiltration": r"pneumonic patch|consolidation|air[- ]space opacity|patchy opacity",
    "pleural_thickening": r"pleural cap",
    "pneumonia": r"consolidation|infiltration|infiltrates?",
}
# Do not assume that every mention of a different finding is incompatible.
REVIEW_PAIRS = {"mass": {"nodule"}, "nodule": {"mass"},
                "tuberculosis": {"effusion"}, "pneumonia": {"effusion"}}
MARKERS = {
    "c/w": r"c/w", "r/o": r"r/o", "activity_undetermined": r"activity undetermined",
    "suggestive": r"suggestive of|suspicious for", "possible": r"possible|cannot be excluded",
    "negation": r"no|not|without", "alternative": r"or",
}
PRIORITY = ("possible_mismatch", "unclassified", "related", "direct")


def matches(pattern, text):
    return re.search(r"\b(?:" + pattern + r")\b", text, re.I) is not None


def classify(key, quote):
    named = {k for k, pattern in DIRECT.items() if matches(pattern, quote)}
    if key in named:
        category = "direct"
    elif key in RELATED and matches(RELATED[key], quote):
        category = "related"
    elif named & REVIEW_PAIRS.get(key, set()):
        category = "possible_mismatch"
    else:
        category = "unclassified"
    markers = [k for k, pattern in MARKERS.items() if matches(pattern, quote)]
    return category, sorted(named - {key}), markers


def replay(data, rows, audit):
    if set(rows) != {str(i) for i in range(2, len(data) + 2)}:
        raise ValueError("Report index mismatch")
    result = []
    for i, fields in rows.items():
        text = data[int(i) - 2]
        for key, (label, span, status, reason) in fields.items():
            if not label:
                continue
            entry = audit[i][key]
            start, end = span
            quote = text[start:end]
            if (not 0 <= start < end <= len(text) or text.count(quote) != 1
                    or entry["span"] != span or entry["cue"] != LABEL_CUES[label]):
                raise ValueError(f"Candidate mismatch at {i}/{key}")
            category, other, markers = classify(key, quote)
            result.append(dict(excel_row=int(i), finding=key, label=label, start=start, end=end,
                               category=category, other_terms="|".join(other), markers="|".join(markers),
                               cue_check=entry["check"], decision_status=status, reason_code=reason))
    if len(result) != sum("span" in e for fields in audit.values() for e in fields.values()):
        raise ValueError("Audit count mismatch")
    return sorted(result, key=lambda r: (PRIORITY.index(r["category"]), r["excel_row"], r["finding"]))


def label_variants(data, items):
    groups = defaultdict(list)
    for item in items:
        text = data[item["excel_row"] - 2]
        quote = text[item["start"]:item["end"]].strip().rstrip(".").casefold()
        groups[item["finding"], quote].append(item)
    return [dict(finding=key, rows_by_label={
        label: sorted(r["excel_row"] for r in group if r["label"] == label)
        for label in sorted({r["label"] for r in group})})
        for (key, _), group in groups.items() if len({r["label"] for r in group}) > 1]


def load_candidates(run_id):
    if not re.fullmatch(r"retry-dh-[A-Za-z0-9_-]+", run_id):
        raise ValueError("Expected a local retry-dh run ID")
    root = OUT / run_id
    source = root / "integrated"
    data = reports()
    summary = json.loads((source / "summary.json").read_text())[0]
    if (len(data) != 512 or summary["reports"] != 512 or summary["simulated"]
            or json.loads((root / "excel_rows.json").read_text()) != list(range(2, 514))):
        raise ValueError("Expected a complete 512-report H run")
    items = replay(data, json.loads((source / "1.json").read_text()),
                   json.loads((source / "1-audit.json").read_text()))
    if not items or len(items) != summary["stats"]["quoted"]:
        raise ValueError("Unexpected candidate count")
    return root, data, items


def run(run_id):
    root, data, items = load_candidates(run_id)
    by_key = defaultdict(Counter)
    markers = defaultdict(Counter)
    for item in items:
        by_key[item["finding"]][item["category"]] += 1
        for marker in filter(None, item["markers"].split("|")):
            markers[marker][item["label"]] += 1
    totals = Counter(r["category"] for r in items)
    output = dict(source=run_id, candidates=len(items), totals=totals, findings=by_key, markers=markers)
    output["label_variants"] = label_variants(data, items)
    dest = root / "evidence-i"
    dest.mkdir(exist_ok=True)
    with (dest / "review.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(items[0]))
        writer.writeheader()
        writer.writerows(items)
    (dest / "summary.json").write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    print(dest, totals)


if __name__ == "__main__":
    run(sys.argv[1])
