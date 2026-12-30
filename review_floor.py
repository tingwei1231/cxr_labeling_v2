"""Count mandatory referrals on development rows without running inference."""
from collections import Counter
import json
from multiprocessing import get_context
from pathlib import Path
import sys
from tempfile import mkdtemp

from cxr_review_sample import (development, hash_file, normalized_hash, policy,
                               process, save, source_files, summarize)

FIXED = {"history", "uncertain", "missing_report", "candidate:angle-v1", "candidate:nipple-v1"}


def classify(row):
    meta, text = row
    broad = policy(meta["view"], text)
    details = broad - {"language_or_candidate"}
    specific = FIXED.intersection(process(text, None)["reasons"])
    if bool(specific) != ("language_or_candidate" in broad):
        raise ValueError("POLICY_DRIFT")
    return str(meta["source_key"]), normalized_hash(text), broad, tuple(sorted(details | specific))


def report(counts):
    total = sum(counts.values())
    review = total - counts[()]
    hits = Counter()
    for combo, n in counts.items():
        for reason in combo:
            hits[reason] += n
    return dict(rows=total, minimum=review, pending_model=total-review,
                overlap=sum(n for c,n in counts.items() if len(c)>1),
                reasons={k:dict(hits=v, exclusive=counts[(k,)], overlap=v-counts[(k,)])
                         for k,v in sorted(hits.items())},
                combinations={"|".join(c) or "none":n for c,n in counts.items()})


def run(folder):
    root = folder.parent
    plan = json.loads((folder/"plan.json").read_text())
    minimum = json.loads((folder/"minimum.json").read_text())
    if (minimum["plan"] != hash_file(folder/"plan.json") or plan["code"] != source_files()
            or plan["split"] != hash_file(root/"split.json")):
        raise ValueError("PLAN_DRIFT")
    counts = {k:Counter() for k in ("development", "fresh", "prior_review")}
    sample = {"fresh": [], "prior_review": []}
    unseen = plan["selected"].copy()
    with get_context("spawn").Pool(8) as pool:
        for key, digest, broad, combo in pool.imap(classify, development(root), chunksize=256):
            counts["development"][combo] += 1
            if key in plan["selected"]:
                group, expected = unseen.pop(key)
                if digest != expected:
                    raise ValueError("REPORT_DRIFT")
                sample[group].append(broad)
                counts[group][combo] += 1
    if unseen or {k:summarize(v) for k,v in sample.items()} != minimum["minimum"]:
        raise ValueError("MINIMUM_DRIFT")
    result = dict(plan=minimum["plan"], script=hash_file(Path(__file__)),
                  groups={k:report(v) for k,v in counts.items()})
    out = Path(mkdtemp(prefix="review-floor-",dir=root))/"summary.json"
    save(out, result)
    return out


if __name__ == "__main__":
    print(run(Path(sys.argv[1])))
