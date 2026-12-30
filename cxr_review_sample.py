"""Freeze development-only review cohorts and replay the candidate policy locally."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from openpyxl import load_workbook

from cxr_backtest import inputs, model
from cxr_evidence_review import evidence, triggers
from cxr_focal_review import cues, flags
from cxr_infiltration_review import variants, trigger
from cxr_location_review import extra, located
from cxr_normal_stress import eligible
from cxr_pipeline import process, valid
from cxr_scope_patterns import development
from cxr_scope_routing import route
from cxr_semantic_review import signals
from dataset_audit import normalized_hash
from storage import hash_file


def policy(view, text, raw=None):
    reasons = set()
    if route(view, text)["route"] in ("priority", "review"):
        reasons.add("scope")
    if signals(text) & {"lung_review", "apical_review"}:
        reasons.add("semantic")
    focal = cues(text)
    if "ambiguous" in focal:
        reasons.add("ambiguous")
    rec = process(text, raw)
    if any(r in ("history", "uncertain", "missing_report", "candidate:angle-v1",
                 "candidate:nipple-v1") for r in rec["reasons"]):
        reasons.add("language_or_candidate")
    if raw is None:
        return reasons
    if not valid(raw):
        raise ValueError("INVALID_BINARY")
    pipeline = {"pipeline:" + r for r in rec["reasons"]}
    if pipeline and "language_or_candidate" not in reasons and not eligible(rec, pipeline):
        reasons.add("pipeline")
    if triggers(evidence(text), raw, "missing_term"):
        reasons.add("evidence")
    if extra(located(text), raw):
        reasons.add("location")
    if flags(focal, raw, "density"):
        reasons.add("focal")
    if trigger(variants(text), raw, "spelling"):
        reasons.add("infiltration")
    return reasons


def summarize(rows):
    counts = Counter()
    for reasons in rows:
        counts.update(reasons)
    return dict(n=len(rows), review=sum(map(bool, rows)), overlap=sum(len(r)>1 for r in rows),
                reasons=counts)


def source_files():
    base = Path(__file__).resolve().parent
    paths = [*base.glob("cxr_*.py"), *base.glob("configs/cxr*.json"),
             *(base/p for p in ("core.py", "storage.py", "dataset_audit.py"))]
    return {str(p.relative_to(base)): hash_file(p) for p in sorted(paths)}


def exports(root):
    files = [root/"development-review.xlsx"]
    for pattern in ("applicability-*", "scope-content-*", "scope-patterns-*", "semantic-review-*"):
        files.extend(p for p in sorted(root.glob(pattern+"/*.xlsx"))
                     if p.name in ("review.xlsx", "sample.xlsx", "focus.xlsx"))
    groups = [set(), set()]
    for i, path in enumerate(files):
        book = load_workbook(path, read_only=True)
        try:
            sheet = book.worksheets[0]
            if sheet["A1"].value not in ("來源列", "原 Excel 列"):
                raise ValueError("EXPORT_SCHEMA")
            groups[int(i>0)].update(str(int(r[0])) for r in sheet.iter_rows(min_row=2, values_only=True))
        finally:
            book.close()
    return groups, {str(p.relative_to(root)): hash_file(p) for p in files}


def select(root):
    (review, samples), files = exports(root)
    known = {normalized_hash(t) for t in inputs()}
    seen = set()
    candidates = {}
    for meta, text in development(root):
        key = str(meta["source_key"])
        digest = normalized_hash(text)
        if key in samples or key in review:
            seen.add(key)
        if key in samples:
            known.add(digest)
        group = "prior_review" if key in review else "fresh"
        rank = hashlib.sha256(("P1.24.42/"+key).encode()).hexdigest()
        if digest not in candidates:
            candidates[digest] = (group, rank, key)
        else:
            prev, old_rank, old_key = candidates[digest]
            if group == prev:
                candidates[digest] = min(candidates[digest], (group, rank, key))
            elif prev == "fresh":
                candidates[digest] = (group, rank, key)
    if seen != samples | review:
        raise ValueError("EXPORT_ROW_MISMATCH")
    pools = {"fresh": [], "prior_review": []}
    for digest, (group, rank, key) in candidates.items():
        if digest not in known:
            pools[group].append((hashlib.sha256(("P1.24.42/"+digest).encode()).hexdigest(), key, digest))
    selected = {}
    for group, size in (("fresh", 400), ("prior_review", 100)):
        if len(pools[group]) < size:
            raise ValueError("SHORT_POOL")
        for _, key, digest in sorted(pools[group])[:size]:
            selected[key] = [group, digest]
    return dict(selected=selected, exports=files, pools={g:len(v) for g,v in pools.items()},
                split=hash_file(root/"split.json"), code=source_files())


def read_sample(root, plan):
    if plan["split"] != hash_file(root/"split.json") or plan["code"] != source_files():
        raise ValueError("PLAN_DRIFT")
    rows = []
    for meta, text in development(root):
        key = str(meta["source_key"])
        if key in plan["selected"]:
            group, digest = plan["selected"][key]
            if normalized_hash(text) != digest:
                raise ValueError("REPORT_DRIFT")
            rows.append((key, group, meta["view"], text))
    if len(rows) != len(plan["selected"]) or len({r[0] for r in rows}) != len(rows):
        raise ValueError("SAMPLE_DRIFT")
    return rows


def evaluate(rows, predictions):
    groups = {"fresh": [], "prior_review": []}
    for (_, group, view, text), raw in zip(rows, predictions, strict=True):
        groups[group].append(policy(view, text, raw))
    return {g: summarize(v) for g,v in groups.items()}


def save(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)


def freeze(root):
    plan = select(root)
    rows = read_sample(root, plan)
    out = Path(mkdtemp(prefix="review-sample-", dir=root))
    save(out/"plan.json", plan)
    save(out/"minimum.json", dict(plan=hash_file(out/"plan.json"),
                                  minimum=evaluate(rows, [None]*len(rows))))
    return out


def predict(folder, container, mode):
    manifest = folder/"plan.json"
    if hash_file(manifest) != json.loads((folder/"minimum.json").read_text())["plan"]:
        raise ValueError("PLAN_HASH")
    rows = read_sample(folder.parent, json.loads(manifest.read_text()))
    raw = model([r[3] for r in rows], container, mode == "sudo")
    out = Path(mkdtemp(prefix="binary-", dir=folder))
    save(out/"predictions.json", dict(plan=hash_file(manifest), keys=[r[0] for r in rows], binary=raw))
    if len(raw) != len(rows) or not all(map(valid, raw)):
        raise ValueError("INCOMPLETE_BINARY")
    save(out/"summary.json", dict(predictions=hash_file(out/"predictions.json"), groups=evaluate(rows, raw)))
    return out


if __name__ == "__main__":
    if len(sys.argv) == 2:
        print(freeze(Path(sys.argv[1])))
    elif len(sys.argv) == 4 and sys.argv[3] in ("sudo", "docker"):
        print(predict(Path(sys.argv[1]), *sys.argv[2:]))
    else:
        raise SystemExit("Expected split root or sample folder, isolated container ID and mode")
