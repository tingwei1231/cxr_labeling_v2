"""Replay and score the two synthetic heading variants without changing reference spans."""
from collections import Counter
import json
from pathlib import Path

from openpyxl import Workbook

from gb10_clause_id import resolve
from gb10_headers import ARMS, fixtures
from storage import hash_file
from validation_report import sheet

GROUPS = {"previous": "前次六例", "new": "新增標題", "colon": "正文冒號"}
METHODS = {"original": "原切句", "heading": "行首標題辨識"}


def score(rows):
    batch = list(fixtures())
    records = {}
    for row in rows:
        i, arm = row["index"], row["arm"]
        if (type(i) is not int or not 0 <= i < len(batch) or arm not in ARMS
                or (i, arm) in records):
            raise ValueError("INVALID_PAIR")
        group, text, target, expected, phrase = batch[i]
        splitter = ARMS[arm]
        attempts = row["attempts"]
        if (row["group"] != group or len(attempts) not in (1, 2)
                or (len(attempts) == 2) != ("error" in attempts[0])):
            raise ValueError("INVALID_ATTEMPTS")
        last = attempts[-1]
        label, span = "INVALID", None
        if "error" not in last:
            reply = resolve(last["raw"], text, [target], splitter)
            if reply != last["reply"]:
                raise ValueError("REPLAY_MISMATCH")
            item = reply[0]
            label = item["label"]
            if item["start"] is not None:
                span = (item["start"], item["end"])
        a = text.index(phrase)
        ref = (a, a+len(phrase))
        clauses = splitter(text)
        original = ARMS["original"](text)
        records[i, arm] = dict(group=group, expected=expected, label=label, ref=ref, span=span,
                               changed=clauses != original, representable=any(
                                   (c["start"], c["end"]) == ref for c in clauses),
                               correct=expected == label, located=ref == span,
                               exact=expected == label and ref == span, retries=len(attempts)-1,
                               seconds=row["seconds"])
    if len(records) != len(batch)*2:
        raise ValueError("INCOMPLETE_PAIRS")
    totals = []
    for group in ("all", *GROUPS):
        for arm in ARMS:
            selected = [v for (_, k), v in records.items() if k == arm and group in ("all", v["group"])]
            stats = {key: sum(v[key] for v in selected) for key in
                     ("changed", "representable", "correct", "located", "exact", "retries")}
            totals.append(dict(group=group, arm=arm, n=len(selected), **stats,
                               rpm=round(60*len(selected)/sum(v["seconds"] for v in selected), 2)))
    pairs = Counter(dict(gained=0, lost=0, kept=0, neither=0))
    for i in range(len(batch)):
        old, new = (records[i, k]["exact"] for k in ARMS)
        pairs["kept" if old and new else "lost" if old else "gained" if new else "neither"] += 1
    return totals, records, pairs


def export(root):
    raw = root / "predictions.jsonl"
    totals, records, pairs = score(map(json.loads, raw.read_text().splitlines()))
    book = Workbook()
    book.remove(book.active)
    sheet(book, "標題辨識比較", ["組別", "方法", "份數", "切句改變", "正解可表示", "標籤正確",
                            "位置正確", "兩者正確", "重試", "份／分"], [18]*10,
          [[GROUPS.get(r["group"], "全部"), METHODS[r["arm"]], *list(r.values())[2:]] for r in totals])
    batch = list(fixtures())
    sheet(book, "逐份核對", ["序號", "組別", "方法", "合成原文", "預期", "候選", "正解位置", "還原位置"],
          [12, 17, 20, 76, 22, 22, 18, 18],
          [[i+1, GROUPS[r["group"]], METHODS[arm], batch[i][1], r["expected"], r["label"],
            str(r["ref"]), str(r["span"] or "—")] for (i, arm), r in sorted(records.items())])
    sheet(book, "配對與限制", ["項目", "份數或說明"], [28, 90], [
        ["僅行首標題辨識正確", pairs["gained"]], ["僅原切句正確", pairs["lost"]],
        ["兩者均正確", pairs["kept"]], ["兩者均未全對", pairs["neither"]],
        ["範圍", "僅測合成報告候選。六份舊例為前次未全對的案例，與新增案例分開列示。"],
        ["判定", "標籤和原文字元位置均須相符。起點含、終點不含。正解可表示僅指有該完整子句。"],
        ["限制", "僅處理特定行首標題，無法排除外觀相同的正文。不是臨床驗證。"],
        ["預測 SHA-256", hash_file(raw)]])
    with (root / "comparison.xlsx").open("xb") as out:
        book.save(out)
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, pairs=pairs, sha256={p.name:hash_file(p) for p in
                  (raw, root / "settings.json", root / "comparison.xlsx")}), out, indent=2)
    return totals, pairs


if __name__ == "__main__":
    import sys
    totals, pairs = export(Path(sys.argv[1]))
    for r in totals:
        print(*r.values())
    print(pairs)
