"""Leave one observed review reason out on the frozen development cases."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from cxr_semantic_review import hash_file, replay


def metrics(rows):
    remaining = [errors for reasons, errors in rows if not reasons]
    counts = Counter(kind for errors in remaining for kind in errors.values())
    return dict(review=len(rows)-len(remaining), remaining=len(remaining),
                wrong_reports=sum(map(bool, remaining)), FP=counts["FP"], FN=counts["FN"],
                reviewed_exact=sum(bool(r) and not e for r, e in rows))


def ablate(rows):
    full = metrics(rows)
    rules = {}
    for key in sorted(set().union(*(r for r, _ in rows))):
        hits = sum(key in r for r, _ in rows)
        after = metrics([(r - {key}, e) for r, e in rows])
        unique = full["review"] - after["review"]
        exact = full["reviewed_exact"] - after["reviewed_exact"]
        rules[key] = dict(hits=hits, overlap=hits-unique, unique=unique,
                          unique_exact=exact, unique_wrong=unique-exact, without=after)
    return rules


def reconstruct(routing, impact, semantic):
    if semantic.resolve().parent != impact.resolve().parent:
        raise ValueError("SPLIT_MISMATCH")
    answers, records, sources, prior, flags, policies = replay(impact, routing)
    saved = json.loads((semantic/"summary.json").read_text())
    if (saved["impact_hash"] != hash_file(impact/"summary.json")
            or saved["sources"] != sources or saved["policies"] != policies):
        raise ValueError("SEMANTIC_DRIFT")
    stages = {k: [] for k in ("baseline", "combined", "both_rules")}
    for rec, d, cues in zip(records, prior["decisions"], flags, strict=True):
        reasons = {"pipeline:" + s for s in rec["reasons"]}
        stages["baseline"].append((reasons, d["errors"]))
        if d["scope_review"]:
            reasons = reasons | {"scope:" + d["route"] + ":" + d["reason"]}
        stages["combined"].append((reasons, d["errors"]))
        reasons = reasons | {"semantic:" + s for s in cues & {"lung_review", "apical_review"}}
        stages["both_rules"].append((reasons, d["errors"]))
    totals = {k: metrics(rows) for k, rows in stages.items()}
    for key, count in zip(stages, (76, 80, 82), strict=True):
        ref = prior["policies"]["baseline"] if key == "baseline" else policies[key]
        if totals[key]["review"] != count or any(
                ref[k] != v for k, v in totals[key].items() if k != "reviewed_exact"):
            raise ValueError("STAGE_DRIFT")
    result = dict(sources=sources, semantic_hash=hash_file(semantic/"summary.json"),
                  raw=prior["raw"], stages=totals, rules=ablate(stages["both_rules"]))
    return result, answers, records, stages["both_rules"]


def run(routing, impact, semantic):
    result = reconstruct(routing, impact, semantic)[0]
    out = Path(mkdtemp(prefix="review-ablation-", dir=impact.parent))/"summary.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
