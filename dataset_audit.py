"""Local aggregate checks over registered report shards. No gold or model access."""
import json
import unicodedata
from contextlib import closing
from itertools import chain
from pathlib import Path

import pyarrow.parquet as pq

from core import digest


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
        datasets = 0
        for row in db.execute("SELECT manifest FROM datasets"):
            index_reports(db, json.loads(row[0]), store.checked_path)
            datasets += 1
        result = dict(datasets=datasets, reports=0, normalization="NFKC-casefold-whitespace-v1")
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
        result["status"] = ("BLOCKED" if result["normalized"]["cross_role_groups"]
                            else "REVIEW" if result["normalized"]["duplicate_groups"]
                            else "NO_DUPLICATES" if result["reports"] else "EMPTY")
        return result
