"""Descriptive contrasts only. Physician labels never enter development matching."""
from collections import Counter, defaultdict
import json
from multiprocessing import get_context
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

import borderline_audit as ba
from cxr_evidence_review import evidence
from cxr_exam_scope import projection
from cxr_location_review import located
from cxr_normal import cues
from cxr_pipeline import KEYS
from dataset_audit import normalized_hash
from storage import hash_file

KEY = "cardiomegaly"
OTHER = tuple(k for k in KEYS if k != KEY)
CONTEXT = {
    "other_cardiac": r"\b(?:heart|cardiac|cardiomegaly|cardiothoracic|ctr)\b",
    "position": r"\b(?:portable|supine|erect|magnification)\b",
    "temporal": r"\b(?:prior|previous|unchanged|stable|compared|interval)\b",
    "angle": r"\b(?:costophrenic|cp) angles?\b",
    "tortuosity": r"\btortuosity\b",
    "degenerative": r"\bdegenerative\b",
}


def features(view, text):
    remaining = re.sub(r"\bborderline\s+cardiomegaly\b", "", text, flags=re.I)
    result = {"view_"+projection(view)}
    result.update(k for k,p in CONTEXT.items() if re.search(p, remaining, re.I))
    result.update("cue_"+c for c in cues(text))
    if 1 in located(text)["consolidation"]:
        result.add("located_consolidation")
    if evidence(text)["effusion"] == "POSITIVE":
        result.add("explicit_effusion")
    return result


def profile(row):
    return tuple(row[k] for k in OTHER)


def paired(answers, records):
    cases = []
    for (_, ref), rec in zip(answers, records, strict=True):
        text = ref["report"]
        if ba.form(text) != ba.EXACT:
            continue
        reasons = ba.policy(ref["view"], text, rec["raw"])
        cases.append((ref, rec["raw"], features(ref["view"],text),
                      ba.still_review(text, rec, reasons)))
    negatives = [c for c in cases if not c[0][KEY]]
    if len(negatives) != 1:
        raise ValueError("EXPECTED_SINGLE_NEGATIVE")
    ref0, raw0, flags0, kept = negatives[0]
    if kept or not raw0[KEY]:
        raise ValueError("COUNTEREXAMPLE_DRIFT")
    groups = defaultdict(Counter)
    matches = []
    for ref, raw, flags, review in cases:
        group = "positive" if ref[KEY] else "negative"
        counts = groups[group]
        counts["reports"] += 1
        counts.update(flags)
        counts.update("reference_"+k for k in OTHER if ref[k])
        counts["other_fields_agree"] += profile(ref) == profile(raw)
        if ref[KEY] and projection(ref["view"]) == projection(ref0["view"]):
            if profile(raw) == profile(raw0):
                counts["same_model_profile"] += 1
            if profile(ref) == profile(ref0):
                matches.append(dict(shared=sorted(flags & flags0), negative_only=sorted(flags0-flags),
                                    positive_only=sorted(flags-flags0), still_review=review,
                                    model_differences=[k for k in KEYS if raw[k]!=raw0[k]]))
    return dict(groups=groups, same_view_and_other_labels=matches)


def inspect(row):
    meta, text = row
    if "borderline" not in text.lower() or ba.form(text) != ba.EXACT:
        return None
    exclusive = ba.candidate(text) and ba.ua.classify(row)[3] == ("uncertain",)
    flags = features(meta["view"], text)
    return normalized_hash(text), exclusive, flags


def inventory(root, known):
    counts = defaultdict(Counter)
    unique = defaultdict(set)
    with get_context("spawn").Pool(8) as pool:
        for item in pool.imap(inspect, ba.ua.development(root), chunksize=256):
            if item is None:
                continue
            digest, exclusive, flags = item
            for group, include in (("all",True), ("exclusive",exclusive),
                                   ("outside_reference",exclusive and digest not in known)):
                if not include:
                    continue
                counts[group]["reports"] += 1
                counts[group].update(flags)
                if {"view_AP","located_consolidation","explicit_effusion"} <= flags:
                    counts[group]["joint"] += 1
                    unique[group].add(digest)
    return {k:dict(v, unique_joint=len(unique[k])) for k,v in counts.items()}


def run(routing, prior):
    root = routing.parent
    source = prior/"summary.json"
    previous = json.loads(source.read_text())
    answers, records, _, sources = ba.load(routing)
    if (prior.resolve().parent != root.resolve() or sources != previous["sources"]
            or previous["script"] != hash_file(Path(ba.__file__))
            or ba.paired(answers, records) != previous["paired"]):
        raise ValueError("PAIRED_DRIFT")
    contrasts = paired(answers, records)
    stats = inventory(root, {normalized_hash(ref["report"]) for _,ref in answers})
    if (stats["all"]["reports"] != previous["all_forms"][ba.EXACT]
            or stats["exclusive"]["reports"] != previous["candidate_rows"]):
        raise ValueError("INVENTORY_DRIFT")
    out = Path(mkdtemp(prefix="borderline-contrast-", dir=root))/"summary.json"
    ba.ua.save(out, dict(source=hash_file(source), script=hash_file(Path(__file__)),
                         contrasts=contrasts, development=stats))
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
