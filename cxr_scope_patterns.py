"""Development-only exam heading exploration, separate from finding prediction."""
from collections import Counter
from contextlib import closing
import heapq
import json
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import mkdtemp

import pyarrow as pa
from openpyxl import Workbook, load_workbook

import pyarrow.parquet as pq

from cxr_exam_scope import assess, clean
from cxr_scope_review import SITES, write_queue
from dataset_audit import normalized_hash
from validation_report import sheet
from storage import hash_file


def development(root):
    root = root.resolve()
    spec = json.loads((root / "split.json").read_text())["roles"]["development"]
    with closing(sqlite3.connect((root / "state.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        row = db.execute("SELECT manifest FROM datasets WHERE id=?", (spec["dataset_id"],)).fetchone()
    manifest = json.loads(row[0]) if row else {}
    if (manifest.get("role") != "development" or manifest["dataset_id"] != spec["dataset_id"]
            or manifest["accepted"] != spec["count"]):
        raise ValueError("WRONG_DATASET")

    def read(path, digest):
        path = (root / path).resolve()
        if not path.is_relative_to(root / "inputs") or hash_file(path) != digest:
            raise ValueError("INVALID_DEVELOPMENT_SOURCE")
        for chunk in pq.ParquetFile(path).iter_batches(batch_size=4096):
            yield from chunk.to_pylist()

    meta = read("inputs/scope.parquet", spec["metadata_hash"])
    rows = (row for shard in manifest["shards"] for row in read(shard["path"], shard["hash"]))
    n = 0
    for item, record in zip(meta, rows, strict=True):
        if item["source_key"] != record["source_key"]:
            raise ValueError("ROW_MISMATCH")
        n += 1
        yield item, record["text"]
    if n != spec["count"]:
        raise ValueError("COUNT_MISMATCH")


# Use only closed-vocabulary labels in aggregate exports. Never export arbitrary n-grams.
BREAK = re.compile(r"_x000[dDaA]_", re.I)
INCLUDE = re.compile(r"\(\s*including\s+both\s+shoulders?\s*\)")
KUB = re.compile(r"^(?:\(supine\)\s*)?[,，]?\s*kub\b")
CHEST_HEADS = {
    "正位投照＋胸部": r"frontal (?:view|views) of (?:the )?chest\b",
    "正位胸部攝影": r"frontal chest radiograph[s]?\b",
    "胸部＋投照方向": r"chest +(?:a[ -]?p|p[ -]?a|lateral|lat)\b",
    "投照方向＋胸部": r"(?:a[ -]?p|p[ -]?a|frontal|standing|portable)(?:[ +/&\-]+(?:and |& )?lat(?:eral)?)? (?:views? of |radiograph of )?(?:the )?chest\b",
    "胸部攝影名稱": r"(?:cxr\b|chest (?:films?|views?|radiographs?|x[- ]?ray)\b|胸部[正側])",
}
HEADS = [(name, re.compile(pattern)) for name, pattern in CHEST_HEADS.items()]
LABELS = {"other": "其他部位投照線索", "combined": "胸部及其他部位投照線索",
          "kub": "開頭含 KUB，檢查組合待查", "coverage": "註明含雙肩，主部位待查",
          "prior": "原規則命中，清理後待查", "chest": "有胸部檢查標題",
          "unknown": "未辨識檢查標題"}
VIEWS = ("AP", "PA", "MIX", "UNKNOWN")


def classify(item, text):
    # Decode Excel line breaks only on a local copy. An inclusion note is not a shoulder exam.
    prefix = BREAK.sub("\n", text[:320])
    note = INCLUDE.search(clean(prefix[:80])) is not None
    stripped = INCLUDE.sub(" ", prefix.casefold())
    head = clean(stripped).lstrip(" :;.-")
    kub = bool(KUB.match(head))
    chest = next((name for name, pattern in HEADS if pattern.match(head)), "")
    updated = assess(item["view"], stripped)
    sites = updated["sites"]
    if kub:
        kind = "kub"
    elif sites:
        kind = "combined" if chest or updated["reason"] == "MULTI_SITE" else "other"
    elif note:
        kind = "coverage"
    elif item["sites"]:
        kind = "prior"
    elif chest:
        kind = "chest"
    else:
        kind = "unknown"
    return dict(category=kind, sites=sites, chest_heading=chest, includes_shoulders=note,
                candidate_review=item["review"] or kind not in ("chest", "unknown"))


def analyze(root):
    out = Path(mkdtemp(dir=root, prefix="scope-patterns-"))
    path = out / "candidates.parquet"
    groups, patterns, sites = Counter(), Counter(), Counter()
    samples, selected = {}, {}
    buffer = []
    with pq.ParquetWriter(path, pa.schema([
            ("source_key", pa.string()), ("projection", pa.string()), ("prior_review", pa.bool_()),
            ("category", pa.string()), ("sites", pa.string()), ("chest_heading", pa.string()),
            ("includes_shoulders", pa.bool_()), ("candidate_review", pa.bool_())])) as writer:
        for item, text in development(root):
            result = classify(item, text)
            view, kind, prior = item["projection"], result["category"], item["review"]
            groups[view, kind, prior] += 1
            if result["chest_heading"]:
                patterns[view, result["chest_heading"]] += 1
            for site in result["sites"].split("|"):
                if site:
                    sites[view, site] += 1
            buffer.append(dict(source_key=item["source_key"], projection=view, prior_review=prior, **result))
            if len(buffer) == 8192:
                writer.write_table(pa.Table.from_pylist(buffer, schema=writer.schema))
                buffer.clear()
            # Deterministic bottom-k distinct normalized reports per stratum.
            key = (view, kind, prior)
            heap = samples.setdefault(key, [])
            picked = selected.setdefault(key, set())
            rank = -int(normalized_hash(text), 16)
            if rank in picked or (len(heap) == 10 and rank <= heap[0][0]):
                continue
            row = (list(LABELS).index(kind), int(item["source_key"]), item["view"], LABELS[kind],
                   "、".join(SITES[s] for s in result["sites"].split("|") if s), text)
            picked.add(rank)
            heapq.heappush(heap, (rank, row))
            if len(heap) > 10:
                picked.remove(heapq.heappop(heap)[0])
        if buffer:
            writer.write_table(pa.Table.from_pylist(buffer, schema=writer.schema))
    sample = sorted(row for heap in samples.values() for _, row in heap)
    write_queue(out/"sample.xlsx", sample, LABELS.values(),
                "開發集按投照、候選類別及原覆核狀態，每層最多抽十份不同正規化報告，含對照。非整體準確率樣本。")
    summary = export(out, groups, patterns, sites)
    if pq.ParquetFile(path).metadata.num_rows != sum(groups.values()):
        raise ValueError("EXPORT_COUNT")
    summary.update(sample=len(sample), split_hash=hash_file(root/"split.json"),
                   sha256={p.name:hash_file(p) for p in (path, out/"summary.xlsx", out/"sample.xlsx")})
    (out/"summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return out


def export(out, groups, patterns, sites):
    book = Workbook()
    book.remove(book.active)
    rows = []
    for kind, label in LABELS.items():
        counts = [groups[v, kind, True]+groups[v, kind, False] for v in VIEWS]
        added = sum(groups[v, kind, False] for v in VIEWS) if kind not in ("chest", "unknown") else 0
        rows.append([label, *counts, sum(counts), sum(groups[v, kind, True] for v in VIEWS), added])
    sheet(book, "開發集分類", ["候選分類", *VIEWS, "合計", "原覆核", "新增線索"],
          [36]+[15]*7, rows + [["合計", *[sum(c) for c in zip(*(r[1:] for r in rows))]]])
    for name, counter, labels in (("胸部開頭", patterns, {k:k for k in CHEST_HEADS}),
                                   ("投照部位", sites, SITES)):
        sheet(book, name, ["線索", *VIEWS], [34]+[16]*4,
              [[label, *[counter[v, key] for v in VIEWS]] for key, label in labels.items()])
    sheet(book, "閱讀說明", ["項目", "範圍及限制"], [24, 94], [
        ["統計單位", "開發集報告列，保留重複。候選分類互斥，投照部位可複選。"],
        ["有胸部檢查標題", "不代表肺野完整，不自動取消 Mix 覆核。"],
        ["含雙肩", "可能是取景要求，不能單憑這個提示判定為肩部專片。"],
        ["KUB", "開頭的腹部檢查名稱可能代表合併檢查，仍需確認。"],
        ["新增線索", "原未送審而本輪發現提示。未修改既有分流或病徵。"]])
    target = out/"summary.xlsx"
    book.save(target)
    check = load_workbook(target, read_only=True)
    try:
        if check.worksheets[0]["F9"].value != sum(groups.values()):
            raise ValueError("SUMMARY_COUNT")
    finally:
        check.close()
    return dict(groups=[dict(view=v, category=k, prior_review=p, count=n)
                        for (v,k,p), n in sorted(groups.items())])


if __name__ == "__main__":
    print(analyze(Path(sys.argv[1])))
