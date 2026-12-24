"""Local, single-finding XLSX detail export from an evaluation snapshot."""
from collections import Counter
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook

from evaluation import CATEGORIES, comparisons
from review_export import append, tab

DETAIL = ["report_id", "finding_id", "gold", "label", "scored", "category", "candidate_label",
          "decision_status", "reason_code", "source", "rule_ids", "evidence", "rule_version",
          "model_revision", "prompt_version"]


def export_differences(store, snapshot, report, gold_path, finding, target):
    if not finding or finding not in report["findings"]:
        raise ValueError("EXCEL_REQUIRES_FINDING_FILTER")
    if not report["matched_rows"]:
        raise ValueError("NO_MATCHED_RESULTS")
    target = Path(target)
    temporary = target.with_name(f".{uuid4().hex}.xlsx")
    book = Workbook(write_only=True)
    try:
        info = tab(book, "評估快照", ["項目", "值"])
        for name, value in report["snapshot"].items():
            append(info, [name, value])
        append(info, ["明細病徵", finding])
        append(info, ["NOT_MENTIONED 轉為 NEGATIVE", report["physician"]])
        append(info, ["說明", "gold 為標準答案，label 為原始標籤，scored 為實際計分值。候選不代替原始標籤。"])
        append(info, ["範圍", "分布涵蓋所有病徵。明細只列選定病徵的標準答案，證據為原文位置，不含報告全文。"])
        append(info, ["無答案的結果（全任務）", report["extra_rows"]])
        summary = tab(book, "各病徵分布", ["病徵", "答案數", *CATEGORIES.values()])
        for name, m in report["findings"].items():
            append(summary, [name, m["n"], *[m["categories"][c] for c in CATEGORIES]])
        all_rows = tab(book, "逐欄比較", DETAIL)
        sheets = {code: tab(book, f"{code} {title}" if code in ("FP", "FN") else title, DETAIL)
                  for code, title in CATEGORIES.items() if code != "MATCH"}
        counts = Counter()
        for row in comparisons(store, snapshot, report, gold_path, finding):
            values = [row.get(k) for k in DETAIL]
            append(all_rows, values)
            code = row["category"]
            counts[code] += 1
            if code != "MATCH":
                append(sheets[code], values)
        if counts != Counter(report["findings"][finding]["categories"]):
            raise ValueError("EVALUATION_TOTAL_MISMATCH")
        book.save(temporary)
        temporary.replace(target)
    finally:
        for sheet in book:
            if not sheet.closed:
                sheet.close()
        book.close()
        temporary.unlink(missing_ok=True)
