"""Local aggregate checks over registered report shards. No gold or model access."""
import json
import re
import unicodedata
from contextlib import closing
from itertools import chain
from pathlib import Path

import pyarrow.parquet as pq

from core import digest


def column_id(name):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(name)).casefold())


CXR_COLUMNS = {column_id(k) for k in json.loads(
    Path(__file__).with_name("configs").joinpath("cxr-draft.json").read_text(encoding="utf-8"))["findings"]}
ANSWER_COLUMNS = CXR_COLUMNS | {"other", "view", "groundtruth", "truth", "gold", "答案", "標註",
                               "標準答案", "醫師判定", "醫師標註", "分類結果", "參考答案"}
REPORT_COLUMNS = {"report", "text", "reporttext", "報告", "報告原文", "報告內容"}


def validate_mapping(key, body, role, findings=()):
    names = (column_id(key), column_id(body))
    if not all(names) or names[0] == names[1]:
        raise ValueError("INVALID_INPUT_MAPPING")
    forbidden = ANSWER_COLUMNS | {column_id(k) for k in findings}
    if any(n in forbidden or n.endswith(("label", "labels", "answer", "answers", "groundtruth", "標註", "答案"))
           for n in names):
        raise ValueError("ANSWER_COLUMN_MAPPING")
    if role == "holdout" and names[1] not in REPORT_COLUMNS:
        raise ValueError("HOLDOUT_REPORT_COLUMN_REQUIRED")


def validate_headers(columns, key, body):
    if not {key, body} <= set(columns):
        raise ValueError("MISSING_INPUT_COLUMNS")
    names = [column_id(c) for c in columns]
    if any(names.count(column_id(c)) != 1 for c in (key, body)):
        raise ValueError("AMBIGUOUS_INPUT_COLUMNS")


def normalized_hash(text):
    return digest(" ".join(unicodedata.normalize("NFKC", text).casefold().split()))


def index_reports(db, dataset, resolve):
    role = dataset.get("role", "development")
    if role not in ("development", "holdout"):
        raise ValueError("INVALID_DATASET_ROLE")
    db.execute("""CREATE TEMP TABLE IF NOT EXISTS report_audit
        (dataset TEXT, role TEXT, original TEXT, normalized TEXT)""")
    count = 0
    for shard in dataset["shards"]:
        parquet = pq.ParquetFile(resolve(shard))
        for batch in parquet.iter_batches(columns=["text", "content_hash"], batch_size=4096):
            values = []
            for row in batch.to_pylist():
                text = row["text"]
                if digest(text) != row["content_hash"]:
                    raise ValueError("REPORT_CONTENT_MISMATCH")
                values.append((dataset["dataset_id"], role, row["content_hash"], normalized_hash(text)))
            db.executemany("INSERT INTO report_audit VALUES (?,?,?,?)", values)
            count += len(values)
    if count != dataset["accepted"]:
        raise ValueError("REPORT_COUNT_MISMATCH")


def block_overlap(db, store, incoming, staging):
    """Run under the registration lock so concurrent imports cannot both pass."""
    opposite = db.execute("""SELECT manifest FROM datasets
        WHERE coalesce(json_extract(manifest,'$.role'),'development') != ?""", (incoming["role"],))
    first = opposite.fetchone()
    if first is None:
        return
    index_reports(db, incoming, lambda s: Path(staging) / Path(s["path"]).name)
    for row in chain([first], opposite):
        index_reports(db, json.loads(row[0]), store.checked_path)
    if db.execute("""SELECT 1 FROM report_audit GROUP BY normalized
                     HAVING min(role) != max(role) LIMIT 1""").fetchone():
        raise ValueError("CROSS_ROLE_REPORT_OVERLAP")


def audit(store):
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        datasets = unsafe = 0
        for row in db.execute("SELECT manifest FROM datasets"):
            data = json.loads(row[0])
            mapping = data["mapping"]
            try:
                validate_mapping(mapping["key"], mapping["body"], data.get("role", "development"))
            except ValueError:
                unsafe += 1
            index_reports(db, data, store.checked_path)
            datasets += 1
        result = dict(datasets=datasets, unsafe_mappings=unsafe, reports=0, normalization="NFKC-casefold-whitespace-v1")
        if not datasets:
            return dict(result, status="EMPTY")
        result["reports"] = db.execute("SELECT count(*) FROM report_audit").fetchone()[0]
        for column in ("original", "normalized"):
            groups = db.execute(f"""SELECT count(*), coalesce(sum(n - 1),0),
                    count(*) FILTER (WHERE datasets > 1), count(*) FILTER (WHERE roles > 1)
                FROM (SELECT count(*) n,count(distinct dataset) datasets,count(distinct role) roles
                      FROM report_audit GROUP BY {column} HAVING count(*) > 1)""").fetchone()
            result[column] = dict(zip(("duplicate_groups", "extra_rows", "cross_dataset_groups",
                                       "cross_role_groups"), groups))
        result["status"] = ("BLOCKED" if unsafe or result["normalized"]["cross_role_groups"]
                            else "REVIEW" if result["normalized"]["duplicate_groups"]
                            else "NO_DUPLICATES" if result["reports"] else "EMPTY")
        return result
