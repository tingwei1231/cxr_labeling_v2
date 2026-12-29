"""Score serial requests independently and require both targets for report success."""
import json
from pathlib import Path

from openpyxl import Workbook

import gb10_hybrid
from gb10_schema_report import replay
from gb10_split import ARMS, batch, requests_for, settings
from storage import hash_file
from validation_report import sheet


def score(rows, *, hybrid=False):
    cases = list(gb10_hybrid.cases() if hybrid else batch())
    arms = gb10_hybrid.ARMS if hybrid else ARMS
    records = {}
    for row in rows:
        key = row["index"], row["arm"], tuple(row["targets"])
        if type(key[0]) is not int or key in records:
            raise ValueError("INVALID_REQUEST")
        records[key] = row
    details, results = [], {}
    for i, group, text, targets, gold in cases:
        for arm in arms:
            entries = {}
            calls = retries = seconds = failed = 0
            fallback = False
            pending = requests_for(targets, "joint" if arm == "hybrid" else arm)
            while pending:
                names = pending.pop(0)
                first = arm == "hybrid" and names == targets
                row = records.pop((i, arm, tuple(names)), None)
                if row is None:
                    raise ValueError("MISSING_REQUEST")
                reply = replay(row, group, text, names, retry=not first)
                if first and not reply:
                    fallback = True
                    pending = requests_for(targets, "split")
                entries.update(reply)
                failed += not first and not reply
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
            if hybrid:
                results[i, arm].update(fallback=fallback, review=len(entries) != len(targets))
    if records:
        raise ValueError("EXTRA_REQUEST")
    totals = []
    groups = list(dict.fromkeys(g for _, g, *_ in cases))
    for group in groups + ["all"]:
        ids = [i for i, g, *_ in cases if group in (g, "all")]
        for arm in arms:
            data = [results[i, arm] for i in ids]
            sums = {k: sum(r[k] for r in data) for k in data[0]}
            totals.append(dict(group=group, arm=arm, reports=len(ids), **sums,
                               rpm=60 * len(ids) / sums["seconds"]))

    def compare(candidate, baseline):
        return {key: [i for i, *_ in cases if results[i, a]["full"] and not results[i, b]["full"]]
                for key, a, b in (("gained", candidate, baseline), ("lost", baseline, candidate))}

    if hybrid:
        pairs = {arm: compare("hybrid", arm) for arm in ARMS}
        pairs["fallback"] = [i for i, *_ in cases if results[i, "hybrid"]["fallback"]]
        pairs["review"] = [i for i, *_ in cases if results[i, "hybrid"]["review"]]
    else:
        pairs = compare("split", "joint")
    return totals, pairs, details


def export(root, *, hybrid=False):
    config = root / "settings.json"
    if json.loads(config.read_text()) != (gb10_hybrid.config() if hybrid else settings()):
        raise ValueError("SETTINGS_MISMATCH")
    raw = root / "predictions.jsonl"
    totals, pairs, details = score(map(json.loads, raw.read_text().splitlines()), hybrid=hybrid)
    book = Workbook()
    book.remove(book.active)
    headers = ["組別", "方式", "份數", "整份全對", "標籤對", "位置對含空值",
               "欄全對", "通過但錯誤欄", "含重試請求", "重試", "耗盡請求", "秒"]
    if hybrid:
        headers.extend(["轉拆分份數", "待人工覆核份數"])
    headers.append("份／分")
    sheet(book, "合成比較", headers,
          [18] * len(headers), [list(row.values()) for row in totals])
    sheet(book, "逐欄", ["索引", "組別", "方式", "目標", "預期", "預測", "起", "迄", "預測起",
                       "預測迄", "全對", "合成原文"], [18] * 11 + [90], details)
    if hybrid:
        sheet(book, "混合分流", ["索引", "轉逐欄", "待人工覆核", "未通過的目標"], [14, 16, 20, 32],
              [[i, i in pairs["fallback"], i in pairs["review"],
                ", ".join(r[3] for r in details if r[0] == i and r[2] == "hybrid" and r[5] is None)]
               for i, *_ in gb10_hybrid.cases()])
    path = root / "comparison.xlsx"
    with path.open("xb") as out:
        book.save(out)
    hashes = {p.name: hash_file(p) for p in (raw, config, path)}
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, pairs=pairs, sha256=hashes), out, indent=2)
    return totals, pairs


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--hybrid", action="store_true")
    args = parser.parse_args()
    print(export(args.root, hybrid=args.hybrid))
