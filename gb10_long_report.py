"""Score only a complete three-way synthetic GB10 run."""
import json
import math
from pathlib import Path

from openpyxl import Workbook

from gb10_long import ARMS, prepare, reports
from storage import hash_file
from validation_report import sheet

NAMES = {"full": "全文", "sections": "判讀段落", "clause": "目標子句"}
GROUPS = {"new": "新句型", "regression": "舊陽性回測"}


def score(rows):
    fixtures = list(reports())
    results = {}
    for row in rows:
        i, arm = row["index"], row["arm"]
        if (type(i) is not int or not 0 <= i < len(fixtures) or arm not in ARMS
                or (i, arm) in results):
            raise ValueError("INVALID_PAIR")
        group, text, label, phrase = fixtures[i]
        view, shift, fallback = prepare(text, arm)
        if (group != row["group"] or shift != row["shift"] or fallback != row["fallback"]
                or len(view) != row["chars"] or not math.isfinite(row["seconds"]) or row["seconds"] <= 0):
            raise ValueError("INPUT_MISMATCH")
        attempts = row["attempts"]
        if len(attempts) not in (1, 2) or (len(attempts) == 2) != ("error" in attempts[0]):
            raise ValueError("INVALID_ATTEMPTS")
        last = attempts[-1]
        entry = {} if "error" in last else last["reply"][0]
        if row["label"] != entry.get("label"):
            raise ValueError("LABEL_MISMATCH")
        if row["span"] is not None:
            a, b = row["span"]
            if (not 0 <= a < b <= len(text) or [a, b] != [entry["start"]+shift, entry["end"]+shift]
                    or text[a:b] != view[entry["start"]:entry["end"]]):
                raise ValueError("SPAN_MISMATCH")
        start = text.index(phrase)
        span_ok = row["span"] == [start, start + len(phrase)]
        label_ok = label == row["label"]
        results[i, arm] = dict(group=group, expected=label, predicted=row["label"] or "INVALID",
                               expected_span=[start, start + len(phrase)], span=row["span"],
                               labels=int(label_ok), spans=int(span_ok), exact=int(label_ok and span_ok),
                               positive=int(label == "POSITIVE"), missed=int(label == "POSITIVE" and not label_ok),
                               retries=len(attempts)-1, seconds=row["seconds"], fallback=int(fallback))
    if len(results) != len(fixtures) * len(ARMS):
        raise ValueError("INCOMPLETE_PAIRS")
    summary = {}
    for group in GROUPS:
        summary[group] = {}
        for arm in ARMS:
            subset = [r for (_, key), r in results.items() if key == arm and r["group"] == group]
            stats = {k: sum(r[k] for r in subset) for k in
                     ("labels", "spans", "exact", "positive", "missed", "retries", "seconds", "fallback")}
            stats.update(n=len(subset), rpm=60*len(subset)/stats["seconds"])
            summary[group][arm] = stats
    return summary, results


def export(root):
    raw = root / "predictions.jsonl"
    summary, results = score(json.loads(line) for line in raw.read_text().splitlines())
    book = Workbook()
    book.remove(book.active)
    totals = []
    for group, arms in summary.items():
        for arm, s in arms.items():
            totals.append([GROUPS[group], NAMES[arm], s["n"], s["positive"], s["missed"], s["labels"],
                           s["spans"], s["exact"], s["retries"], s["fallback"], round(s["rpm"], 2)])
    sheet(book, "長報告對照", ["組別", "方法", "份數", "陽性數", "漏判陽性", "標籤正確", "位置正確",
                           "兩者正確", "重試", "回退全文", "份／分"], [19, 18]+[16]*9, totals)
    detail = []
    for (i, arm), r in sorted(results.items()):
        detail.append([i+1, GROUPS[r["group"]], NAMES[arm], r["expected"], r["predicted"],
                       str(r["expected_span"]), str(r["span"] or "—"), r["exact"], round(r["seconds"], 3)])
    sheet(book, "逐份核對", ["序號", "組別", "方法", "預期", "模型回覆", "原文正解", "還原位置",
                         "兩者正確", "秒數"], [12, 18, 18, 21, 26, 20, 20, 17, 12], detail)
    sheet(book, "說明", ["項目", "範圍"], [23, 95], [
        ["樣本", "合成測試限定。新句型共八種，各重複三次。舊陽性七份另列，不用於估計臨床效能。"],
        ["判讀段落", "僅保留唯一 Findings 或 Impression 段落。目標子句額外要求唯一的 Alpha 提及。"],
        ["位置", "以原始報告字元索引計算，起點含、終點不含。標籤與位置皆符合才視為整份正確。"],
        ["速度", "單一並行，含輸入擷取、請求、重試及位置還原。"],
        ["原始紀錄 SHA-256", hash_file(raw)]])
    with (root / "comparison.xlsx").open("xb") as handle:
        book.save(handle)
    with (root / "summary.json").open("x") as handle:
        json.dump(dict(summary=summary, sha256={p.name: hash_file(p) for p in
                       (raw, root / "settings.json", root / "comparison.xlsx")}), handle, indent=2)
    return totals


if __name__ == "__main__":
    import sys
    for row in export(Path(sys.argv[1])):
        print(row)
