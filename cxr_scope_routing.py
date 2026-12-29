"""Offline applicability routing for development. No changes to worker or labels."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
import pyarrow as pa
import pyarrow.parquet as pq

from cxr_applicability import scope
from cxr_exam_scope import assess, clean
from cxr_scope_content import describe, TITLES
from cxr_scope_focus import priority, REASONS
from cxr_scope_patterns import classify, development, VIEWS
from cxr_scope_review import SITES
from storage import hash_file
from validation_report import sheet

ROUTES = dict(priority="優先覆核", review="保留覆核", candidate="一般候選", insufficient="資訊不足")
WHY = dict(C="其他部位有投照線索", D="多部位投照", B="胸部投照含其他取景",
           mix="Mix 投照", previous="保留前輪標記", unknown="投照類型不明",
           A="胸部投照標題", broad="胸部多區域描述", insufficient="描述不足",
           **{f"signal{i}": reason for i, reason in enumerate(REASONS)})


def route(view, report):
    original = assess(view, report)
    prev = classify(dict(original, view=view), report)
    heading = scope(report)
    code = heading["code"]
    projection = original["projection"]
    body = describe(report) if code == "E" else None
    # Compute the signal independently of old review status so existing flags can be prioritized.
    signal = priority(dict(body, previous_review=False)) if body else None
    if code in ("C", "D"):
        decision, reason = "priority", code
    elif signal is not None:
        decision, reason = "priority", f"signal{signal}"
    elif code == "B":
        decision, reason = "review", code
    elif projection in ("MIX", "UNKNOWN"):
        decision, reason = "review", "mix" if projection == "MIX" else "unknown"
    elif prev["candidate_review"]:
        decision, reason = "review", "previous"
    elif code == "A" or body["category"] == "broad":
        decision, reason = "candidate", "A" if code == "A" else "broad"
    else:
        decision, reason = "insufficient", "insufficient"
    return dict(projection=projection, code=code, sites=heading["sites"], coverage=heading["coverage"],
                content=body["category"] if body else None, previous_review=prev["candidate_review"],
                route=decision, reason=reason, added=decision in ("priority", "review") and not prev["candidate_review"])


def physician(folder, expected_hash):
    paths = [p for p in folder.glob("*.xlsx") if not p.is_symlink() and hash_file(p) == expected_hash]
    if len(paths) != 1:
        raise ValueError("REFERENCE_DRIFT")
    book = load_workbook(paths[0], read_only=True)
    result = []
    try:
        rows = iter(book["reports"].rows)
        header = [clean(cell.value) for cell in next(rows)]
        view, report = header.index("view"), header.index("report")
        for i, row in enumerate(rows, 2):
            if any(row[k].data_type in ("e", "f") for k in (view, report)):
                raise ValueError("INVALID_REFERENCE")
            text = row[report].value
            if not isinstance(text, str) or not text.strip():
                raise ValueError("INVALID_REPORT")
            result.append((i, route(row[view].value, text), text))
    finally:
        book.close()
    if len(result) != 100 or hash_file(paths[0]) != expected_hash:
        raise ValueError("REFERENCE_COUNT_OR_HASH")
    return result


def frozen_rows(folder, name, summary):
    path = folder/name
    if path.is_symlink() or hash_file(path) != summary["sha256"][name]:
        raise ValueError("SOURCE_DRIFT")
    for batch in pq.ParquetFile(path).iter_batches(batch_size=4096):
        yield from batch.to_pylist()


def replay(folder):
    folder = folder.resolve()
    root = folder.parent
    body = json.loads((folder/"summary.json").read_text())
    headings = (root/body["source"]).resolve()
    if headings.parent != root or hash_file(headings/"summary.json") != body["source_hash"]:
        raise ValueError("HEADING_DRIFT")
    head = json.loads((headings/"summary.json").read_text())
    if head["split_hash"] != hash_file(root/"split.json"):
        raise ValueError("SPLIT_DRIFT")
    previous = frozen_rows(headings, "candidates.parquet", head)
    patterns = frozen_rows(folder, "patterns.parquet", body)
    for (meta, text), prior in zip(development(root), previous, strict=True):
        entry = route(meta["view"], text)
        key = meta["source_key"]
        if key != prior["source_key"] or any(entry[k] != prior[k] for k in
                ("projection", "previous_review", "code", "sites", "coverage")):
            raise ValueError("HEADING_MISMATCH")
        if prior["code"] == "E":
            row = next(patterns, None)
            if (not row or row["source_key"] != key or row["category"] != entry["content"]
                    or row["previous_review"] != entry["previous_review"]
                    or row["projection"] != entry["projection"]
                    or (priority(row) is not None) != entry["added"]):
                raise ValueError("CONTENT_MISMATCH")
        yield dict(source_key=key, **entry)
    if next(patterns, None) is not None:
        raise ValueError("EXTRA_CONTENT")


def run(folder, reference):
    root = folder.parent
    spec = json.loads((root/"split.json").read_text())
    cases = physician(reference, spec["reference_hash"])
    out = Path(mkdtemp(prefix="scope-routing-", dir=root))
    print(out, flush=True)
    counts, reasons, buffer = Counter(), Counter(), []
    schema = pa.schema([(k, pa.string()) for k in ("source_key", "projection", "code", "sites",
                                                   "content", "route", "reason")] +
                       [(k, pa.bool_()) for k in ("coverage", "previous_review", "added")])
    with pq.ParquetWriter(out/"routing.parquet", schema) as writer:
        for row in replay(folder):
            counts[row["route"], row["projection"], row["previous_review"], row["added"]] += 1
            reasons[row["route"], row["reason"]] += 1
            buffer.append(row)
            if len(buffer) == 8192:
                writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
                buffer.clear()
        if buffer:
            writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
    if sum(counts.values()) != spec["roles"]["development"]["count"]:
        raise ValueError("COUNT_MISMATCH")
    export(out, cases, counts, reasons, folder)
    return out


def totals(counts):
    rows = []
    for route_id, title in ROUTES.items():
        subset = [(v,p,a,n) for (r,v,p,a),n in counts.items() if r == route_id]
        by_view = [sum(n for v,_,_,n in subset if v == view) for view in VIEWS]
        rows.append([title, *by_view, sum(by_view), sum(n for _,p,_,n in subset if p),
                     sum(n for _,_,a,n in subset if a)])
    return rows + [["合計", *[sum(c) for c in zip(*(r[1:] for r in rows))]]]


def export(out, cases, counts, reasons, folder):
    ref_counts = Counter((r["route"], r["projection"], r["previous_review"], r["added"])
                         for _,r,_ in cases)
    book = Workbook()
    book.remove(book.active)
    for title, data in (("開發集", counts), ("醫師回歸", ref_counts)):
        sheet(book, title, ["分流", *VIEWS, "總數", "前輪待查", "新增覆核"], [22]+[16]*7, totals(data))
    sheet(book, "開發集依據", ["分流", "主要原因", "份數"], [24, 48, 16],
          [[ROUTES[r], WHY[k], n] for (r,k),n in sorted(reasons.items())])
    sheet(book, "解讀", ["項目", "限制"], [22, 98], [
        ["優先覆核", "C、D 或 E 類具有肩帶詞與子句數線索、可見範圍及骨關節線索。"],
        ["保留覆核", "其他 Mix、未知投照、B 類及其餘前輪標記。"],
        ["一般候選", "無覆核旗標，A 類或 E 類具胸部多區域描述。未確認影像涵蓋或品質。"],
        ["資訊不足", "保留待定，不自動排除，也不視為完整胸部投照。"],
        ["回歸", "醫師原表 100 份為開發參考，可能與開發集重疊。不可合計或作獨立準確率。"]])
    book.save(out/"summary.xlsx")

    review = Workbook()
    review.remove(review.active)
    sheet(review, "獨立判定", ["原表列", "View", "主部位 A～E", "是否需覆核", "備註", "原文（限院內）"],
          [14, 14, 18, 18, 34, 116], [[i,r["projection"],None,None,None,t] for i,r,t in cases])
    page = review.worksheets[0]
    for i in range(2, len(cases)+2):
        page.row_dimensions[i].height = 112
    for col, values in (("C", "A,B,C,D,E"), ("D", "是,否,無法確認")):
        rule = DataValidation(type="list", formula1=f'"{values}"', allow_blank=True)
        rule.showErrorMessage = True
        page.add_data_validation(rule)
        rule.add(f"{col}2:{col}{len(cases)+1}")
    sheet(review, "說明", ["欄位", "判定方式"], [22, 104], [
        ["原表列", "對應醫師 reports 試算表的 Excel 列號，標題為第 1 列。"],
        ["主部位", "A 胸部投照、B 胸部為主含其他取景、C 其他部位為主、D 多部位、E 資訊不足。"],
        ["是否需覆核", "判斷完整胸部疾病分類前是否需再確認投照部位；無法確認可查驗院內醫令或影像。"],
        ["流程", "先人工判定，再按原表列核對分流。僅院內另存，不回寫原始標註。"]])
    def detail(i, r):
        sites = "、".join(SITES[s] for s in r["sites"].split("|") if s)
        return [i, r["projection"], r["code"], sites, TITLES.get(r["content"], "未啟用"),
                r["previous_review"], r["added"], ROUTES[r["route"]], WHY[r["reason"]]]
    for name, selected in (("覆核清單", [x for x in cases if x[1]["route"] in ("priority","review")]),
                           ("全部對照", cases)):
        sheet(review, name, ["原表列", "View", "投照", "部位", "E 類描述", "前輪待查", "新增", "分流", "主因"],
              [12, 12, 12, 24, 40, 15, 12, 20, 45], [detail(i,r) for i,r,_ in selected])
    review.save(out/"physician-review.xlsx")
    summary = dict(source=folder.name, source_hash=hash_file(folder/"summary.json"),
                   groups=[dict(route=r, projection=v, previous_review=p, added=a, count=n)
                           for (r,v,p,a),n in sorted(counts.items())],
                   physician=[dict(line=i, **r) for i,r,_ in cases],
                   sha256={n:hash_file(out/n) for n in ("summary.xlsx","physician-review.xlsx","routing.parquet")})
    (out/"summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path("data/physician"))
