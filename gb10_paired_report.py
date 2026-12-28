"""Post-inference scoring of complete paired synthetic batches only."""
from collections import Counter
import json
import math
from pathlib import Path
from statistics import median

from openpyxl import Workbook

from gb10_paired import GROUPS, cases
from storage import hash_file
from validation_report import sheet

ARMS = ("baseline", "offsets")
METRICS = ("reports", "fields", "valid", "labels", "spans", "both", "exact_reports",
           "requests", "retries", "seconds", "median_s", "reports_per_min")
HEADERS = ["報告數", "欄數", "有效回覆", "標籤正確", "位置正確", "兩者正確", "整份正確",
           "請求", "重試", "總秒數", "中位秒數", "份／分"]
GROUP_NAMES = dict(zip(("all", *GROUPS), ("全部", "陽性", "陰性", "不確定", "多病徵", "長報告")))


def score(rows):
    fixtures = list(cases())
    records = {}
    for row in rows:
        i, arm = row["index"], row["enhanced"]
        if (type(i) is not int or not 0 <= i < len(fixtures) or type(arm) is not bool
                or (i, arm) in records):
            raise ValueError("INVALID_PAIR")
        group, text, gold = fixtures[i]
        attempts = row["attempts"]
        if (row["group"] != group or len(attempts) not in (1, 2)
                or (len(attempts) == 2) != ("error" in attempts[0])
                or not math.isfinite(row["seconds"]) or row["seconds"] <= 0):
            raise ValueError("INVALID_RESULT")
        last = attempts[-1]
        valid = "error" not in last
        entries = {x["finding_id"]: x for x in last["reply"]} if valid else {}
        if valid and (entries.keys() != gold.keys() or len(last["reply"]) != len(gold)):
            raise ValueError("INVALID_TARGETS")
        labels = spans = both = 0
        for key, (label, phrase) in gold.items():
            item = entries.get(key, {})
            start = text.index(phrase)
            correct = item.get("label") == label
            located = (item.get("start"), item.get("end")) == (start, start + len(phrase))
            labels += correct
            spans += located
            both += correct and located
        records[i, arm] = dict(group=group, reports=1, fields=len(gold), valid=int(valid),
                               labels=labels, spans=spans, both=both, exact_reports=int(both == len(gold)),
                               requests=len(attempts), retries=len(attempts)-1, seconds=row["seconds"],
                               error=last.get("error", ""))
    if len(records) != 2 * len(fixtures):
        raise ValueError("INCOMPLETE_PAIRS")
    totals = {}
    for group in GROUP_NAMES:
        totals[group] = {}
        for arm, name in enumerate(ARMS):
            selected = [r for (_, a), r in records.items() if a == arm and group in ("all", r["group"])]
            stats = {key: sum(r[key] for r in selected) for key in METRICS[:-2]}
            stats["median_s"] = median(r["seconds"] for r in selected)
            stats["reports_per_min"] = 60 * len(selected) / stats["seconds"]
            stats["errors"] = dict(Counter(r["error"] for r in selected if r["error"]))
            totals[group][name] = stats
    pairs = Counter((records[i, False]["exact_reports"], records[i, True]["exact_reports"])
                    for i in range(len(fixtures)))
    return dict(totals=totals, gained=pairs[0, 1], lost=pairs[1, 0],
                both_correct=pairs[1, 1], neither=pairs[0, 0]), records


def export(root):
    raw = root / "predictions.jsonl"
    summary, records = score(json.loads(line) for line in raw.read_text().splitlines())
    summary["sha256"] = {p.name: hash_file(p) for p in (raw, root / "settings.json")}
    book = Workbook()
    book.remove(book.active)
    rows = []
    for key, groups in summary["totals"].items():
        for name, stats in groups.items():
            rows.append([GROUP_NAMES[key], name, *[round(stats[k], 3) for k in METRICS]])
    sheet(book, "合成配對結果", ["組別", "設定", *HEADERS], [15, 17] + [16]*len(METRICS), rows)
    sheet(book, "判讀說明", ["項目", "說明或報告數"], [26, 95], [
        ["用途", "100 份合成報告，每份兩種設定。僅測模型介面，未評估臨床效能。"],
        ["設定", "baseline 為原始設定。offsets 同時增加子句位置與提示指令。"],
        ["有效回覆", "含重試後通過格式檢查的報告。無效回覆所有欄均計錯。"],
        ["正確欄位", "標籤與位置各以全部欄位為分母。兩者同時正確才計入兩者正確。"],
        ["整份正確", "每一欄均同時符合標籤及起訖位置。以下四項以整份報告配對。"],
        ["僅 offsets 正確", summary["gained"]], ["僅 baseline 正確", summary["lost"]],
        ["兩者均正確", summary["both_correct"]], ["兩者均未全對", summary["neither"]],
        ["時間", "單一並行，包括重試及回覆檢查，未扣除首筆延遲。"],
        ["預測 SHA-256", summary["sha256"][raw.name]]])
    sheet(book, "逐份結果", ["序號", "組別", "設定", "欄數", "標籤正確", "位置正確", "兩者正確",
                              "請求", "秒數", "最終錯誤"], [12, 15, 16, 10, 16, 16, 16, 12, 12, 35],
          [[i+1, GROUP_NAMES[r["group"]], ARMS[a], r["fields"], r["labels"], r["spans"], r["both"],
            r["requests"], round(r["seconds"], 3), r["error"] or "—"] for (i, a), r in sorted(records.items())])
    with (root / "comparison.xlsx").open("xb") as out:
        book.save(out)
    with (root / "summary.json").open("x") as out:
        json.dump(summary, out, indent=2)
    return summary


if __name__ == "__main__":
    import sys
    print(json.dumps(export(Path(sys.argv[1]))["totals"]["all"]))
