"""Offline scoring with unchanged P1.24.17 references and separate conflict accounting."""
from collections import Counter
import json
from pathlib import Path

from openpyxl import Workbook

from gb10_clause_id import ARMS, resolve
from gb10_context import cases, GROUPS
from gb10_context_report import NAMES
from inference import clause_offsets
from storage import hash_file
from validation_report import sheet

METHOD = {"offsets": "字元位置", "ids": "子句編號"}


def score(rows):
    batch = list(cases())
    results = {}
    for row in rows:
        i, arm = row["index"], row["arm"]
        if (type(i) is not int or not 0 <= i < len(batch) or arm not in ARMS
                or (i, arm) in results):
            raise ValueError("INVALID_PAIR")
        group, text, targets, gold = batch[i]
        attempts = row["attempts"]
        if (row["group"] != group or len(attempts) not in (1, 2)
                or (len(attempts) == 2) != ("error" in attempts[0])):
            raise ValueError("INVALID_ATTEMPTS")
        last = attempts[-1]
        entries = {}
        if "error" not in last:
            if arm == "ids" and resolve(last["raw"], text, targets) != last["reply"]:
                raise ValueError("REPLAY_MISMATCH")
            entries = {e["finding_id"]: e for e in last["reply"]}
            if set(entries) != set(targets) or len(last["reply"]) != len(targets):
                raise ValueError("INVALID_TARGETS")
        available = {(c["start"], c["end"]) for c in clause_offsets(text)}
        details = []
        for key in targets:
            expected, phrase = gold[key] if gold else ("REVIEW", None)
            ref = None
            if phrase:
                a = text.index(phrase)
                ref = (a, a+len(phrase))
            entry = entries.get(key, {})
            span = (entry["start"], entry["end"]) if entry.get("start") is not None else None
            label = entry.get("label", "INVALID")
            details.append(dict(key=key, expected=expected, label=label, ref=ref, span=span,
                                representable=ref is None or ref in available,
                                correct=label == expected, located=bool(entry) and span == ref,
                                exact=label == expected and span == ref))
        results[i, arm] = dict(group=group, details=details, retries=len(attempts)-1,
                               valid=bool(entries), scored=gold is not None, seconds=row["seconds"])
    if len(results) != len(batch)*2:
        raise ValueError("INCOMPLETE_PAIRS")
    totals = []
    for group in ("all", *GROUPS):
        for arm in ARMS:
            subset = [r for (i, k), r in results.items() if k == arm and group in ("all", r["group"])]
            scored = [r for r in subset if r["scored"]]
            fields = [d for r in scored for d in r["details"]]
            totals.append(dict(group=group, arm=arm, reports=len(subset),
                               valid=sum(r["valid"] for r in subset), retries=sum(r["retries"] for r in subset),
                               scored=len(scored), fields=len(fields), labels=sum(d["correct"] for d in fields),
                               spans=sum(d["located"] for d in fields), exact=sum(d["exact"] for d in fields),
                               complete=sum(all(d["exact"] for d in r["details"]) for r in scored),
                               rpm=round(60*len(subset)/sum(r["seconds"] for r in subset), 2)))
    pairs = Counter()
    for i in range(len(batch)):
        if results[i, "ids"]["scored"]:
            for old, new in zip(*(results[i, arm]["details"] for arm in ARMS)):
                pairs["kept" if old["exact"] and new["exact"] else "lost" if old["exact"]
                      else "gained" if new["exact"] else "neither"] += 1
                if not new["representable"]:
                    pairs["unrepresentable"] += 1
    return totals, results, pairs


def export(root):
    raw = root / "predictions.jsonl"
    totals, results, pairs = score(map(json.loads, raw.read_text().splitlines()))
    book = Workbook()
    book.remove(book.active)
    sheet(book, "全文定位比較", ["組別", "方法", "總份數", "有效回覆", "重試", "計分份數", "欄數",
          "標籤正確", "位置正確", "兩者正確", "整份全對", "份／分"], [16]*12,
          [[NAMES.get(r["group"], "全部"), METHOD[r["arm"]], *list(r.values())[2:]] for r in totals])
    rows = []
    for (i, arm), r in sorted(results.items()):
        for d in r["details"]:
            rows.append([i+1, NAMES[r["group"]], METHOD[arm], d["key"], d["expected"], d["label"],
                         str(d["ref"] or "—"), str(d["span"] or "—"),
                         ("是" if d["representable"] else "否") if r["scored"] else "不計分"])
    sheet(book, "逐欄比對", ["序號", "組別", "方法", "目標", "預期", "候選", "原文正解", "回覆位置",
                           "子句可精確表示"], [12, 17, 16, 12, 23, 23, 20, 20, 24], rows)
    sheet(book, "配對與限制", ["項目", "欄數或說明"], [30, 92], [
        ["僅子句編號正確", pairs["gained"]], ["僅字元位置正確", pairs["lost"]],
        ["兩者皆正確", pairs["kept"]], ["兩者皆未全對", pairs["neither"]],
        ["切句無法表示原文正解", pairs["unrepresentable"]],
        ["計分", "沿用合成案例。矛盾六份僅記回覆，不算正確。位置與標籤同時符合才算全對。"],
        ["位置", "原文起點含、終點不含。未提及預期空位置。無效回覆所有欄計錯。"],
        ["限制", "編號組同時調整提示及回覆格式。只測模型候選，不能推估臨床效能。"],
        ["原始預測 SHA-256", hash_file(raw)]])
    with (root / "comparison.xlsx").open("xb") as stream:
        book.save(stream)
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, pairs=pairs, sha256={p.name: hash_file(p) for p in
                  (raw, root / "settings.json", root / "comparison.xlsx")}), out, indent=2)
    return totals, pairs


if __name__ == "__main__":
    import sys
    totals, pairs = export(Path(sys.argv[1]))
    for row in totals:
        print(*row.values())
    print(pairs)
