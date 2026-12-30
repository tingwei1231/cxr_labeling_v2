"""Offline comparison of optional plural markers and a separate spelling variant."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from core import sections
from cxr_focal_review import replay_focal
from cxr_location_review import BREAK, HEADER, CLAUSE
from cxr_review_ablation import metrics
from cxr_scope_patterns import development
from dataset_audit import normalized_hash
from storage import hash_file

ARMS = ("baseline", "plural", "spelling")
TYPO = re.compile(r"\bbialteral\b")
PLURAL = re.compile(r"\b(infiltration|lung|field) *\(s\)")


def variants(report):
    text = HEADER.sub(lambda m: "\n" + ("history" if m[1] == "indication" else m[1]) + ":",
                      BREAK.sub("\n", report).casefold())
    hits = set()
    for section, start, end in sections(text):
        if section in ("history", "comparison"):
            continue
        for part in re.split(r"\.(?!\d)|[;。；\n]", text[start:end]):
            if "infiltrat" not in part:
                continue
            phrase = " ".join(part.split())
            normalized = TYPO.sub("bilateral", PLURAL.sub(r"\1s", phrase))
            if normalized == phrase or CLAUSE.fullmatch(phrase):
                continue
            match = CLAUSE.fullmatch(normalized)
            if match and match["infiltration"] and not match["negative"]:
                hits.add("spelling" if TYPO.search(phrase) else "plural")
    return hits


def trigger(hits, raw, arm):
    return not raw["infiltration"] and (arm in hits or (arm == "spelling" and "plural" in hits))


def inventory(root, known):
    totals = Counter()
    distinct = {a: set() for a in ARMS[1:]}
    for _, text in development(root):
        totals["rows"] += 1
        digest = normalized_hash(text)
        if digest in known:
            totals["reference"] += 1
            continue
        if "infiltrat" not in text.casefold():
            continue
        hits = variants(text)
        if hits:
            group = "plural" if "plural" in hits else "spelling"
            totals[group] += 1
            distinct[group].add(digest)
    if totals["reference"] != json.loads((root/"split.json").read_text())["reference_matches"]:
        raise ValueError("REFERENCE_DRIFT")
    return dict(counts=totals, unique={k: len(v) for k,v in distinct.items()})


def run(routing, impact, semantic, ablation, previous, folder, location, focal):
    rows = {a: [] for a in ARMS}
    faults = {a: Counter() for a in ARMS}
    known = set()

    def observe(text, raw, base, errors):
        known.add(normalized_hash(text))
        hits = variants(text)
        for arm in ARMS:
            rows[arm].append((base or trigger(hits, raw, arm), errors))

        def inject(key, kind, altered, caught):
            for arm in ARMS:
                flag = trigger(hits, altered, arm)
                status = "caught" if caught or flag else "missed"
                counts = faults[arm]
                counts[status + "_" + kind] += 1
                if flag and not caught and key != "infiltration":
                    raise ValueError("INDIRECT_GAIN")
        return inject

    prior = replay_focal(routing, impact, semantic, ablation, previous, folder, location, observe)
    source = focal/"summary.json"
    stages = {a: metrics(v) for a,v in rows.items()}
    if (prior != json.loads(source.read_text()) or stages["baseline"] != prior["stages"]["combined"]
            or faults["baseline"] != prior["injections"]["combined"]):
        raise ValueError("FOCAL_DRIFT")
    summary = dict(focal_hash=hash_file(source), stages=stages, injections=faults,
                   inventory=inventory(impact.parent, known))
    out = Path(mkdtemp(prefix="infiltration-review-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
