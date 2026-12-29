"""Score serial requests independently and require both targets for report success."""
import json
from pathlib import Path
import sys

from openpyxl import Workbook

from gb10_schema_report import replay
from gb10_split import ARMS, batch, requests_for, settings
from storage import hash_file
from validation_report import sheet


def score(rows):
    records = {}
    for row in rows:
        key = row["index"], row["arm"], tuple(row["targets"])
        if type(key[0]) is not int or key in records:
            raise ValueError("INVALID_REQUEST")
        records[key] = row
    details, results = [], {}
    for i, group, text, targets, gold in batch():
        for arm in ARMS:
            entries = {}
            calls = retries = seconds = failed = 0
            for names in requests_for(targets, arm):
                row = records.pop((i, arm, tuple(names)), None)
                if row is None:
                    raise ValueError("MISSING_REQUEST")
                reply = replay(row, group, text, names)
                entries.update(reply)
                failed += not reply
                calls += len(row["attempts"])
                retries += len(row["attempts"]) - 1
                seconds += row["seconds"]
            labels = located = exact = wrong = 0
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
                wrong += bool(item) and not (correct and match)
                details.append([i, group, arm, name, label, item.get("label"), *ref, *span,
                                correct and match, text])
            results[i, arm] = dict(full=exact == len(targets), labels=labels, located=located,
                                   exact=exact, accepted_wrong=wrong, calls=calls, retries=retries,
                                   failed=failed, seconds=seconds)
    if records:
        raise ValueError("EXTRA_REQUEST")
    totals = []
    for group in ("multi", "shared", "all"):
        ids = [i for i, g, *_ in batch() if group in (g, "all")]
        for arm in ARMS:
            data = [results[i, arm] for i in ids]
            sums = {k: sum(r[k] for r in data) for k in data[0]}
            totals.append(dict(group=group, arm=arm, reports=len(ids), **sums,
                               rpm=60 * len(ids) / sums["seconds"]))
    pairs = {key: [i for i, *_ in batch() if results[i, a]["full"] and not results[i, b]["full"]]
             for key, a, b in (("gained", "split", "joint"), ("lost", "joint", "split"))}
    return totals, pairs, details


def export(root):
    config = root / "settings.json"
    if json.loads(config.read_text()) != settings():
        raise ValueError("SETTINGS_MISMATCH")
    raw = root / "predictions.jsonl"
    totals, pairs, details = score(map(json.loads, raw.read_text().splitlines()))
    book = Workbook()
    book.remove(book.active)
    sheet(book, "合成比較", ["組別", "方式", "份數", "整份全對", "標籤對", "位置對含空值",
                         "欄全對", "通過但錯誤欄", "含重試請求", "重試", "耗盡請求", "秒", "份／分"],
          [18] * 13, [list(row.values()) for row in totals])
    sheet(book, "逐欄", ["索引", "組別", "方式", "目標", "預期", "預測", "起", "迄", "預測起",
                       "預測迄", "全對", "合成原文"], [18] * 11 + [90], details)
    path = root / "comparison.xlsx"
    with path.open("xb") as out:
        book.save(out)
    hashes = {p.name: hash_file(p) for p in (raw, config, path)}
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, pairs=pairs, sha256=hashes), out, indent=2)
    return totals, pairs


if __name__ == "__main__":
    print(export(Path(sys.argv[1])))
