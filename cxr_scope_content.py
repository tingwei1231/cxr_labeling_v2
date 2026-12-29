"""Development-only description patterns for unresolved exam headings."""
from collections import Counter
import heapq
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp
import unicodedata

from openpyxl import Workbook
import pyarrow as pa
import pyarrow.parquet as pq

from core import sections
from cxr_applicability import COVER
from cxr_exam_scope import projection
from cxr_scope_patterns import BREAK, VIEWS, development
from dataset_audit import normalized_hash
from storage import hash_file
from validation_report import sheet


def unresolved(folder):
    folder = folder.resolve()
    summary = json.loads((folder/"summary.json").read_text())
    path = folder/"candidates.parquet"
    if (path.is_symlink() or hash_file(path) != summary["sha256"][path.name]
            or hash_file(folder.parent/"split.json") != summary["split_hash"]):
        raise ValueError("SOURCE_DRIFT")
    candidates = (r for b in pq.ParquetFile(path).iter_batches(batch_size=4096) for r in b.to_pylist())
    counts = Counter()
    for row, (meta, text) in zip(candidates, development(folder.parent), strict=True):
        if (row["source_key"] != meta["source_key"] or row["projection"] != meta["projection"]
                or row["projection"] != projection(meta["view"]) or (meta["review"] and not row["previous_review"])):
            raise ValueError("SCOPE_MAPPING")
        counts[row["projection"], row["code"], row["previous_review"]] += 1
        if row["code"] == "E":
            yield row, text
    expected = {(g["view"], g["code"], g["previous_review"]):g["count"] for g in summary["groups"]}
    if counts != expected or sum(counts.values()) != summary["reports"]:
        raise ValueError("SCOPE_COUNTS")


def words(pattern):
    return re.compile(r"\b(?:" + pattern + r")\b")


REGIONS = {
    "lung": words(r"lungs?|pulmonary|pneumonia|pneumonitis|atelectasis|emphysema"),
    "heart": words(r"heart|cardiac|cardiomegaly|cardiothoracic|cardiomediastinal"),
    "central": words(r"aorta|aortic|mediastinum|mediastinal|hila|hilar|hilum|trachea"),
    "pleura": words(r"pleura[l]?|pneumothorax|diaphragm[s]?|hemidiaphragm[s]?|"
                    r"(?:costophrenic|c[ -]?p) angles?"),
}
BOTH = words(r"(?:both|bilateral) (?:lung[s]?|pulmonary fields?)|right and left lungs?")
LIMIT = words(r"(?:in|over|of|within) (?:the )?(?:visible|visuali[sz]ed|included) "
              r"(?:(?:right|left|bilateral|upper|lower|middle|basal|apical) ){0,3}lungs?"
              r"|(?:visible|visuali[sz]ed|included) (?:portion|part)s? of (?:the )?lungs?"
              r"|(?:limited|partial) (?:view|coverage|visuali[sz]ation) of (?:the )?lungs?"
              r"|lungs? (?:is |are )?only partially (?:seen|visuali[sz]ed|included)")
SHOULDER = words(r"shoulders?|clavicl(?:es?|ular)|scapul(?:a|ae|ar)|acromioclavicular|glenohumeral")
LIMB = words(r"humer(?:us|al)|elbows?|wrists?|forearms?|pelvis|pelvic|hips?|femur|knees?|ankles?|foot")
BONE = words(r"bones?|bony|spine|vertebr\w*|fractures?|ribs?|joints?|spondylosis|osteoarthritis|"
             r"dislocation|osteophytes?|scoliosis|sternum|degenerative|osteoporosis")
TITLES = {
    "limited_bone": "可見範圍措辭及骨關節線索",
    "limited": "可見範圍措辭",
    "bone": "骨關節子句占多數",
    "mixed": "胸部多區域及骨關節主述並存",
    "broad": "胸部多區域描述",
    "other": "其餘描述，證據不足",
}


def describe(text):
    text = unicodedata.normalize("NFKC", BREAK.sub("\n", text)).casefold()
    text = re.sub(r"(?m)^[ \t]*clinical[ \t]+history\s*:", "history:", text)
    hits = set()
    limited = bilateral = shoulder = limb = False
    bone = chest = 0
    for section, a, b in sections(text):
        if section in ("history", "comparison"):
            continue
        for segment in re.split(r"[.!?;。；\n]+", text[a:b]):
            part = " ".join(COVER.sub(" ", segment).split())
            regions = {name for name, regex in REGIONS.items() if regex.search(part)}
            hits.update(regions)
            upper = bool(SHOULDER.search(part))
            joint = bool(LIMB.search(part))
            shoulder |= upper
            limb |= joint
            limited |= bool(LIMIT.search(part))
            bilateral |= bool(BOTH.search(part))
            bone += upper or joint or bool(BONE.search(part))
            chest += bool(regions)
    broad = "lung" in hits and (len(hits) >= 3 or (bilateral and len(hits) >= 2))
    dominant = bone > chest and (shoulder or limb or bone >= 2)
    if limited:
        category = "limited_bone" if shoulder or limb or dominant else "limited"
    elif dominant:
        category = "mixed" if broad else "bone"
    else:
        category = "broad" if broad else "other"
    return dict(category=category, regions="|".join(sorted(hits)), bilateral=bilateral,
                limited=limited, shoulder=shoulder, limb=limb, bone=bone, chest=chest)


def run(folder):
    out = Path(mkdtemp(prefix="scope-content-", dir=folder.parent))
    schema = pa.schema([("source_key", pa.string()), ("projection", pa.string()),
                        ("previous_review", pa.bool_()), ("category", pa.string()),
                        ("regions", pa.string()), ("bilateral", pa.bool_()), ("limited", pa.bool_()),
                        ("shoulder", pa.bool_()), ("limb", pa.bool_()), ("bone", pa.int32()), ("chest", pa.int32())])
    counts, samples, selected, buffer = Counter(), {}, {}, []
    with pq.ParquetWriter(out/"patterns.parquet", schema) as writer:
        for row, text in unresolved(folder):
            result = describe(text)
            view, prior = row["projection"], row["previous_review"]
            kind = result["category"]
            group = (kind, view, prior, result["shoulder"])
            counts[group] += 1
            buffer.append(dict(source_key=row["source_key"], projection=view, previous_review=prior, **result))
            if len(buffer) >= 8192:
                writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
                buffer.clear()
            heap = samples.setdefault(group, [])
            seen = selected.setdefault(group, set())
            rank = -int(normalized_hash(text), 16)
            if rank in seen or (len(heap) >= 5 and rank <= heap[0][0]):
                continue
            seen.add(rank)
            heapq.heappush(heap, (rank, int(row["source_key"]), view, prior, text, result))
            if len(heap) > 5:
                seen.remove(heapq.heappop(heap)[0])
        if buffer:
            writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
    sample = sorted((r for heap in samples.values() for r in heap), key=lambda r:r[1])
    export(out, counts, sample, folder)
    return out


def export(out, counts, sample, folder):
    from openpyxl.worksheet.datavalidation import DataValidation
    from cxr_applicability import LABELS

    book = Workbook()
    book.remove(book.active)
    rows = []
    for kind, label in TITLES.items():
        values = [sum(n for (k,v,_,_), n in counts.items() if k == kind and v == view) for view in VIEWS]
        prior = sum(n for (k,_,p,_), n in counts.items() if k == kind and p)
        shoulder = sum(n for (k,_,_,s), n in counts.items() if k == kind and s)
        rows.append([label, *values, sum(values), prior, shoulder])
    sheet(book, "E 類文字線索", ["描述群組", *VIEWS, "總筆數", "原候選覆核", "肩帶詞"], [40]+[17]*7,
          rows+[["合計", *[sum(c) for c in zip(*(r[1:] for r in rows))]]])
    sheet(book, "說明", ["項目", "解讀"], [26, 100], [
        ["範圍", "只計開發集 E 類報告。保留重複列及既有候選覆核標記。最後兩欄為子集，可重疊。"],
        ["可見範圍措辭", "描述可見肺野或局部取景，並非確認影像缺損。與肩帶、四肢或骨盆詞或骨關節主述並存時另列。"],
        ["胸部多區域", "肺部加至少兩個其他區域，或雙肺加至少一區。其他區域為心臟、中央胸腔及胸膜或橫膈相關詞。"],
        ["骨關節主述", "含骨關節詞的子句多於含胸部詞的子句，且至少兩句或含肩帶、四肢、骨盆詞。兩邊可計同一句。"],
        ["限制", "只計提及，不判斷疾病陰陽性。不能確認主要投照、肺野完整或診斷品質。無自動放行或排除。"]])
    book.save(out/"summary.xlsx")

    review = Workbook()
    review.remove(review.active)
    sheet(review, "人工抽查", ["原 Excel 列", "View", "人工判定", "備註", "開發集原文（限院內）"],
          [18, 14, 18, 32, 115], [[i, v, None, None, t] for _,i,v,_,t,_ in sample])
    page = review.worksheets[0]
    for n in range(2, len(sample)+2):
        page.row_dimensions[n].height = 110
    choice = DataValidation(type="list", formula1='"A,B,C,D,E"', allow_blank=True)
    choice.showErrorMessage = True
    page.add_data_validation(choice)
    if sample:
        choice.add(f"C2:C{len(sample)+1}")
    sheet(review, "判定說明", ["代碼", "說明"], [16, 94], [
        *[[k,v] for k,v in LABELS.items()],
        ["抽樣", "依描述群組、投照、前輪覆核及肩帶詞分層，每層最多五份不同正規化報告。非準確率樣本。"],
        ["操作", "先看原文獨立判定，資訊不足保留 E。必要時院內核對檢查醫令或影像，另存於院內。"]])
    sheet(review, "線索對照", ["原 Excel 列", "描述群組", "區域詞", "雙肺", "肩帶詞", "骨關節句",
                           "胸部句", "前輪覆核"], [16, 38, 40, 14, 14, 14, 14, 14],
          [[i, TITLES[r["category"]], r["regions"], r["bilateral"], r["shoulder"], r["bone"],
            r["chest"], prior] for _,i,_,prior,_,r in sample])
    review.save(out/"review.xlsx")
    total = sum(counts.values())
    if pq.ParquetFile(out/"patterns.parquet").metadata.num_rows != total:
        raise ValueError("EXPORT_COUNT")
    summary = dict(reports=total, sample=len(sample), source=folder.name, source_hash=hash_file(folder/"summary.json"),
                   groups=[dict(category=k, projection=v, previous_review=p, shoulder=s, count=n)
                           for (k,v,p,s),n in sorted(counts.items())],
                   sha256={n:hash_file(out/n) for n in ("summary.xlsx", "review.xlsx", "patterns.parquet")})
    (out/"summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    print(run(Path(sys.argv[1])))
