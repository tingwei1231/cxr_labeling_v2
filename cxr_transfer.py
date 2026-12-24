"""P1.13: offline comparison of aggregate physician patterns with synthetic H candidates."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import mkdtemp
import json
import re
import sys

from openpyxl import Workbook

from cxr_consistency import prioritize
from cxr_evidence import load_candidates
from cxr_induction import features, norm, sheet, verified

# All scoreable rules use the same predicates on both corpora.
RULES = {
    "infiltration": ["浸潤詞"],
    "consolidation": ["實變詞"],
    "atelectasis": ["肺不張詞"],
    "effusion": ["胸腔積液詞", "肋膈角消失且無積液詞"],
    "nodule": ["結節詞且無 nipple", "結節詞與 nipple 共現"],
    "mass": ["結節詞且無 mass"],
    "cardiomegaly": ["正常心臟大小", "心臟擴大且非 borderline", "borderline", "not enlarged"],
    "pneumonia": ["浸潤或實變且無肺炎詞"],
}


def conditions(key, text):
    b, x = features(text)
    present = {
        "infiltration": [b["infiltration"]],
        "consolidation": [b["consolidation"]],
        "atelectasis": [b["atelectasis"]],
        "effusion": [b["effusion"], x["angle"] and not b["effusion"]],
        "nodule": [b["nodule"] and not x["nipple"], b["nodule"] and x["nipple"]],
        "mass": [b["nodule"] and not b["mass"]],
        "cardiomegaly": [x["normal"], b["cardiomegaly"] and not x["borderline"],
                         x["borderline"], x["not_large"]],
        "pneumonia": [(b["infiltration"] or b["consolidation"]) and not b["pneumonia"]],
    }
    return [name for name, hit in zip(RULES.get(key, []), present.get(key, [])) if hit]


def support(cases):
    result = {}
    for key, names in RULES.items():
        hits = defaultdict(list)
        for _, row in cases:
            for name in conditions(key, row["report"]):
                hits[name].append((norm(row["report"]), row[key]))
        for name in names:
            unique = len({text for text, _ in hits[name]})
            labels = Counter(y for _, y in hits[name])
            code = next(iter(labels)) if unique >= 5 and len(labels) == 1 else None
            result[name] = dict(finding=key, reports=len(hits[name]), distinct=unique,
                                ones=labels[1], zeros=labels[0], uncertain=labels[-1],
                                code=code if code in (0, 1) else None)
    return result


GUARD = re.compile(r"\b(?:no|not|without|possible|suspect|suspicious|suggestive|unlikely|"
                   r"cannot|excluded|r/o|c/w|or|history of|h/o|prior|resolved)\b", re.I)


def compare(item, text, rules):
    key = item["finding"]
    start, end = item["start"], item["end"]
    quote = text[start:end]
    full = conditions(key, text)
    local = conditions(key, quote)
    code = None
    if not full:
        status = "無適用條件"
    elif len(full) != 1 or full[0] not in local:
        status = "全文與引文需核對"
    elif rules[full[0]]["code"] is None:
        status = "醫師樣本不足或有分歧"
    else:
        code = rules[full[0]]["code"]
        prefix = re.split(r"[.;!?\n]", text[:start])[-1]
        suffix = re.split(r"[.;!?\n]", text[end:])[0] if not quote.endswith(".") else ""
        # Unpunctuated reports may start a distinct lung statement after heart size.
        if key == "cardiomegaly" and features(quote)[1]["normal"]:
            suffix = re.split(r"\bno\s+(?:obvious\s+active\s+lung|pulmonary)\b", suffix,
                              maxsplit=1, flags=re.I)[0]
        if GUARD.search(prefix + quote + suffix):
            status = "語境待確認"
        elif item["label"] == "UNCERTAIN":
            status = "編碼待確認"
        elif (item["label"] == "POSITIVE") != bool(code):
            status = "方向分歧"
        elif code == 0:
            status = "未見陽性分歧"
        else:
            status = "陽性一致"
    return dict(item, report_rules=full, quote_rules=local, reference_code=code, comparison=status)


def export(dest, run_id, fingerprint, rules, rows, angle_count):
    totals = Counter(r["comparison"] for r in rows)
    by_rule = defaultdict(Counter)
    for r in rows:
        for name in r["report_rules"]:
            by_rule[name][r["comparison"]] += 1
    output = dict(source=run_id, reference_sha256=fingerprint, angle_reports=angle_count,
                  totals=totals, rules=rules, by_rule=by_rule, candidates=rows)
    (dest / "analysis.json").write_text(json.dumps(output, indent=2, ensure_ascii=False)+"\n")
    book = Workbook()
    book.remove(book.active)
    titles = ["合成列號","病徵","模型標籤","比對結果","全文條件","引文條件","參考碼","J 級別","既有警示","起點","終點不含"]
    widths = [13,23,16,26,31,31,12,12,44,10,12]
    for name, subset in [("方向分歧與編碼", [r for r in rows if r["comparison"] in ("方向分歧","編碼待確認")]),
                         ("原優先清單", [r for r in rows if r["priority"] != "P2"]), ("全部候選",rows)]:
        sheet(book,name,titles,widths,[[r["excel_row"],r["finding"],r["label"],r["comparison"],
              "、".join(r["report_rules"]),"、".join(r["quote_rules"]),r["reference_code"],r["priority"],
              "、".join(r["flags"]),r["start"],r["end"]] for r in subset])
    sheet(book,"醫師條件支持度",["條件","病徵","醫師份數","去重組","1","0","-1","參考碼","合成候選命中","比對結果"],
          [34,22,14,11,8,8,8,12,18,58],[[name,v["finding"],v["reports"],v["distinct"],v["ones"],
          v["zeros"],v["uncertain"],v["code"],sum(by_rule[name].values()),
          "、".join(f"{k} {n}" for k,n in by_rule[name].items())] for name,v in rules.items()])
    sheet(book,"說明",["項目","判讀方式"],[20,105],[
        ["資料",f"合成批次 {run_id}。列號只對應合成報告。醫師資料只提供條件統計，不作逐列配對。"],
        ["參考碼","僅限至少五組不同原文且標註完全一致的條件。0 可能包括未提及，不代表已確認陰性。"],
        ["判定順序","先核對全文與引文，再檢查支持度與語境。模型 UNCERTAIN 不比作 0。未命中不推論方向。"],
        ["用途","只作覆核排序。方向分歧並非已確認錯誤，陽性一致也不代表臨床正確。未改動模型或醫師答案。"],
        ["積液",f"合成全集中 {angle_count} 份符合肋膈角消失詞形。未涵蓋的間接描述不自動套用。"]])
    book.save(dest/"comparison.xlsx")
    return totals


def run(run_id):
    cases, fingerprint = verified()
    rules = support(cases)
    root, data, items = load_candidates(run_id)
    rows = [compare(r, data[r["excel_row"]-2], rules) for r in prioritize(data, items)]
    dest = Path(mkdtemp(prefix="transfer-", dir=root))
    print(dest, export(dest, run_id, fingerprint, rules, rows, sum(features(t)[1]["angle"] for t in data)))
    print([(r["excel_row"],r["finding"],r["comparison"]) for r in rows
           if r["comparison"] in ("方向分歧","編碼待確認")])


if __name__ == "__main__":
    run(sys.argv[1])
