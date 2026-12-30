"""Additive development-only location cues for two findings."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from core import sections
from cxr_evidence_review import HEADER, evidence, replay_evidence, triggers
from cxr_normal_stress import eligible, stress
from cxr_review_ablation import metrics
from cxr_scope_patterns import BREAK
from storage import hash_file

SIDE = r"(?:left|right|bilateral)"
ZONE = r"(?:upper|middle|lower|perihilar)"
LOCATION = (rf"{SIDE} (?:{ZONE}(?:(?: and |, )(?:{SIDE} )?{ZONE})? )?"
            r"lung(?:s|\(s\))?(?: field(?:s|\(s\))?)?")
FINDING = (r"(?:(?P<infiltration>(?:pulmonary |peribronchial )?infiltrat(?:ions?|es?))"
           r"|(?P<consolidation>(?:patch |patchy |air[ -]space )?consolidation))")
CLAUSE = re.compile(r"(?P<negative>no (?:evidence of )?)?(?:mild |slight |minimal )?"
                    + FINDING + r" (?:in|over) " + LOCATION)
TARGETS = ("infiltration", "consolidation")


def located(report):
    text = HEADER.sub(lambda m: "\n" + ("history" if m[1] == "indication" else m[1]) + ":",
                      BREAK.sub("\n", report).casefold())
    text = re.sub(r"\bbil\.(?=[ \t]+(?:lung|upper|middle|lower|perihilar)\b)", "bilateral", text)
    hits = {key: set() for key in TARGETS}
    for section, start, end in sections(text):
        if section in ("history", "comparison"):
            continue
        for part in re.split(r"[.;。；\n]", text[start:end]):
            match = CLAUSE.fullmatch(" ".join(part.split()))
            if match:
                key = "infiltration" if match["infiltration"] else "consolidation"
                hits[key].add(0 if match["negative"] else 1)
    return hits


def extra(hits, raw):
    return {k for k, values in hits.items() if values - {raw[k]}}


def replay_location(routing, impact, semantic, ablation, previous, folder, observe=None):
    prior, answers, records, rows = replay_evidence(routing, impact, semantic, ablation, previous)
    source = folder/"summary.json"
    if prior != json.loads(source.read_text()):
        raise ValueError("EVIDENCE_DRIFT")
    stages = {arm: [] for arm in ("missing_term", *TARGETS, "both")}
    faults = {arm: Counter() for arm in stages}
    coverage = {k: Counter() for k in TARGETS}
    gained, missed_fn = Counter(), Counter()
    for (_, ref), rec, (reasons, errors) in zip(answers, records, rows, strict=True):
        text, raw = ref["report"], rec["raw"]
        hits, labels = located(text), evidence(text)
        release = eligible(rec, reasons)
        base = (set() if release else reasons) | triggers(labels, raw, "missing_term")
        observer = observe(text, raw, base | extra(hits, raw), errors) if observe else None
        for key, values in hits.items():
            if values:
                coverage[key][labels[key]] += 1
                coverage[key]["conflicts"] += int(key in extra(hits, raw))
        for arm in stages:
            flags = extra(hits, raw)
            stages[arm].append((base | (flags if arm == "both" else flags & {arm}), errors))
        if not release:
            continue
        for key, kind, escaped in stress(text, raw):
            altered = {**raw, key: 1 - raw[key]}
            old = not escaped or bool(triggers(labels, altered, "missing_term"))
            flags = extra(hits, altered)
            if observer:
                observer(key, kind, altered, old or bool(flags))
            for arm in stages:
                caught = old or (bool(flags) if arm == "both" else arm in flags)
                faults[arm][("caught_" if caught else "missed_") + kind] += 1
            if not old and flags:
                gained[key if key in flags else "other_only"] += 1
            if not old and not flags and kind == "FN":
                missed_fn[key] += 1
    totals = {a: metrics(v) for a, v in stages.items()}
    if (totals["missing_term"] != prior["stages"]["missing_term"]
            or faults["missing_term"] != prior["totals"]["missing_term"]):
        raise ValueError("BASELINE_DRIFT")
    summary = dict(evidence_hash=hash_file(source), coverage=coverage, stages=totals,
                   injections=faults, gained=gained, missed_fn=missed_fn)
    return summary


def run(routing, impact, semantic, ablation, previous, folder):
    summary = replay_location(routing, impact, semantic, ablation, previous, folder)
    out = Path(mkdtemp(prefix="location-review-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
