"""Evaluate a frozen gold long table with all gold rows in the denominator."""
import csv
import math
from collections import Counter, defaultdict

from core import LABELS, digest
from storage import hash_file


def ratio(a, b):
    return a / b if b else None


def interval(success, total):
    if total == 0:
        return None
    p, z = success / total, 1.95996398454
    scale = 1 + z * z / total
    center = (p + z * z / (2 * total)) / scale
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total**2)) / scale
    return [max(0, center - half), min(1, center + half)]


CATEGORIES = {"FP": "誤判", "FN": "漏判", "INFERENCE_FAILED": "重試耗盡",
              "MISSING": "缺失", "NEEDS_REVIEW": "待審", "UNRESOLVED": "未決",
              "OTHER": "其他標籤差異", "MATCH": "一致"}


def category(truth, value):
    if value == truth:
        return "MATCH"
    if value in ("MISSING", "INFERENCE_FAILED", "NEEDS_REVIEW", "UNRESOLVED"):
        return value
    if truth == "NEGATIVE" and value == "POSITIVE":
        return "FP"
    if truth == "POSITIVE" and value == "NEGATIVE":
        return "FN"
    return "OTHER"


def prediction(row, physician):
    if row.get("reason_code") == "MODEL_RETRY_EXHAUSTED":
        return "INFERENCE_FAILED"
    value = row["label"] or row["decision_status"]
    return "NEGATIVE" if physician and value == "NOT_MENTIONED" else value


def metrics(counts, *, pooled=False):
    """Binary cells are strict. Rates retain all eligible gold and prediction rows."""
    truth, pred = Counter(), Counter()
    categories = dict.fromkeys(CATEGORIES, 0)
    for (a, b), n in counts.items():
        categories[category(a, b)] += n
        truth[a] += n
        pred[b] += n
    tp = counts["POSITIVE", "POSITIVE"]
    tn = counts["NEGATIVE", "NEGATIVE"]
    pos, neg, called = truth["POSITIVE"], truth["NEGATIVE"], pred["POSITIVE"]
    total = sum(counts.values())
    correct = sum(counts[label, label] for label in LABELS)
    rates = dict(accuracy=(correct, total), precision=(tp, called), recall=(tp, pos),
                 specificity=(tn, neg), uncertainty_recall=(counts["UNCERTAIN", "UNCERTAIN"],
                                                            truth["UNCERTAIN"]))
    result = dict(n=total, correct=correct, categories=categories, TP=tp, TN=tn, FP=counts["NEGATIVE", "POSITIVE"],
                  FN=counts["POSITIVE", "NEGATIVE"], gold_positive=pos, gold_negative=neg,
                  gold_uncertain=truth["UNCERTAIN"], predicted_positive=called,
                  f1=ratio(2*tp, pos + called), missing=pred["MISSING"],
                  unresolved=pred["UNRESOLVED"], needs_review=pred["NEEDS_REVIEW"],
                  inference_failed=pred["INFERENCE_FAILED"],
                  confusion=[dict(gold=a, predicted=b, n=n) for (a, b), n in sorted(counts.items())])
    for name, (success, denominator) in rates.items():
        result[name] = ratio(success, denominator)
        if not pooled:
            result[name + "_ci95"] = interval(success, denominator)
    return result


def evaluate_snapshot(store, job_id, gold_path, *, physician=False, snapshot=None):
    snapshot = snapshot or store.snapshot(job_id)
    job, _, stamp = snapshot
    fingerprint = hash_file(gold_path)
    report = evaluate(store, job_id, gold_path, physician=physician, snapshot=snapshot)
    if hash_file(gold_path) != fingerprint:
        raise ValueError("GOLD_CHANGED_DURING_EVALUATION")
    report["snapshot"] = dict(job_id=job_id, job_status=job["status"], snapshot_at=stamp,
                              job_fingerprint=digest(job["manifest"]), gold_sha256=fingerprint,
                              source="FINAL", incomplete=job["status"] != "COMPLETED")
    return report


def read_gold(gold_path):
    gold = {}
    with open(gold_path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if any((reader.fieldnames or []).count(k) != 1 for k in ("report_id", "finding_id", "label")):
            raise ValueError("INVALID_GOLD_COLUMNS")
        for row in reader:
            key = row["report_id"], row["finding_id"]
            if not all(v and v.strip() for v in key) or key in gold or row["label"] not in LABELS:
                raise ValueError("INVALID_GOLD_ROW")
            gold[key] = row["label"]
    if not gold:
        raise ValueError("EMPTY_GOLD")
    return gold


def evaluate(store, job_id, gold_path, *, physician=False, snapshot=None):
    gold = read_gold(gold_path)
    predicted = {}
    extra = 0
    results = store.results(job_id) if snapshot is None else store.results(job_id, snapshot)
    for row in results:
        key = row["report_id"], row["finding_id"]
        if key not in gold:
            extra += 1
            continue
        if key in predicted:
            raise ValueError("DUPLICATE_PREDICTION")
        predicted[key] = prediction(row, physician)
    matrices = defaultdict(Counter)
    widths = Counter()
    incorrect = set()
    for (report, finding), label in gold.items():
        value = predicted.get((report, finding), "MISSING")
        matrices[finding][label, value] += 1
        widths[report] += 1
        if label != value:
            incorrect.add(report)
    pooled = Counter()
    for counts in matrices.values():
        pooled.update(counts)
    overall = metrics(pooled, pooled=True)
    output = {name: metrics(counts) for name, counts in sorted(matrices.items())}
    defined = [row["f1"] for row in output.values() if row["f1"] is not None]
    reports = len(widths)
    exact = reports - len(incorrect)
    return dict(matched_rows=len(predicted), gold_rows=len(gold), missing_rows=overall["missing"], extra_rows=extra,
                physician=physician, reports=reports, exact_reports=exact,
                partial_gold_reports=sum(n < len(output) for n in widths.values()),
                exact_match=ratio(exact, reports), exact_match_ci95=interval(exact, reports),
                micro_f1=overall["f1"], macro_f1=ratio(sum(defined), len(defined)),
                macro_findings=len(defined), overall=overall, findings=output)

def comparisons(store, snapshot, report, gold_path, finding):
    """Yield gold-aligned rows from the same frozen FINAL files as the aggregate."""
    job, _, stamp = snapshot
    meta = report["snapshot"]
    if (job["id"] != meta["job_id"] or digest(job["manifest"]) != meta["job_fingerprint"]
            or stamp != meta["snapshot_at"] or hash_file(gold_path) != meta["gold_sha256"]):
        raise ValueError("EVALUATION_SNAPSHOT_MISMATCH")
    if finding not in report["findings"]:
        raise ValueError("UNKNOWN_EVALUATION_FINDING")
    remaining = {rid: label for (rid, key), label in read_gold(gold_path).items() if key == finding}
    if hash_file(gold_path) != meta["gold_sha256"]:
        raise ValueError("GOLD_CHANGED_DURING_EVALUATION")
    for row in store.results(job["id"], snapshot):
        rid = row["report_id"]
        if row["finding_id"] != finding or rid not in remaining:
            continue
        truth = remaining.pop(rid)
        value = prediction(row, report["physician"])
        yield dict(row, gold=truth, scored=value, category=category(truth, value))
    for rid, truth in remaining.items():
        yield dict(report_id=rid, finding_id=finding, gold=truth, scored="MISSING", category="MISSING")
