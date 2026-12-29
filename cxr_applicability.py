"""Offline development-only exam scope candidates. No clinical labels or worker changes."""
from collections import Counter
import heapq
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
import pyarrow as pa
import pyarrow.parquet as pq

from cxr_exam_scope import BOUNDARY, SITE_RE, clean
from cxr_scope_patterns import BREAK, HEADS, LABELS as OLD, VIEWS, classify, development
from cxr_scope_review import SITES
from dataset_audit import normalized_hash
from storage import hash_file
from validation_report import sheet

LABELS = dict(A="胸部投照", B="胸部投照含其他取景", C="其他部位投照為主",
              D="多部位投照", E="資訊不足")
REASONS = dict(chest="胸部檢查名稱", field="胸部檢查名稱及取景說明",
               other="其他部位有獨立投照詞", combined="多個部位有投照線索",
               coverage="只有取景說明", uncertain="有部位線索但無法判斷主檢查",
               absent="未辨識投照名稱")
COVER = re.compile(r"\b(?:including|includes?|covering)\s+(?:(?:the|both|bilateral)\s+)*"
                   r"(?:shoulders?|clavicles?|upper abdomen|apices)\b|含雙肩")
TECH = (r"(?:a[ -]?p|p[ -]?a|lat(?:eral)?|axial|oblique|views?|films?|projections?|"
        r"x[ -]?ray|radiographs?|y[ -]?view)\b|正位|側位")
EXAM = re.compile(r"(?<![a-z])(?:" + TECH + r")")
GAP = re.compile(r"(?:[\s+:/(),&.\-]|\d|\b(?:and|of|the|right|left|both|bilateral|"
                 r"rt|lt|supine|standing|erect|joint|portable|frontal)\b)*")
STOP = re.compile(r"\b(?:reveals?|demonstrates?|suggests?|noted|visible|changes?|"
                  r"unremarkable|evidence|status|s/p|status post|post|healed|possible)\b")
KUB = re.compile(r"^(?:\(supine\)\s*)?[, ]*kub\b")
CHEST = re.compile(r"\b(?:chest|cxr)\b|胸部")


def linked(part, match):
    # Require a nearby projection belonging to this site, not a different site in the line.
    before = part[:match.start()]
    after = part[match.end():]
    for token in EXAM.finditer(after):
        if token.start() <= 28 and GAP.fullmatch(after[:token.start()]):
            return True
    if CHEST.search(before):
        return False
    for token in EXAM.finditer(before):
        if len(before)-token.end() <= 28 and GAP.fullmatch(before[token.end():]):
            return True
    return False


def scope(text):
    prefix = BREAK.sub("\n", text[:320]).casefold()
    prefix = STOP.split(BOUNDARY.split(prefix, 1)[0], 1)[0]
    cover = False
    chest = kub = False
    sites, weak = set(), set()
    for line in [s for s in prefix.splitlines() if s.strip()][:3]:
        for part in re.split(r"[.;。]", line):
            part = clean(part)[:150]
            cover |= bool(COVER.search(part))
            part = clean(COVER.sub(" ", part)).strip(" ():,.-")
            if not part:
                continue
            chest |= any(pattern.match(part) for _, pattern in HEADS)
            if KUB.match(part):
                kub = True
            for match in CHEST.finditer(part):
                if match[0] == "cxr" or linked(part, match):
                    chest = True
            for site, pattern in SITE_RE.items():
                for match in pattern.finditer(part):
                    if linked(part, match):
                        sites.add(site)
                    else:
                        weak.add(site)
    if kub and chest:
        sites.add("abdomen")
    if sites and (chest or len(sites) > 1):
        code, reason = "D", "combined"
    elif sites:
        code, reason = "C", "other"
    elif weak:
        code, reason = "E", "uncertain"
    elif chest:
        code, reason = ("B", "field") if cover else ("A", "chest")
    else:
        code, reason = "E", "coverage" if cover else "absent"
    return dict(code=code, reason=reason, chest=chest, coverage=cover,
                sites="|".join(sorted(sites)), weak="|".join(sorted(weak-sites)))


def stratify(root):
    out = Path(mkdtemp(prefix="applicability-", dir=root))
    path = out/"candidates.parquet"
    schema = pa.schema([("source_key", pa.string()), ("projection", pa.string()),
                        ("previous", pa.string()), ("previous_review", pa.bool_()),
                        ("code", pa.string()), ("reason", pa.string()), ("chest", pa.bool_()),
                        ("coverage", pa.bool_()), ("sites", pa.string()), ("weak", pa.string())])
    counts, origins, reasons = Counter(), Counter(), Counter()
    samples, picked, buffer, focus = {}, {}, [], []
    with pq.ParquetWriter(path, schema) as writer:
        for item, text in development(root):
            old = classify(item, text)
            result = scope(text)
            view, code = item["projection"], result["code"]
            prior = old["candidate_review"]
            counts[view, code, prior] += 1
            origins[old["category"], code] += 1
            reasons[code, result["reason"]] += 1
            buffer.append(dict(source_key=item["source_key"], projection=view,
                               previous=old["category"], previous_review=prior, **result))
            if len(buffer) == 8192:
                writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
                buffer.clear()
            sites = "、".join(SITES[s] for s in result["sites"].split("|") if s)
            row = (int(item["source_key"]), view, code, REASONS[result["reason"]], sites,
                   result["coverage"], result["chest"], prior, text)
            if in_focus(result):
                focus.append(row)
            # Deliberately oversample rare B/C cases and distinguish unclear report headings.
            group = view, code, result["reason"], prior
            limit = 15 if code in ("B", "C") else 6
            heap = samples.setdefault(group, [])
            seen = picked.setdefault(group, set())
            rank = -int(normalized_hash(text), 16)
            if rank in seen or (len(heap) >= limit and rank <= heap[0][0]):
                continue
            heapq.heappush(heap, (rank, row))
            seen.add(rank)
            if len(heap) > limit:
                seen.remove(heapq.heappop(heap)[0])
        if buffer:
            writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
    sample = [row for heap in samples.values() for _, row in heap]
    sample.sort(key=lambda r: ("BCDEA".index(r[2]), r[0]))
    export(out, counts, origins, reasons, sample, focus)
    total = sum(counts.values())
    if pq.ParquetFile(path).metadata.num_rows != total:
        raise ValueError("COUNT_MISMATCH")
    summary = dict(reports=total, sample=len(sample), focus=len(focus), split_hash=hash_file(root/"split.json"),
                   groups=[dict(view=v, code=c, previous_review=p, count=n)
                           for (v,c,p), n in sorted(counts.items())],
                   sha256={p.name: hash_file(p) for p in (path, out/"summary.xlsx", out/"review.xlsx", out/"focus.xlsx")})
    (out/"summary.json").write_text(json.dumps(summary, indent=2))
    return out


def in_focus(result):
    return result["code"] == "B" or (result["code"] in ("C", "D") and
        bool({"shoulder", "clavicle", "scapula"}.intersection(result["sites"].split("|"))))


def export(out, counts, origins, reasons, sample, focus):
    book = Workbook()
    book.remove(book.active)
    rows = []
    for code, name in LABELS.items():
        values = [counts[v, code, True]+counts[v, code, False] for v in VIEWS]
        previous = sum(counts[v, code, True] for v in VIEWS)
        rows.append([code, name, *values, sum(values), previous, sum(values)-previous])
    sheet(book, "開發集", ["類別", "候選解讀", *VIEWS, "總筆數", "前輪待查", "前輪未標記"],
          [12, 30]+[17]*7, rows+[["合計", "", *[sum(c) for c in zip(*(r[2:] for r in rows))]]])
    sheet(book, "前輪分類對照", ["前輪分類", *LABELS], [35]+[15]*5,
          [[title, *[origins[k, code] for code in LABELS]] for k, title in OLD.items()])
    sheet(book, "依據", ["類別", "判斷線索", "份數"], [12, 42, 15],
          [[code, REASONS[key], n] for (code, key), n in sorted(reasons.items())])
    sheet(book, "限制", ["項目", "說明"], [20, 96], [
        ["用途", "僅開發集。文字候選分類，不能確定影像涵蓋範圍、診斷品質或每份檢查實際目的。"],
        ["B 與 C", "含雙肩是取景備註。B 另須胸部檢查名稱。C 須其他部位有明確投照線索。"],
        ["E", "未辨識主檢查名稱不等於非胸片，也不代表要將全部 E 類送審。"],
        ["保留", "前輪待查包含所有 Mix。此試驗不更改任何既有標記、判讀、覆核或排除狀態。"]])
    book.save(out/"summary.xlsx")
    write_review(out/"review.xlsx", sample, "依投照、類別、判斷原因及前輪待查狀態分層抽查，不代表全體分布。")
    write_review(out/"focus.xlsx", focus, "全部 B 類及 C、D 類中有肩部、鎖骨或肩胛骨投照線索者，與抽查表可重疊。")
    for name, expected in (("summary.xlsx", 7), ("review.xlsx", len(sample)+1), ("focus.xlsx", len(focus)+1)):
        wb = load_workbook(out/name, read_only=True)
        try:
            if wb.worksheets[0].max_row != expected:
                raise ValueError("EXPORT_COUNT")
        finally:
            wb.close()


def write_review(target, sample, description):
    check = Workbook()
    check.remove(check.active)
    sheet(check, "人工抽查", ["原 Excel 列", "View", "人工判定", "備註", "開發集原文（限院內）"],
          [18, 14, 18, 32, 115], [[r[0], r[1], None, None, r[-1]] for r in sorted(sample)])
    page = check.worksheets[0]
    for i in range(2, len(sample)+2):
        page.row_dimensions[i].height = 110
    choice = DataValidation(type="list", formula1='"A,B,C,D,E"', allow_blank=True)
    choice.showErrorMessage = True
    page.add_data_validation(choice)
    if sample:
        choice.add(f"C2:C{len(sample)+1}")
    sheet(check, "判定說明", ["類別", "人工確認項目"], [18, 94],
          [[code, title] for code, title in LABELS.items()] + [
          ["範圍", description],
          ["判讀", "先依原文判定，再核對候選表。無法確認請選 E。必要時於院內查驗檢查醫令或影像。"],
          ["保存", "請另存院內副本，不會自動回寫。按原 Excel 列配對，兩表順序不同。"]])
    sheet(check, "候選對照", ["原 Excel 列", "View", "候選", "依據", "部位", "取景說明", "胸部線索", "前輪待查"],
          [18, 14, 12, 41, 36, 15, 15, 16], [list(r[:-1]) for r in sample])
    with target.open("xb") as stream:
        check.save(stream)


if __name__ == "__main__":
    print(stratify(Path(sys.argv[1])))
