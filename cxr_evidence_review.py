"""Development-only report evidence and paired fault replay."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from core import sections
from cxr_induction import DISEASES
from cxr_normal_stress import eligible, stress
from cxr_review_ablation import reconstruct, metrics
from cxr_scope_patterns import BREAK
from cxr_trial import DIRECT, parse_statement
from storage import hash_file

MENTION = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(DIRECT, key=len, reverse=True))) + r")\b")
HEADER = re.compile(r"\b(?:clinical\s+)?(history|comparison|findings|impression|indication)\s*:")
GUARD = re.compile(r"\b(?:possible|questionable|suspect\w*|cannot|exclude\w*|history|prior|previous\w*|may|likely|resolved|versus|vs)\b|\?")
ARMS = ("baseline", "conflict", "missing_term", "require_support")


def evidence(report):
    text = HEADER.sub(lambda m: "\n" + ("history" if m[1] == "indication" else m[1]) + ":",
                      BREAK.sub("\n", report).casefold())
    labels = {key: set() for key in DISEASES}
    for section, start, end in sections(text):
        if section in ("history", "comparison"):
            continue
        for part in re.split(r"[.;。；\n]", text[start:end]):
            phrase = " ".join(part.split())
            mentions = {DIRECT[m[0]] for m in MENTION.finditer(phrase)}
            parsed = {} if GUARD.search(phrase) else dict(parse_statement(phrase))
            if not parsed and not GUARD.search(phrase):
                # Only accept coordinated clauses when every clause is affirmative.
                items = [parse_statement(s) for s in re.split(r",\s*|\s+and\s+", phrase)]
                if all(items) and all(v == "POSITIVE" for item in items for _, v in item):
                    parsed = dict(pair for item in items for pair in item)
            for key in (mentions | parsed.keys()) & labels.keys():
                labels[key].add(parsed.get(key, "UNCERTAIN"))
    return {key: ("ABSENT" if not values else next(iter(values)) if len(values) == 1
                  else "MIXED") for key, values in labels.items()}


def triggers(labels, raw, arm):
    if arm == "baseline":
        return set()
    return {k for k, v in labels.items() if v == "MIXED"
            or (v == "POSITIVE" and not raw[k]) or (v == "NEGATIVE" and raw[k])
            or (arm == "missing_term" and raw[k] and v == "ABSENT")
            or (arm == "require_support" and raw[k] and v != "POSITIVE")}


def replay_evidence(routing, impact, semantic, ablation, previous):
    result, answers, records, rows = reconstruct(routing, impact, semantic)
    source = ablation/"summary.json"
    saved = json.loads((previous/"summary.json").read_text())
    if result != json.loads(source.read_text()) or saved["ablation_hash"] != hash_file(source):
        raise ValueError("ABLATION_DRIFT")
    fields = {k: Counter() for k in DISEASES}
    strategies = {arm: [] for arm in ARMS}
    attribution = {arm: Counter() for arm in ARMS}
    faults = {arm: {k: Counter() for k in saved["one_field_injections"]} for arm in ARMS}
    for (_, ref), rec, (reasons, errors) in zip(answers, records, rows, strict=True):
        labels = evidence(ref["report"])
        raw = rec["raw"]
        release = eligible(rec, reasons)
        conflicts = triggers(labels, raw, "conflict")
        for key, label in labels.items():
            fields[key][label] += 1
            if key in conflicts:
                fields[key]["flagged"] += 1
                fields[key]["wrong_flagged"] += int(key in errors)
        for arm in ARMS:
            flags = triggers(labels, raw, arm)
            strategies[arm].append(((set() if release else reasons) | flags, errors))
        if release:
            for key, kind, missed in stress(ref["report"], raw):
                altered = {**raw, key: 1 - raw[key]}
                for arm in ARMS:
                    flags = triggers(labels, altered, arm)
                    if missed and flags:
                        attribution[arm]["same_field" if key in flags else "other_only"] += 1
                    status = "missed" if missed and not flags else "caught"
                    faults[arm][key][status + "_" + kind] += 1
    totals = {arm: metrics(values) for arm, values in strategies.items()}
    if (faults["baseline"] != saved["one_field_injections"]
            or totals["baseline"] != result["rules"]["pipeline:candidate:normal-v1"]["without"]):
        raise ValueError("STRESS_DRIFT")
    summary = dict(stress_hash=hash_file(previous/"summary.json"), fields=fields, stages=totals,
                   injections=faults, additional=attribution, totals={a: sum(f.values(), Counter()) for a,f in faults.items()})
    return summary, answers, records, rows


def run(routing, impact, semantic, ablation, previous):
    summary = replay_evidence(routing, impact, semantic, ablation, previous)[0]
    out = Path(mkdtemp(prefix="evidence-review-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
