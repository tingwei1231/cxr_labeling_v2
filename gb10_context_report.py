"""Score paired synthetic inputs; replay routing without counting referrals as correct."""
import json
from pathlib import Path

from openpyxl import Workbook

from gb10_context import ARMS, GROUPS, cases, route
from gb10_long import prepare
from storage import hash_file
from validation_report import sheet

NAMES = dict(zip(GROUPS, ("跨段否定", "病史", "矛盾", "多病徵", "無標準標題")))
METHOD = {"full": "全文", "sections": "段落法", "policy": "分流模擬", "review": "人工覆核"}


def score(rows):
    fixtures = list(cases())
    results = {}
    for row in rows:
        i, arm = row["index"], row["arm"]
        if (type(i) is not int or not 0 <= i < len(fixtures) or arm not in ARMS
                or (i, arm) in results):
            raise ValueError("INVALID_PAIR")
        group, text, targets, gold = fixtures[i]
        view, shift, fallback = prepare(text, arm)
        if (group, shift, fallback) != (row["group"], row["shift"], row["fallback"]):
            raise ValueError("INPUT_MISMATCH")
        attempts = row["attempts"]
        if len(attempts) not in (1, 2) or (len(attempts) == 2) != ("error" in attempts[0]):
            raise ValueError("INVALID_ATTEMPTS")
        last = attempts[-1]
        entries = {}
        if "error" not in last:
            entries = {item["finding_id"]: item for item in last["reply"]}
            if set(entries) != set(targets) or len(last["reply"]) != len(targets):
                raise ValueError("INVALID_TARGETS")
        details = []
        for key in targets:
            entry = entries.get(key, {})
            label = entry.get("label", "INVALID")
            span = None
            if entry.get("start") is not None:
                a, b = entry["start"], entry["end"]
                if (0 <= a < b <= len(view) and 0 <= a+shift < b+shift <= len(text)
                        and view[a:b] == text[a+shift:b+shift]):
                    span = [a+shift, b+shift]
            expected, phrase = gold[key] if gold else ("REVIEW", None)
            ref = None
            if phrase:
                start = text.index(phrase)
                ref = [start, start+len(phrase)]
            details.append(dict(key=key, label=label, expected=expected, span=span, ref=ref,
                                correct=label == expected, exact=label == expected and span == ref,
                                lost=bool(phrase and phrase not in view)))
        results[i, arm] = dict(group=group, selected=arm, details=details,
                               fallback=fallback, scored=gold is not None)
    if len(results) != 2 * len(fixtures):
        raise ValueError("INCOMPLETE_PAIRS")
    for i, (group, text, targets, gold) in enumerate(fixtures):
        choice = route(text, targets)
        results[i, "policy"] = (results[i, choice] if choice != "review" else
                                dict(group=group, selected="review", details=[], fallback=False, scored=False))
    totals = []
    for group in ("all", *GROUPS):
        for arm in (*ARMS, "policy"):
            subset = [r for (_, k), r in results.items() if k == arm and group in ("all", r["group"])]
            scored = [r for r in subset if r["scored"]]
            fields = [d for r in scored for d in r["details"]]
            totals.append(dict(group=group, arm=arm, reports=len(subset),
                               review=sum(r["selected"] == "review" for r in subset),
                               fallback=sum(r["fallback"] for r in subset),
                               scored=len(scored), fields=len(fields), lost=sum(d["lost"] for d in fields),
                               labels=sum(d["correct"] for d in fields), exact=sum(d["exact"] for d in fields),
                               complete=sum(all(d["exact"] for d in r["details"]) for r in scored)))
    return totals, results


def matched(results):
    selected = [i for (i, arm), row in results.items() if arm == "policy" and row["scored"]]
    rows = []
    for arm in (*ARMS, "policy"):
        subset = [results[i, arm]["details"] for i in selected]
        fields = [d for report in subset for d in report]
        rows.append([METHOD[arm], len(subset), len(fields), sum(d["lost"] for d in fields),
                     sum(d["correct"] for d in fields), sum(d["exact"] for d in fields),
                     sum(all(d["exact"] for d in report) for report in subset)])
    return rows


def export(root):
    raw = root / "predictions.jsonl"
    totals, results = score(json.loads(line) for line in raw.read_text().splitlines())
    book = Workbook()
    book.remove(book.active)
    sheet(book, "上下文檢查", ["組別", "方法", "報告", "轉人工", "回退全文", "計分報告", "欄數",
                           "證據遭刪", "標籤正確", "欄位全對", "整份全對"], [18]*11,
          [[NAMES.get(r["group"], "全部"), METHOD[r["arm"]], *list(r.values())[2:]] for r in totals])
    rows = []
    for (i, arm), r in sorted(results.items()):
        for d in r["details"] or [{}]:
            rows.append([i+1, NAMES[r["group"]], METHOD[arm],
                         "回退全文" if r["fallback"] else METHOD[r["selected"]],
                         d.get("key", "—"), d.get("expected", "REVIEW"), d.get("label", "—"),
                         str(d.get("ref") or "—"), str(d.get("span") or "—"),
                         ("是" if d["lost"] else "否") if r["scored"] else "未計分"])
    sheet(book, "逐欄結果", ["序號", "組別", "方法", "實際輸入或分流", "目標", "預期", "回覆",
                         "原文正解", "還原位置", "證據遭刪"], [12, 18, 18, 22, 14, 24, 24, 18, 18, 16], rows)
    sheet(book, "同批可計分比較", ["方法", "計分報告", "欄數", "證據遭刪", "標籤正確",
                               "欄位全對", "整份全對"], [20]*7, matched(results))
    sheet(book, "說明", ["項目", "定義"], [22, 96], [
        ["合成限定", "30 份合成報告。兩種輸入各實測一次，第三列方法離線重用結果。"],
        ["分流模擬", "判讀段不唯一轉人工。標題前有文字或段外提及目標則保留全文。"],
        ["計分", "矛盾報告不設單一標籤，轉人工亦不算答對。分母依各列計分報告和欄數。"],
        ["同批比較", "只比較三種方法共同可計分的報告，排除轉人工的案例。"],
        ["證據遭刪", "預期的完整子句未出現在模型輸入。位置採原文字元起點含、終點不含。"],
        ["限制", "歷史提及不代表本次陽性。此處檢查候選，未驗證正式流程或臨床效能。"],
        ["原始預測 SHA-256", hash_file(raw)]])
    with (root / "comparison.xlsx").open("xb") as out:
        book.save(out)
    with (root / "summary.json").open("x") as out:
        json.dump(dict(totals=totals, matched=matched(results), sha256={p.name: hash_file(p) for p in
                      (raw, root / "settings.json", root / "comparison.xlsx")}), out, indent=2)
    return totals


if __name__ == "__main__":
    import sys
    for row in export(Path(sys.argv[1])):
        print(*row.values())
