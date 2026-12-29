"""Focused development review for weak coverage and shoulder cues, never auto-routing."""
from collections import Counter
import json
from pathlib import Path
import sys

import pyarrow.parquet as pq

from cxr_scope_content import describe, unresolved
from cxr_scope_review import write_queue
from dataset_audit import normalized_hash
from storage import hash_file

REASONS = ("可見範圍措辭及骨關節線索", "肩帶詞且骨關節句較多", "肩帶詞且兩類各至少兩句並列")


def priority(row):
    if row["previous_review"]:
        return None
    if row["category"] == "limited_bone":
        return 0
    if row["shoulder"] and row["bone"] > row["chest"]:
        return 1
    if row["shoulder"] and row["bone"] == row["chest"] >= 2:
        return 2
    return None


def export(root):
    summary = json.loads((root/"summary.json").read_text())
    source = root.parent / summary["source"]
    if source.resolve().parent != root.resolve().parent or hash_file(source/"summary.json") != summary["source_hash"]:
        raise ValueError("SOURCE_DRIFT")
    path = root/"patterns.parquet"
    if hash_file(path) != summary["sha256"][path.name]:
        raise ValueError("PATTERN_DRIFT")
    records = (r for b in pq.ParquetFile(path).iter_batches(batch_size=4096) for r in b.to_pylist())
    groups = Counter()
    pool = {}
    for row, (meta, text) in zip(records, unresolved(source), strict=True):
        if any(row[k] != meta[k] for k in ("source_key", "projection", "previous_review")):
            raise ValueError("MAPPING_DRIFT")
        rank = priority(row)
        if rank is None:
            continue
        if any(row[k] != v for k, v in describe(text).items()):
            raise ValueError("FEATURE_DRIFT")
        key = (rank, row["projection"])
        groups[key] += 1
        info = f"胸部 {row['chest']} 句、骨關節 {row['bone']} 句"
        pool.setdefault(key, {}).setdefault(normalized_hash(text),
            (rank, int(row["source_key"]), row["projection"], REASONS[rank], info, text))
    sample = []
    for key, unique in sorted(pool.items()):
        sample.extend(unique[h] for h in sorted(unique)[:20])
    target = root/"focus.xlsx"
    write_queue(target, sorted(sample), REASONS,
                "僅開發集 E 類前輪未標記者。依線索及投照分層，每層最多 20 份不同正規化報告。句數指關鍵詞子句，可重疊。")
    result = dict(sample=len(sample), sha256=hash_file(target), source_hash=hash_file(root/"summary.json"),
                  strata=[dict(reason=REASONS[k[0]], view=k[1], reports=n, distinct=len(pool[k]),
                               sampled=min(20, len(pool[k]))) for k,n in sorted(groups.items())])
    with (root/"focus.json").open("x") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    return result


if __name__ == "__main__":
    print(export(Path(sys.argv[1]))["sample"])
