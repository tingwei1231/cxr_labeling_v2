"""Replay synthetic predictions and compare paired label and evidence correctness."""
import json
from pathlib import Path
import sys

from openpyxl import Workbook

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_schema import ARMS, CONDITIONAL_ARMS, cases, conditional_schema, response_schema
from storage import hash_file
from validation_report import sheet


def replay(row, group, text, targets, *, retry=True):
    attempts = row["attempts"]
    if (group != row["group"] or len(attempts) not in (1, 2)
            or (retry and ("error" in attempts[0])) != (len(attempts) == 2)):
        raise ValueError("INVALID_ATTEMPTS")
    entries = {}
    for attempt in attempts:
        if "error" in attempt and "reply" in attempt:
            raise ValueError("REPLAY_MISMATCH")
        if "raw" not in attempt and "error" in attempt:
            continue
        try:
            reply = resolve(attempt["raw"], text, targets, heading_offsets)
        except ValueError as exc:
            if str(exc) != attempt.get("error"):
                raise ValueError("REPLAY_MISMATCH") from exc
        else:
            if "error" in attempt or reply != attempt["reply"]:
                raise ValueError("REPLAY_MISMATCH")
            entries = {r["finding_id"]: r for r in reply}
    return entries


def score(rows, arms=ARMS):
    batch = list(cases())
    records, details = {}, []
    for row in rows:
        i, arm, attempts = row["index"], row["arm"], row["attempts"]
        if (type(i) is not int or not 0 <= i < len(batch) or arm not in arms
                or (i, arm) in records):
            raise ValueError("INVALID_PAIR")
        group, text, targets, gold = batch[i]
        entries = replay(row, group, text, targets)
        labels = located = exact = 0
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
            details.append([i, arm, group, name, label, item.get("label"), *ref, *span,
                            correct and match, attempts[-1].get("error"), text])
        records[i, arm] = dict(fields=len(targets), labels=labels, located=located, exact=exact,
                               full=exact == len(targets), retries=len(attempts)-1,
                               mismatch=sum(a.get("error") == "MODEL_TARGET_MISMATCH" for a in attempts),
                               failed=int(not entries), seconds=row["seconds"])
    if len(records) != len(batch) * 2:
        raise ValueError("MISSING_PAIR")
    totals, pairs = [], {}
    for group in ("single", "multi", "all"):
        ids = [i for i, (_, _, targets, _) in enumerate(batch)
               if group == "all" or (group == "multi") == (len(targets) > 1)]
        for arm in arms:
            selected = [records[i, arm] for i in ids]
            counts = {key: sum(r[key] for r in selected) for key in selected[0]}
            totals.append(dict(group=group, arm=arm, reports=len(ids), **counts,
                               rpm=60 * len(ids) / counts["seconds"]))
        pairs[group] = {name: [i for i in ids if records[i, a]["full"] and not records[i, b]["full"]]
                        for name, a, b in (("gained", arms[1], arms[0]), ("lost", arms[0], arms[1]))}
    return totals, pairs, details


def export(root):
    raw = root / "predictions.jsonl"
    settings = json.loads((root / "settings.json").read_text())
    arms = ARMS
    if "conditional" in settings:
        arms = CONDITIONAL_ARMS
        if (settings["conditional"] != [conditional_schema(t, text) for _, text, t, _ in cases()]
                or settings["schemas"] != [response_schema(t) for _, _, t, _ in cases()]):
            raise ValueError("SCHEMA_MISMATCH")
    totals, pairs, details = score(map(json.loads, raw.read_text().splitlines()), arms)
    book = Workbook()
    book.remove(book.active)
    sheet(book, "合成比較", ["組別", "格式", "份數", "欄數", "標籤對", "位置對含空值", "欄全對",
                         "份全對", "重試", "目標錯誤次數", "耗盡", "秒", "份／分"],
          [18] * 13, [list(r.values()) for r in totals])
    sheet(book, "逐欄", ["索引", "格式", "組別", "目標", "預期", "預測", "起", "迄", "預測起",
                       "預測迄", "全對", "錯誤", "合成原文"], [18] * 11 + [32, 90], details)
    with (root / "comparison.xlsx").open("xb") as out:
        book.save(out)
    hashes = {p.name: hash_file(p) for p in (raw, root / "settings.json", root / "comparison.xlsx")}
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, pairs=pairs, sha256=hashes), out, indent=2)
    return totals, pairs


if __name__ == "__main__":
    print(export(Path(sys.argv[1])))
