"""Streaming ingestion and SQLite-authorized Parquet commits."""
import csv
import hashlib
import json
import os
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from core import canonical, digest
from dataset_audit import block_overlap

REPORT_SCHEMA = pa.schema([(key, pa.string()) for key in ("report_id", "source_key", "text", "content_hash")])
EVIDENCE = pa.struct([("start", pa.int64()), ("end", pa.int64()), ("section", pa.string()), ("source", pa.string())])
RESULT_SCHEMA = pa.schema([
    *( (key, pa.string()) for key in (
        "job_id", "report_id", "finding_id", "label", "decision_status", "source", "reason_code",
        "model_revision", "rule_version", "prompt_version", "review_status", "candidate_label")),
    ("rule_ids", pa.list_(pa.string())), ("evidence", pa.list_(EVIDENCE)), ("processing_ms", pa.float64()),
])
DDL = """
CREATE TABLE IF NOT EXISTS datasets (id TEXT PRIMARY KEY, manifest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS packages (hash TEXT PRIMARY KEY, department TEXT, version TEXT,
                                    payload TEXT, publisher TEXT, status TEXT, UNIQUE(department,version));
CREATE TABLE IF NOT EXISTS rule_index (package_hash TEXT, finding TEXT, rule_id TEXT, payload TEXT,
                                       PRIMARY KEY(package_hash,finding,rule_id));
CREATE VIRTUAL TABLE IF NOT EXISTS examples_fts USING fts5(package_hash UNINDEXED, finding UNINDEXED, example);
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, manifest TEXT NOT NULL, status TEXT NOT NULL,
                                 created TEXT NOT NULL, updated TEXT NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS units (job_id TEXT, unit INTEGER, shard TEXT, offset INTEGER, size INTEGER,
                                  owner TEXT, expires REAL, generation INTEGER DEFAULT 0,
                                  PRIMARY KEY(job_id,unit));
CREATE TABLE IF NOT EXISTS commits (job_id TEXT, unit INTEGER, stage TEXT, path TEXT UNIQUE, hash TEXT,
                                    rows INTEGER, stats TEXT, committed TEXT, PRIMARY KEY(job_id,unit,stage));
CREATE TABLE IF NOT EXISTS review_events (
    job_id TEXT NOT NULL, report_id TEXT NOT NULL, finding_id TEXT NOT NULL, version INTEGER NOT NULL,
    action TEXT NOT NULL, previous_label TEXT, label TEXT NOT NULL, reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL, created TEXT NOT NULL, package_hash TEXT NOT NULL,
    PRIMARY KEY(job_id, report_id, finding_id, version));
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, payload TEXT NOT NULL);
"""


DATASET_ROLES = ("development", "holdout")


def development_datasets(db):
    return db.execute("""SELECT id,manifest FROM datasets
        WHERE json_type(manifest,'$.role') IS NULL OR json_extract(manifest,'$.role')='development'""")


def development_manifest(payload):
    data = json.loads(payload)
    if data.get("role", "development") != "development":
        raise ValueError("DEVELOPMENT_DATASET_REQUIRED")
    return data


def check_source_role(db, source_hash, role):
    for row in db.execute("SELECT manifest FROM datasets WHERE json_extract(manifest, '$.source_hash')=?",
                          (source_hash,)):
        if json.loads(row[0]).get("role", "development") != role:
            raise ValueError("DATASET_ROLE_CONFLICT")


def now():
    return datetime.now(timezone.utc).isoformat()


def hash_file(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_parquet(path, rows, schema):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("xb") as handle:
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    if os.name == "posix":
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    return hash_file(path)


def mapped_rows(path, key, body):
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not {key, body} <= set(reader.fieldnames or []):
                raise ValueError("MISSING_INPUT_COLUMNS")
            yield from ((row[key], row[body]) for row in reader)
    elif suffix == ".parquet":
        parquet = pq.ParquetFile(path)
        if not {key, body} <= set(parquet.schema_arrow.names):
            raise ValueError("MISSING_INPUT_COLUMNS")
        for batch in parquet.iter_batches(columns=[key, body]):
            yield from ((row[key], row[body]) for row in batch.to_pylist())
    elif suffix == ".xlsx":
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = workbook.active.values
            columns = next(rows, ())
            if not {key, body} <= set(columns):
                raise ValueError("MISSING_INPUT_COLUMNS")
            yield from ((row[columns.index(key)], row[columns.index(body)]) for row in rows)
        finally:
            workbook.close()
    else:
        raise ValueError("UNSUPPORTED_INPUT")


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)

    def connect(self):
        db = sqlite3.connect(self.root / "state.sqlite", timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def import_data(self, path, key, body, shard_size=10_000, *, role="development"):
        if role not in DATASET_ROLES:
            raise ValueError("INVALID_DATASET_ROLE")
        if shard_size < 1 or key == body:
            raise ValueError("INVALID_INPUT_MAPPING")
        path = Path(path)
        source_hash = hash_file(path)
        mapping = dict(version="text-columns/1", key=key, body=body)
        dataset_id = digest(canonical([source_hash, mapping, shard_size, path.suffix.lower()]))
        # Each concurrent import writes a separate generation; only one can register.
        generation = self.root / ("inputs" if role == "development" else "holdout-inputs") / uuid.uuid4().hex
        manifest = dict(dataset_id=dataset_id, source_hash=source_hash, mapping=mapping, role=role,
                        shards=[], accepted=0, rejected=0, errors={})
        buffer, reasons = [], Counter()

        def flush():
            file = generation / f"{len(manifest['shards']):06}.parquet"
            fingerprint = write_parquet(Path(staging) / file.name, buffer, REPORT_SCHEMA)
            manifest["shards"].append(dict(path=file.relative_to(self.root).as_posix(),
                                           hash=fingerprint, rows=len(buffer)))
            buffer.clear()

        with closing(self.connect()) as db, TemporaryDirectory(dir=self.root, prefix=".import-") as staging:
            check_source_role(db, source_hash, role)
            existing = db.execute("SELECT manifest FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if existing:
                data = json.loads(existing[0])
                if data.get("role", "development") != role:
                    raise ValueError("DATASET_ROLE_CONFLICT")
                return data
            db.execute("CREATE TEMP TABLE seen (key TEXT PRIMARY KEY)")
            for source_key, report in mapped_rows(path, key, body):
                if not isinstance(source_key, str) or not source_key.strip():
                    reasons["SOURCE_KEY_MUST_BE_TEXT"] += 1
                elif not isinstance(report, str) or not report.strip():
                    reasons["EMPTY_OR_NON_TEXT_REPORT"] += 1
                elif not db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (source_key,)).rowcount:
                    reasons["DUPLICATE_SOURCE_KEY"] += 1
                else:
                    buffer.append(dict(report_id=digest(canonical([dataset_id, source_key])),
                                       source_key=source_key, text=report, content_hash=digest(report)))
                    manifest["accepted"] += 1
                    if len(buffer) == shard_size:
                        flush()
            if buffer:
                flush()
            if hash_file(path) != source_hash:
                raise ValueError("SOURCE_CHANGED_DURING_IMPORT")
            manifest.update(rejected=sum(reasons.values()), errors=dict(reasons))
            db.commit()  # End the temporary deduplication transaction before locking registration.
            with db:
                db.execute("BEGIN IMMEDIATE")
                check_source_role(db, source_hash, role)
                if not db.execute("SELECT 1 FROM datasets WHERE id=?", (dataset_id,)).fetchone():
                    block_overlap(db, self, manifest, staging)
                    if manifest["shards"]:
                        generation.parent.mkdir(exist_ok=True)
                        Path(staging).rename(generation)
                    db.execute("INSERT INTO datasets VALUES (?,?)", (dataset_id, canonical(manifest)))
            return json.loads(db.execute("SELECT manifest FROM datasets WHERE id=?", (dataset_id,)).fetchone()[0])

    def job(self, job_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ValueError("UNKNOWN_JOB")
            return dict(row)

    def snapshot(self, job_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            return self._snapshot(db, job_id)

    def review_snapshot(self, job_id, finding):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            snapshot = self._snapshot(db, job_id)
            events = db.execute("""SELECT * FROM review_events WHERE job_id=?
                AND (? IS NULL OR finding_id=?) ORDER BY report_id,finding_id,version""",
                (job_id, finding, finding))
            return snapshot, [dict(event) for event in events]

    @staticmethod
    def _snapshot(db, job_id):
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job is None:
            raise ValueError("UNKNOWN_JOB")
        commits = db.execute("SELECT * FROM commits WHERE job_id=? AND stage='FINAL' ORDER BY unit",
                             (job_id,)).fetchall()
        return dict(job), [dict(row) for row in commits], now()

    def checked_path(self, record):
        path = self.root / record["path"]
        if not path.is_file() or hash_file(path) != record["hash"]:
            raise ValueError("REGISTERED_FILE_HASH_MISMATCH")
        return path

    def results(self, job_id, snapshot=None):
        _, commits, _ = snapshot or self.snapshot(job_id)
        for commit in commits:
            for batch in pq.ParquetFile(self.checked_path(commit)).iter_batches():
                yield from batch.to_pylist()

    def report_text(self, job_id, report_id):
        """Read a single original report from the job's pinned input dataset."""
        manifest = json.loads(self.job(job_id)["manifest"])
        with closing(self.connect()) as db:
            dataset = db.execute("SELECT manifest FROM datasets WHERE id=?",
                                 (manifest["dataset_id"],)).fetchone()
        if not dataset or digest(dataset[0]) != manifest["dataset_hash"]:
            raise ValueError("INPUT_MANIFEST_MISMATCH")
        for shard in json.loads(dataset[0])["shards"]:
            table = pq.read_table(self.checked_path(shard), columns=["text", "content_hash"],
                                  filters=[("report_id", "=", report_id)])
            if len(table):
                row, = table.to_pylist()
                if digest(row["text"]) != row["content_hash"]:
                    raise ValueError("REPORT_CONTENT_MISMATCH")
                return row["text"]
        raise ValueError("REPORT_NOT_FOUND")

    def query(self, job_id, finding=None, limit=100, *, offset=0):
        """Query a frozen set of registered shards with DuckDB."""
        import duckdb

        if not 1 <= limit <= 10_000 or type(offset) is not int or offset < 0:
            raise ValueError("INVALID_QUERY_LIMIT")
        _, commits, _ = self.snapshot(job_id)
        if not commits:
            return [], []
        paths = [str(self.checked_path(commit)) for commit in commits]
        with closing(duckdb.connect(config={"autoload_known_extensions": False,
                                           "autoinstall_known_extensions": False})) as db:
            filtered = db.sql("""SELECT * FROM read_parquet(?)
                WHERE (? IS NULL OR finding_id = ?)
                ORDER BY report_id, finding_id LIMIT ? OFFSET ?""",
                params=[paths, finding, finding, limit, offset])
            names = filtered.columns
            rows = [dict(zip(names, values)) for values in filtered.fetchall()]
            counts = db.sql("""SELECT finding_id, label, decision_status, count(*) AS count
                FROM read_parquet(?) GROUP BY ALL ORDER BY finding_id,label,decision_status""",
                params=[paths])
            names = counts.columns
            return rows, [dict(zip(names, values)) for values in counts.fetchall()]

    def review_labels(self, job_id, finding):
        fingerprint = json.loads(self.job(job_id)["manifest"])["package_hash"]
        with closing(self.connect()) as db:
            row = db.execute("SELECT payload FROM packages WHERE hash=?", (fingerprint,)).fetchone()
        if not row or digest(row[0]) != fingerprint:
            raise ValueError("PACKAGE_HASH_MISMATCH")
        package = json.loads(row[0])
        if finding in package.get("derived", {}):
            return ["POSITIVE", "NEGATIVE"]
        return package["findings"][finding]["labels"]

    def review_history(self, job_id, report_id, finding):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("""SELECT * FROM review_events
                WHERE job_id=? AND report_id=? AND finding_id=? ORDER BY version""",
                (job_id, report_id, finding))]

    def save_review(self, job_id, report_id, finding, *, expected_version, reviewer,
                    rationale, action, label=None):
        if (type(expected_version) is not int or expected_version < 0
                or action not in ("accept", "manual")
                or not all(isinstance(v, str) and v.strip() for v in (reviewer, rationale))):
            raise ValueError("INVALID_REVIEW")
        job, commits, _ = self.snapshot(job_id)
        key = (job_id, report_id, finding)
        for commit in commits:
            matches = pq.read_table(self.checked_path(commit),
                filters=[("job_id", "=", job_id), ("report_id", "=", report_id),
                         ("finding_id", "=", finding)])
            if len(matches):
                original, = matches.to_pylist()
                break
        else:
            raise ValueError("UNKNOWN_RESULT")
        if original["decision_status"] not in ("NEEDS_REVIEW", "UNRESOLVED"):
            raise ValueError("NOT_REVIEWABLE")
        if action == "accept":
            label = original["candidate_label"]
        if label not in self.review_labels(job_id, finding):
            raise ValueError("INVALID_REVIEW_LABEL")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("""SELECT version,label FROM review_events
                WHERE job_id=? AND report_id=? AND finding_id=? ORDER BY version DESC LIMIT 1""",
                key).fetchone()
            if (previous["version"] if previous else 0) != expected_version:
                raise ValueError("STALE_REVIEW")
            before = previous["label"] if previous else original["label"]
            db.execute("""INSERT INTO review_events
                (job_id,report_id,finding_id,version,action,previous_label,label,reviewer,
                 rationale,created,package_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (*key, expected_version + 1, action, before, label, reviewer.strip(),
                 rationale.strip(), now(), json.loads(job["manifest"])["package_hash"]))
        return expected_version + 1

    def review_item(self, job_id, *, finding=None, status=None, reason=None, offset=0, reviewed=False):
        """Count and select within one verified FINAL snapshot, never the live input files."""
        import duckdb

        if status not in (None, "NEEDS_REVIEW", "UNRESOLVED") or type(offset) is not int or offset < 0:
            raise ValueError("INVALID_REVIEW_FILTER")
        job, commits, stamp = self.snapshot(job_id)
        result = dict(snapshot_at=stamp, job_status=job["status"], reports=0, fields=0,
                      pending=0, unresolved=0, exhausted=0, row=None)
        if not commits:
            return result
        paths = [str(self.checked_path(c)) for c in commits]
        with closing(duckdb.connect(config={"autoload_known_extensions": False,
                                           "autoinstall_known_extensions": False})) as db:
            with closing(self.connect()) as conn:
                versions = conn.execute("""SELECT report_id,finding_id,max(version) FROM review_events
                    WHERE job_id=? GROUP BY report_id,finding_id""", (job_id,)).fetchall()
            db.register("revisions", pa.table({
                "report_id": pa.array([r[0] for r in versions], type=pa.string()),
                "finding_id": pa.array([r[1] for r in versions], type=pa.string()),
                "version": pa.array([r[2] for r in versions], type=pa.int64())}))
            selected = db.sql("""SELECT original.*, coalesce(version, 0) AS review_version
                FROM read_parquet(?) AS original LEFT JOIN revisions USING (report_id, finding_id)
                WHERE decision_status IN ('NEEDS_REVIEW', 'UNRESOLVED')
                  AND (? IS NULL OR finding_id = ?)
                  AND (? IS NULL OR decision_status = ?)
                  AND (? IS NULL OR reason_code = ?) AND (version IS NOT NULL) = ?""",
                params=[paths, finding, finding, status, status, reason, reason, reviewed])
            counts = selected.aggregate("""count(distinct report_id), count(*),
                count(*) FILTER (WHERE decision_status = 'NEEDS_REVIEW'),
                count(*) FILTER (WHERE decision_status = 'UNRESOLVED'),
                count(*) FILTER (WHERE reason_code = 'MODEL_RETRY_EXHAUSTED')""").fetchall()[0]
            result.update(zip(("reports", "fields", "pending", "unresolved", "exhausted"), counts))
            if offset < result["fields"]:
                item = selected.order("""CASE WHEN reason_code = 'MODEL_RETRY_EXHAUSTED' THEN 0
                    WHEN decision_status = 'NEEDS_REVIEW' THEN 1 ELSE 2 END,
                    report_id, finding_id""").limit(1, offset)
                result["row"] = dict(zip(item.columns, item.fetchall()[0]))
        return result

    def export(self, job_id, target, finding=None):
        target = Path(target)
        suffix = target.suffix.lower()
        if suffix not in (".csv", ".parquet", ".xlsx"):
            raise ValueError("UNSUPPORTED_EXPORT")
        snapshot = self.snapshot(job_id)
        job, _, stamp = snapshot
        metadata = dict(snapshot_at=stamp, incomplete=job["status"] != "COMPLETED",
                        job_fingerprint=digest(job["manifest"]), job_status=job["status"])
        schema = RESULT_SCHEMA.append(pa.field("snapshot_at", pa.string())).append(pa.field("incomplete", pa.bool_()))
        schema = schema.append(pa.field("job_fingerprint", pa.string())).append(pa.field("job_status", pa.string()))
        rows = ({**row, **metadata} for row in self.results(job_id, snapshot)
                if finding is None or row["finding_id"] == finding)
        temporary = target.with_name(f".{uuid.uuid4().hex}{suffix}")
        try:
            if suffix == ".parquet":
                with pq.ParquetWriter(temporary, schema, metadata_collector=[]) as writer:
                    writer.add_key_value_metadata({key: str(value) for key, value in metadata.items()})
                    pending = []
                    for row in rows:
                        pending.append(row)
                        if len(pending) == 5_000:
                            writer.write_table(pa.Table.from_pylist(pending, schema=schema))
                            pending.clear()
                    if pending:
                        writer.write_table(pa.Table.from_pylist(pending, schema=schema))
            else:
                def values(row):
                    return [canonical(row[key]) if isinstance(row[key], list) else row[key]
                            for key in schema.names]

                if suffix == ".csv":
                    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
                        writer = csv.writer(handle)
                        writer.writerow(schema.names)
                        writer.writerows(map(values, rows))
                else:
                    from openpyxl import Workbook
                    if not finding:
                        raise ValueError("EXCEL_REQUIRES_FINDING_FILTER")
                    workbook = Workbook(write_only=True)
                    sheet = workbook.create_sheet("Results")
                    sheet.append(schema.names)
                    try:
                        for index, row in enumerate(rows, 1):
                            if index >= 1_048_576:
                                raise ValueError("EXCEL_ROW_LIMIT")
                            sheet.append(values(row))
                        workbook.save(temporary)
                    finally:
                        if not sheet.closed:
                            sheet.close()
                        workbook.close()
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return metadata
