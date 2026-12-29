"""Replay the hybrid route before comparing candidates to synthetic labels and spans."""
from collections import Counter
import json
from math import isfinite
from pathlib import Path
import sys

from openpyxl import Workbook

from core import sections
from gb10_headers import heading_offsets
from gb10_schema_report import replay
from gb10_stress import checked_batch, settings
from storage import hash_file
from validation_report import sheet


def score(rows, *, batch=None):
    records = {}
    for row in rows:
        key = row["index"], tuple(row["targets"])
        if (type(key[0]) is not int or row["arm"] != "hybrid" or key in records
                or not isfinite(row["seconds"]) or row["seconds"] <= 0):
            raise ValueError("INVALID_REQUEST")
        records[key] = row
    routes, details, counts = [], [], {}
    errors = Counter()
    for i, group, text, targets, gold in (checked_batch() if batch is None else batch):
        def take(names, retry):
            row = records.pop((i, tuple(names)), None)
            if row is None:
                raise ValueError("MISSING_REQUEST")
            for attempt in row["attempts"]:
                if "error" in attempt:
                    errors[attempt["error"]] += 1
            return row, replay(row, group, text, names, retry=retry)

        joint, entries = take(targets, False)
        reason = joint["attempts"][0].get("error")
        fallback = not entries
        calls = 1
        if fallback:
            for name in targets:
                split, result = take([name], True)
                calls += len(split["attempts"])
                entries.update(result)
        review = len(entries) != len(targets)
        labels = located = exact = wrong_label = wrong_span_only = 0
        for name in targets:
            label, phrase = gold[name]
            start = text.index(phrase) if phrase else None
            ref = (start, start + len(phrase)) if phrase else (None, None)
            item = entries.get(name, {})
            span = (item.get("start"), item.get("end"))
            correct = item.get("label") == label
            match = bool(item) and span == ref
            labels += correct
            located += match
            exact += correct and match
            wrong_label += bool(item) and not correct
            wrong_span_only += correct and not match
            status = ("待覆核" if not item else "標籤錯" if not correct else
                      "位置錯" if not match else "全對")
            details.append([i, group, fallback, name, label, item.get("label"), *ref, *span, status, text])
        full = exact == len(targets)
        routes.append([i, group, reason, calls, fallback, review, full, wrong_label, wrong_span_only])
        counts[i] = dict(reports=1, direct_full=full and not fallback, fallback=fallback,
                         recovered=full and fallback, full=full, review=review, labels=labels,
                         located=located, exact=exact, wrong_label=wrong_label,
                         wrong_span_only=wrong_span_only, missing=len(targets)-len(entries),
                         calls=calls, retries=calls-1-2*int(fallback))
    if records:
        raise ValueError("EXTRA_REQUEST")
    totals = {}
    for group in list(dict.fromkeys(r[1] for r in routes)) + ["new", "all"]:
        ids = [i for i, g, *_ in routes if group in (g, "all") or (group == "new" and g != "previous")]
        totals[group] = {key: sum(counts[i][key] for i in ids) for key in counts[ids[0]]}
    return totals, errors, routes, details


def evidence_log(rows):
    reports = {i: text for i, _, text, *_ in checked_batch()}
    for row in rows:
        text = reports[row["index"]]
        clauses = heading_offsets(text)
        for n, attempt in enumerate(row["attempts"], 1):
            raw = attempt.get("raw")
            if not isinstance(raw, list):
                continue
            for item in raw:
                if not isinstance(item, dict):
                    continue
                number = item.get("clause_id")
                source = phrase = None
                if type(number) is int and 1 <= number <= len(clauses):
                    clause = clauses[number-1]
                    phrase = clause["text"]
                    source = next((name for name, a, b in sections(text)
                                   if a <= clause["start"] < clause["end"] <= b), None)
                yield [row["index"], row["group"], len(row["targets"]), n,
                       attempt.get("error"), item.get("finding_id"), item.get("label"),
                       number, source, phrase]


def export(root):
    config, raw, timing = [root / name for name in ("settings.json", "predictions.jsonl", "timing.json")]
    if json.loads(config.read_text()) != settings():
        raise ValueError("SETTINGS_MISMATCH")
    seconds = json.loads(timing.read_text())["seconds"]
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("INVALID_DURATION")
    rows = list(map(json.loads, raw.read_text().splitlines()))
    totals, errors, routes, details = score(rows)
    evidence = list(evidence_log(rows))
    history_ids = sorted({r[0] for r in evidence if r[4] is None and r[8] == "history"})
    rpm = totals["all"]["reports"] * 60 / seconds
    book = Workbook()
    book.remove(book.active)
    sheet(book, "合成比較", ["組別", "份數", "直接全對", "拆分", "拆分全對", "最終全對", "待覆核份",
                         "標籤對", "位置對含空值", "全對欄", "已通過標籤錯", "僅位置錯", "缺欄", "請求", "重試"],
          [18]*15, [[g, *values.values()] for g, values in totals.items()])
    sheet(book, "分流", ["索引", "組別", "拆分原因", "請求", "拆分", "待覆核", "全對", "標籤錯", "僅位置錯"],
          [16, 16, 36] + [16]*6, routes)
    headers = ["索引", "組別", "拆分", "目標", "預期", "預測", "起", "迄", "預測起", "預測迄", "結果", "合成原文"]
    for title, data in (("差異", [r for r in details if r[10] != "全對"]), ("逐欄", details)):
        sheet(book, title, headers, [18]*11 + [95], data)
    sheet(book, "執行", ["項目", "數值"], [38, 24],
          [["客戶端並行上限", settings()["workers"]], ["整批秒數", seconds], ["份／分", rpm],
           *[[key, count] for key, count in errors.items()]])
    confusion = Counter((r[4], r[5] or "MISSING") for r in details)
    labels = ["POSITIVE", "NEGATIVE", "UNCERTAIN", "NOT_MENTIONED"]
    columns = labels + ["MISSING"]
    sheet(book, "標籤混淆", ["預期／預測", *columns], [22]*6,
          [[label, *[confusion[label, col] for col in columns]] for label in labels])
    breakdown = []
    for route, split in (("直接", False), ("拆分後", True)):
        subset = [r for r in details if r[2] == split]
        for status in ("全對", "標籤錯", "位置錯", "待覆核"):
            breakdown.append([route, status, sum(r[10] == status for r in subset)])
    sheet(book, "分流後逐欄結果", ["來源", "結果", "欄數"], [18]*3, breakdown)
    sheet(book, "證據追蹤", ["索引", "組別", "目標數", "嘗試", "請求錯誤", "目標", "原始標籤",
                        "子句", "段落", "引用文字"], [14]*4 + [34, 16, 22, 14, 18, 86], evidence)
    path = root / "comparison.xlsx"
    with path.open("xb") as out:
        book.save(out)
    hashes = {p.name: hash_file(p) for p in (config, raw, timing, path)}
    summary = dict(history_evidence=history_ids, totals=totals, errors=errors, seconds=seconds, rpm=rpm, sha256=hashes,
                   confusion={label: {col: confusion[label, col] for col in columns} for label in labels},
                   fallback=[r[0] for r in routes if r[4]], review=[r[0] for r in routes if r[5]],
                   wrong_label=sorted({r[0] for r in details if r[10] == "標籤錯"}),
                   wrong_span_only=sorted({r[0] for r in details if r[10] == "位置錯"}))
    with (root / "summary.json").open("x") as out:
        json.dump(summary, out, indent=2)
    return summary


if __name__ == "__main__":
    print(export(Path(sys.argv[1])))
