"""Offline, report-level reserve. No patient or time independence is implied."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from openpyxl import load_workbook
import pyarrow as pa
import pyarrow.parquet as pq

from cxr_exam_scope import assess, clean, projection
from dataset_audit import audit, normalized_hash
from storage import Store, hash_file


def physician_reference(folder):
    found = []
    for path in folder.glob("*.xlsx"):
        book = load_workbook(path, read_only=True)
        try:
            if "reports" not in book.sheetnames:
                continue
            rows = iter(book["reports"].rows)
            header = [clean(c.value) for c in next(rows)]
            body, view = header.index("report"), header.index("view")
            known, examples = set(), {}
            for i, row in enumerate(rows, 2):
                cell = row[body]
                if cell.data_type in ("f", "e") or not isinstance(cell.value, str) or not cell.value.strip():
                    raise ValueError("BAD_REFERENCE")
                known.add(normalized_hash(cell.value))
                if i in (58, 81):
                    examples[str(i)] = assess(row[view].value, cell.value)
            if i != 101:
                raise ValueError("REFERENCE_COUNT")
            found.append((known, examples, hash_file(path)))
        finally:
            book.close()
    if len(found) != 1:
        raise ValueError("REFERENCE_WORKBOOK_COUNT")
    return found[0]


def read_rows(path):
    book = load_workbook(path, read_only=True)
    try:
        if len(book.sheetnames) != 1:
            raise ValueError("SHEET_COUNT")
        rows = iter(book.active.rows)
        names = [clean(c.value) for c in next(rows)]
        if names[:2] not in (["view", "report"], ["view", "reports"]) or any(names[2:]):
            raise ValueError("UNEXPECTED_COLUMNS")
        for i, row in enumerate(rows, 2):
            if any(c.value is not None for c in row[2:]):
                raise ValueError("UNEXPECTED_DATA")
            if any(c.data_type in ("f", "e") for c in row[:2]):
                raise ValueError("FORMULA_OR_ERROR")
            view, text = row[0].value, row[1].value
            if not isinstance(view, (str, type(None))) or not isinstance(text, (str, type(None))):
                raise ValueError("UNEXPECTED_TYPE")
            yield i, view or "", text or ""
    finally:
        book.close()


def reserve(groups, known):
    # Keep groups intact while targeting one fifth of rows in each projection.
    totals = Counter()
    for counts in groups.values():
        totals.update(counts)
    quota = {k: n//5 for k, n in totals.items()}
    remainder = round(sum(totals.values())/5) - sum(quota.values())
    for key in sorted(totals, key=lambda k: (-(totals[k] % 5), k))[:remainder]:
        quota[key] += 1
    holdout = set()
    # Track the cumulative deficit while processing groups largest first.
    # A group of n costs n on the development side or 4*n on the reserve side.
    # Singletons fill the remaining quota in digest order, independent of row order.
    deficit = Counter()
    for key in sorted(groups, key=lambda h: (-sum(groups[h].values()), h)):
        counts = groups[key]
        deficit.update(counts)
        if key in known or any(quota[k] < n for k, n in counts.items()):
            continue
        before = sum(abs(deficit[k]) for k in counts)
        after = sum(abs(deficit[k] - 5*n) for k, n in counts.items())
        if after < before:
            holdout.add(key)
            for k, n in counts.items():
                quota[k] -= n
                deficit[k] -= 5*n
    for key in sorted(groups):
        if key not in known and key not in holdout and sum(groups[key].values()) == 1:
            k = next(iter(groups[key]))
            if quota[k]:
                holdout.add(key)
                quota[k] -= 1
    return holdout, quota


def prepare(path, reference, root, expected):
    known, examples, reference_hash = reference
    source_hash = hash_file(path)
    groups = defaultdict(Counter)
    rows, empty = [], []
    for i, view, text in read_rows(path):
        if not text.strip():
            empty.append(i)
            continue
        key = normalized_hash(text)
        groups[key][projection(view)] += 1
        rows.append((i, view, text, key))
    if len(rows) + len(empty) != expected or hash_file(path) != source_hash:
        raise ValueError("SOURCE_COUNT_OR_HASH")
    held, shortage = reserve(groups, known)
    if not held or held & known or len(held) == len(groups):
        raise ValueError("INVALID_RESERVE")
    result = dict(source_hash=source_hash, reference_hash=reference_hash, rows=expected,
                  unit="normalized-report-only", allocation="projection-deficit-v1", patient_isolation=False, temporal_isolation=False,
                  reference_examples=examples, normalized_groups=len(groups), empty_rows=empty,
                  reference_matches=sum(sum(groups[k].values()) for k in known if k in groups),
                  quota_shortfall=shortage, roles={})
    store = Store(root)
    for role in ("development", "holdout"):
        dest = root / ("inputs" if role == "development" else "holdout-inputs")
        metrics = defaultdict(Counter)
        unique = sum((k in held) == (role == "holdout") for k in groups)
        with TemporaryDirectory(dir=root) as stage:
            source = Path(stage) / "reports.csv"
            meta = Path(stage) / "scope.parquet"
            buffer = []
            schema = pa.schema([("source_key", pa.string()), ("view", pa.string()),
                                ("projection", pa.string()), ("reason", pa.string()),
                                ("sites", pa.string()), ("review", pa.bool_())])
            with source.open("x", newline="", encoding="utf-8") as out, pq.ParquetWriter(meta, schema) as writer:
                csvout = csv.writer(out)
                csvout.writerow(["source_key", "report"])
                for i, view, text, key in rows:
                    if (key in held) != (role == "holdout"):
                        continue
                    scope = assess(view, text)
                    metrics[scope["projection"]][scope["reason"]] += 1
                    csvout.writerow([str(i), text])
                    buffer.append(dict(source_key=str(i), view=view, **scope))
                    if len(buffer) >= 10000:
                        writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
                        buffer.clear()
                if buffer:
                    writer.write_table(pa.Table.from_pylist(buffer, schema=schema))
            manifest = store.import_data(source, "source_key", "report", role=role)
            count = sum(sum(c.values()) for c in metrics.values())
            if manifest["rejected"] or manifest["accepted"] != count or pq.ParquetFile(meta).metadata.num_rows != count:
                raise ValueError("IMPORT_COUNT")
            target = dest / "scope.parquet"
            meta.rename(target)
            result["roles"][role] = dict(dataset_id=manifest["dataset_id"], count=count, normalized_groups=unique,
                                         extra_rows=count-unique, scope=metrics,
                                         metadata=str(target.relative_to(root)), metadata_hash=hash_file(target))
    result["audit"] = audit(store)
    if result["audit"]["status"] == "BLOCKED" or result["audit"]["reports"] != len(rows):
        raise ValueError("AUDIT_FAILED")
    with (root / "split.json").open("x") as handle:
        json.dump(result, handle, indent=2)
    return result


if __name__ == "__main__":
    files = list(Path("data/real").glob("*.xlsx"))
    if len(files) != 1 or files[0].is_symlink():
        raise ValueError("SOURCE_WORKBOOK_COUNT")
    root = Path(mkdtemp(prefix="cxr-real-", dir="work"))
    print(root, flush=True)
    prepare(files[0], physician_reference(Path("data/physician")), root, 392984)
