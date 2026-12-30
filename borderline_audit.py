"""Offline sentence inventory and paired removal of the borderline referral cue."""
from collections import Counter, defaultdict
import json
from multiprocessing import get_context
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

import uncertain_audit as ua
from cxr_normal_stress import eligible
from cxr_pipeline import KEYS
from cxr_review_sample import policy
from cxr_scope_impact import load
from dataset_audit import normalized_hash

EXACT = "borderline cardiomegaly"
FORMS = {EXACT, "borderline heart size", "heart size is borderline",
         "heart size borderline", "borderline enlarged heart size",
         "heart size is borderline enlarged", "borderline enlargement of heart size",
         "borderline enlargement of the heart", "borderline cardiac enlargement"}


def form(text):
    clauses = [" ".join(p.lower().split()) for p in ua.SPLIT.split(ua.BREAK.sub("\n", text))
               if re.search(r"\bborderline\b", p, re.I)]
    if len(clauses) != 1:
        return "multiple_or_unparsed"
    phrase = clauses[0]
    if phrase in FORMS:
        return phrase
    for key in ("cardiomegaly_word", "heart_size_word", "silhouette_word"):
        if ua.TEMPLATES[key].search(phrase):
            return "other_" + key
    return "other"


def candidate(text):
    hits = list(ua.contexts(text))
    return (form(text) == EXACT and len(hits) == 1 and hits[0][0] == "borderline"
            and hits[0][1] in ("unknown", "findings", "impression"))


def still_review(text, rec, reasons):
    if not candidate(text) or reasons != {"language_or_candidate"}:
        return bool(reasons)
    keep = [r for r in rec["reasons"] if r != "uncertain"]
    return bool(keep) and not eligible(dict(rec, reasons=keep), {"pipeline:"+r for r in keep})


def paired(answers, records):
    totals, matrix, errors = Counter(), Counter(), Counter()
    distinct = set()
    for (_, ref), rec in zip(answers, records, strict=True):
        text, raw = ref["report"], rec["raw"]
        reasons = policy(ref["view"], text, raw)
        after = still_review(text, rec, reasons)
        totals["before"] += bool(reasons)
        totals["after"] += after
        if not any(t == "borderline" for t, _, _ in ua.contexts(text)):
            continue
        totals["borderline"] += 1
        if form(text) != EXACT:
            continue
        distinct.add(normalized_hash(text))
        totals["exact"] += 1
        y, pred = ref["cardiomegaly"], raw["cardiomegaly"]
        matrix[("TN","FP","FN","TP")[2*y+pred]] += 1
        if reasons and not after:
            totals["released"] += 1
            totals["released_exact_16"] += all(ref[k] == raw[k] for k in KEYS)
            for key in KEYS:
                if ref[key] != raw[key]:
                    errors[key + ("_FP" if raw[key] else "_FN")] += 1
    return dict(totals=totals, unique=len(distinct), cardiomegaly=matrix, released_errors=errors)


def inspect(row):
    text = row[1]
    if not re.search(r"\bborderline\b", text, re.I):
        return None
    hits = list(ua.contexts(text))
    sole = {t for t,_,_ in hits} == {"borderline"}
    exclusive = sole and ua.classify(row)[3] == ("uncertain",)
    return form(text), exclusive, hits, exclusive and candidate(text), normalized_hash(text)


def run(folder, floor, audit, routing):
    root = folder.parent
    if any(p.resolve().parent != root.resolve() for p in (floor, audit, routing)):
        raise ValueError("SPLIT_DRIFT")
    source = audit/"summary.json"
    previous = json.loads(source.read_text())
    prior = json.loads((floor/"summary.json").read_text())
    plan = json.loads((folder/"plan.json").read_text())
    if (previous["script"] != ua.hash_file(Path(ua.__file__))
            or previous["floor"] != ua.hash_file(floor/"summary.json")
            or prior["script"] != ua.hash_file(Path(ua.review_floor.__file__))
            or prior["plan"] != ua.hash_file(folder/"plan.json")
            or plan["code"] != ua.source_files() or plan["split"] != ua.hash_file(root/"split.json")):
        raise ValueError("SOURCE_DRIFT")
    answers, records, _, sources = load(routing)
    paired_result = paired(answers, records)
    all_forms, sole_forms = Counter(), Counter()
    stats = defaultdict(Counter)
    count, unique = 0, set()
    with get_context("spawn").Pool(8) as pool:
        for result in pool.imap(inspect, ua.development(root), chunksize=256):
            if result is None:
                continue
            name, exclusive, hits, target, digest = result
            all_forms[name] += 1
            if exclusive:
                sole_forms[name] += 1
                ua.add(stats, hits)
            if target:
                count += 1
                unique.add(digest)
    groups = previous["groups"]
    if (sum(all_forms.values()) != groups["all"]["triggers"]["borderline"]
            or stats["borderline_only"] != groups["exclusive"]["borderline_only"]
            or sum(sole_forms.values()) != groups["exclusive"]["sole_trigger"]["borderline"]
            or paired_result["totals"]["before"] != 51):
        raise ValueError("BASELINE_DRIFT")
    minimum = prior["groups"]["development"]["minimum"]
    out = Path(mkdtemp(prefix="borderline-audit-", dir=root))/"summary.json"
    ua.save(out, dict(sources=sources, script=ua.hash_file(Path(__file__)), audit=ua.hash_file(source),
                      all_forms=all_forms, exclusive_sole=sole_forms, paired=paired_result,
                      candidate_rows=count, unique_candidate=len(unique), minimum_after=minimum-count))
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
