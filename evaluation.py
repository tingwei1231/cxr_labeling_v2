"""Evaluate a frozen gold long table with all gold rows in the denominator."""
import csv
import math
from collections import Counter, defaultdict

from core import LABELS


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


def evaluate(store, job_id, gold_path, *, physician=False):
    gold = {}
    with open(gold_path, encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["report_id"], row["finding_id"]
            if key in gold or row["label"] not in LABELS:
                raise ValueError("INVALID_GOLD_ROW")
            gold[key] = row["label"]
    if not gold:
        raise ValueError("EMPTY_GOLD")
    predicted = {}
    for row in store.results(job_id):
        key = row["report_id"], row["finding_id"]
        if key in gold:
            if key in predicted:
                raise ValueError("DUPLICATE_PREDICTION")
            predicted[key] = row["label"] or row["decision_status"]
            if physician and predicted[key] == "NOT_MENTIONED":
                predicted[key] = "NEGATIVE"
    matrices = defaultdict(Counter)
    for (report, finding), label in gold.items():
        matrices[finding][label, predicted.get((report, finding), "MISSING")] += 1
    output = {}
    for finding, counts in matrices.items():
        tp = counts["POSITIVE", "POSITIVE"]
        actual_pos = sum(n for (truth, _), n in counts.items() if truth == "POSITIVE")
        predicted_pos = sum(n for (_, pred), n in counts.items() if pred == "POSITIVE")
        actual_neg = sum(n for (truth, _), n in counts.items() if truth == "NEGATIVE")
        tn = counts["NEGATIVE", "NEGATIVE"]
        actual_uncertain = sum(n for (truth, _), n in counts.items() if truth == "UNCERTAIN")
        output[finding] = dict(n=sum(counts.values()), precision=ratio(tp, predicted_pos),
                               recall=ratio(tp, actual_pos), specificity=ratio(tn, actual_neg),
                               recall_ci95=interval(tp, actual_pos), f1=ratio(2 * tp, actual_pos + predicted_pos),
                               uncertainty_recall=ratio(counts["UNCERTAIN", "UNCERTAIN"], actual_uncertain),
                               confusion=[dict(gold=a, predicted=b, n=n) for (a, b), n in sorted(counts.items())])
    defined = [row["f1"] for row in output.values() if row["f1"] is not None]
    return dict(gold_rows=len(gold), missing_rows=len(gold) - len(predicted),
                macro_f1=ratio(sum(defined), len(defined)), findings=output)
