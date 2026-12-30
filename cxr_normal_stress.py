"""Offline agreement audit and one-field fault injection. No production writes."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from cxr_pipeline import KEYS, NORMAL, process, valid
from cxr_review_ablation import reconstruct
from storage import hash_file

TARGET = "pipeline:candidate:normal-v1"


def eligible(rec, reasons):
    raw = rec["raw"]
    if (reasons != {TARGET} or rec["reasons"] != ["candidate:normal-v1"]
            or not valid(raw) or rec["output"] != raw or len(rec["events"]) != 1):
        return False
    event = rec["events"][0]
    return (event["rule"] == "normal-v1" and event["key"] == NORMAL
            and event["proposed"] == raw[NORMAL] == 0 and not event["applied"]
            and bool(event["evidence"]))


def stress(text, raw):
    # Scope and semantic flags depend only on unchanged inputs and were absent.
    for key in KEYS:
        altered = {**raw, key: 1 - raw[key]}
        rec = process(text, altered)
        reasons = {"pipeline:" + r for r in rec["reasons"]}
        yield key, "FP" if altered[key] else "FN", eligible(rec, reasons)


def run(routing, impact, semantic, ablation):
    result, answers, records, rows = reconstruct(routing, impact, semantic)
    source = ablation/"summary.json"
    if json.loads(source.read_text()) != result:
        raise ValueError("ABLATION_DRIFT")
    groups = defaultdict(Counter)
    faults = defaultdict(Counter)
    cues = Counter()
    for (_, ref), rec, (reasons, errors) in zip(answers, records, rows, strict=True):
        if TARGET not in reasons:
            continue
        release = eligible(rec, reasons)
        group = "release" if release else ("conflict" if rec["raw"][NORMAL] else "other_review")
        counts = groups[group]
        counts["reports"] += 1
        counts["wrong_reports"] += bool(errors)
        counts["normal_wrong"] += NORMAL in errors
        counts.update(errors.values())
        if release:
            cues.update(rec["events"][0]["evidence"])
            for key, kind, missed in stress(ref["report"], rec["raw"]):
                faults[key][("missed_" if missed else "caught_") + kind] += 1
    rule = result["rules"][TARGET]
    if groups["release"]["reports"] != rule["unique"] or groups["release"]["wrong_reports"]:
        raise ValueError("RELEASE_COHORT_DRIFT")
    summary = dict(ablation_hash=hash_file(source), groups=groups, release_cues=cues,
                   one_field_injections=faults, totals=sum(faults.values(), Counter()))
    out = Path(mkdtemp(prefix="normal-stress-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
