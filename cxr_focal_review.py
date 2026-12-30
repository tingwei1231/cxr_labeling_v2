"""Development-only focal finding review. Never change predictions."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from core import sections
from cxr_location_review import HEADER, LOCATION, BREAK, replay_location
from cxr_review_ablation import metrics
from storage import hash_file

SITE = r" (?:in|over|at) (?:medial )?" + LOCATION
SIZE = r"(?:a )?\d+(?:\.\d+)? ?(?:mm|cm) "
PARTS = {
    "atelectasis": r"(?:(?:plate|plate-like|linear|focal|subsegmental) )?atelectasis",
    "nodule": rf"(?:{SIZE})?(?:pulmonary )?nodules?",
    "mass": rf"(?:{SIZE})?(?:pulmonary |lung )?mass(?: lesion)?",
    "density": r"nodular densit(?:y|ies|y\(ies\))",
}
PATTERNS = {k: re.compile(v + SITE) for k, v in PARTS.items()}
COMPANION = r"(?:consolidation|(?:pulmonary )?infiltration(?:s|\(s\))?)"
PAIR = re.compile(rf"(?:nodules? and {COMPANION}|{COMPANION} and nodules?)" + SITE)
AMBIGUOUS = re.compile(r"consolidation and/or mass with atelectasis" + SITE)
ARMS = ("baseline", "direct", "density", "combined")


def cues(report):
    text = HEADER.sub(lambda m: "\n" + ("history" if m[1] == "indication" else m[1]) + ":",
                      BREAK.sub("\n", report).casefold())
    found = set()
    for section, start, end in sections(text):
        if section in ("history", "comparison"):
            continue
        for part in re.split(r"\.(?!\d)|[;。；\n]", text[start:end]):
            phrase = " ".join(part.split()).replace("field (s)", "field(s)")
            found.update(k for k, pattern in PATTERNS.items() if pattern.fullmatch(phrase))
            if PAIR.fullmatch(phrase):
                found.add("nodule")
            if AMBIGUOUS.fullmatch(phrase):
                found.add("ambiguous")
    return found


def flags(found, raw, arm):
    if arm == "baseline":
        return set()
    result = {k for k in found - {"density", "ambiguous"} if not raw[k]}
    if arm in ("density", "combined") and "density" in found and not raw["nodule"]:
        result.add("nodule")
    if arm == "combined" and "ambiguous" in found:
        result.add("ambiguous")
    return result


def replay_focal(routing, impact, semantic, ablation, previous, folder, location, observe_case=None):
    rows = {a: [] for a in ARMS}
    counts = {a: Counter() for a in ARMS}
    coverage, gains, remaining = Counter(), Counter(), Counter()

    def observe(text, raw, base, errors):
        found = cues(text)
        coverage.update(found)
        observer = observe_case(text, raw, base | flags(found, raw, "combined"), errors) if observe_case else None
        for arm in ARMS:
            rows[arm].append((base | flags(found, raw, arm), errors))

        def inject(key, kind, altered, old):
            for arm in ARMS:
                added = flags(found, altered, arm)
                caught = old or bool(added)
                if observer and arm == "combined":
                    observer(key, kind, altered, caught)
                counts[arm][("caught_" if caught else "missed_") + kind] += 1
                if arm == "combined" and not old:
                    if added:
                        gains[key if key in added else "indirect:" + key] += 1
                    else:
                        remaining[key] += 1
        return inject

    prior = replay_location(routing, impact, semantic, ablation, previous, folder, observe)
    source = location/"summary.json"
    stages = {a: metrics(v) for a, v in rows.items()}
    if (prior != json.loads(source.read_text()) or stages["baseline"] != prior["stages"]["both"]
            or counts["baseline"] != prior["injections"]["both"]):
        raise ValueError("LOCATION_DRIFT")
    summary = dict(location_hash=hash_file(source), coverage=coverage, stages=stages,
                   injections=counts, gained=gains, remaining=remaining)
    return summary


def run(routing, impact, semantic, ablation, previous, folder, location):
    summary = replay_focal(routing, impact, semantic, ablation, previous, folder, location)
    out = Path(mkdtemp(prefix="focal-review-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
