"""Prepare local CXR inputs and separate physician reference files."""
import csv
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
from openpyxl import load_workbook

from core import canonical
from storage import hash_file

SCHEMA = Path(__file__).with_name("configs") / "cxr-draft.json"
LABEL_MAP = {1: "POSITIVE", 0: "NEGATIVE", -1: "UNCERTAIN"}


def read_cases(path, findings):
    cases = {}
    with closing(load_workbook(path, read_only=True, data_only=False)) as book:
        if "reports" not in book.sheetnames:
            raise ValueError("MISSING_REPORTS_SHEET")
        rows = iter(book["reports"].rows)
        names = ["_".join(str(c.value or "").lower().split()) for c in next(rows, ())]
        required = ["idcode", "report", "view", "other", *findings]
        for name in required:
            if names.count(name) != 1:
                raise ValueError(f"MISSING_OR_DUPLICATE_COLUMN {name}")
        for line, cells in enumerate(rows, 2):
            if all(c.value is None for c in cells):
                continue
            if any(c.data_type in ("f", "e") for c in cells):
                raise ValueError(f"FORMULA_OR_ERROR row {line}")
            row = dict(zip(names, (c.value for c in cells)))
            key = row["idcode"]
            if type(key) not in (int, str) or not str(key).strip():
                raise ValueError(f"INVALID_ID row {line}")
            key = str(key).strip()
            if key in cases:
                raise ValueError(f"DUPLICATE_ID row {line}")
            if not isinstance(row["report"], str) or not row["report"].strip():
                raise ValueError(f"INVALID_REPORT row {line}")
            for name in findings:
                if type(row[name]) is not int or row[name] not in LABEL_MAP:
                    raise ValueError(f"INVALID_LABEL row {line} {name}")
            if any(type(row[k]) not in (str, int, float, type(None)) for k in ("view", "other")):
                raise ValueError(f"INVALID_METADATA row {line}")
            cases[key] = row
    if not cases:
        raise ValueError("EMPTY_REPORTS")
    return cases


def prepare(store, path):
    findings = [k for k in json.loads(SCHEMA.read_text())["findings"] if k != "other"]
    fingerprint = hash_file(path)
    cases = read_cases(path, findings)
    if hash_file(path) != fingerprint:
        raise ValueError("SOURCE_CHANGED_DURING_IMPORT")
    with TemporaryDirectory(dir=store.root) as tmp:
        source = Path(tmp) / "reports.csv"
        with source.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source_key", "report"])
            writer.writerows((k, v["report"]) for k, v in cases.items())
        manifest = store.import_data(source, "source_key", "report")
    ids = {}
    for shard in manifest["shards"]:
        file = store.root / shard["path"]
        if hash_file(file) != shard["hash"]:
            raise ValueError("INPUT_HASH_MISMATCH")
        for row in pq.read_table(file, columns=["source_key", "report_id"]).to_pylist():
            ids[row["source_key"]] = row["report_id"]
    if ids.keys() != cases.keys() or len(set(ids.values())) != len(cases):
        raise ValueError("REPORT_ID_MISMATCH")
    dataset = manifest["dataset_id"]
    dest = store.root / "references" / dataset / fingerprint
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "files"
        stage.mkdir(mode=0o700)
        with (stage / "gold.csv").open("w", newline="", encoding="utf-8") as gold, (
            stage / "metadata.jsonl"
        ).open("w", encoding="utf-8") as metadata:
            writer = csv.writer(gold)
            writer.writerow(["report_id", "finding_id", "label"])
            for key, row in cases.items():
                writer.writerows((ids[key], name, LABEL_MAP[row[name]]) for name in findings)
                metadata.write(canonical(dict(report_id=ids[key], view=row["view"], other=row["other"])) + "\n")
        if dest.exists():
            if any(hash_file(f) != hash_file(dest / f.name) for f in stage.iterdir()):
                raise ValueError("REFERENCE_MISMATCH")
        else:
            stage.rename(dest)
    return dict(dataset_id=dataset, reports=len(ids), gold_rows=len(ids) * len(findings),
                gold=str(dest / "gold.csv"), metadata=str(dest / "metadata.jsonl"))
