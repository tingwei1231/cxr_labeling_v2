"""Keep synthetic report versions separate from group-level draft annotations."""
import csv
import json
import re
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

from core import canonical, digest
from physician import SCHEMA

# Literal search aids for browsing examples only. No decision is inferred.
SEARCH = {
    "no_abnormalities": r"\bnormal\b|unremarkable|no (?:active|acute|significant) (?:disease|abnormal|cardiopulmonary)",
    "atelectasis": "atelect", "cardiomegaly": "cardiomegal|heart size",
    "consolidation": "consolidat", "edema": "edema", "effusion": "effusion",
    "emphysema": "emphysem", "fibrosis": "fibro", "hernia": "hernia",
    "infiltration": "infiltrat", "mass": r"\bmass", "nodule": "nodul",
    "pleural_thickening": "pleural thickening", "pneumonia": "pneumonia",
    "pneumothorax": "pneumothorax", "tuberculosis": r"tuberc|\bTB\b",
}


def records(path, sheet, columns):
    with closing(load_workbook(path, read_only=True)) as book:
        if sheet not in book.sheetnames:
            raise ValueError(f"MISSING_SHEET {sheet}")
        rows = iter(book[sheet].rows)
        header = ["_".join(str(c.value or "").lower().split()) for c in next(rows, ())]
        for name in columns:
            if header.count(name) != 1:
                raise ValueError(f"MISSING_OR_DUPLICATE_COLUMN {name}")
        indices = {name: header.index(name) for name in columns}
        for line, cells in enumerate(rows, 2):
            if all(c.value is None for c in cells):
                continue
            row = {}
            for name, i in indices.items():
                cell = cells[i]
                if cell.data_type in ("f", "e") or cell.value is None or not str(cell.value).strip():
                    raise ValueError(f"INVALID_CELL {sheet} {line} {name}")
                row[name] = cell.value
            key = row.pop("graphno")
            if type(key) not in (str, int):
                raise ValueError(f"INVALID_GRAPHNO {sheet} {line}")
            yield str(key).strip(), row


def prepare_samples(store, reports, draft):
    targets = set(json.loads(SCHEMA.read_text())["findings"]) - {"other"}
    if targets != SEARCH.keys():
        raise ValueError("CXR_TARGET_MISMATCH")
    groups = defaultdict(list)
    inputs = []
    for key, row in records(reports, "reports", ["graphno", "report"]):
        text = row["report"]
        if not isinstance(text, str):
            raise ValueError("INVALID_REPORT")
        source = digest(canonical([key, len(groups[key])]))
        groups[key].append(source)
        inputs.append((source, text))
    annotations = {}
    for key, row in records(draft, "最終標籤", ["graphno", *SEARCH]):
        if key in annotations:
            raise ValueError("DUPLICATE_DRAFT_GRAPHNO")
        annotations[key] = row
    if not groups or groups.keys() != annotations.keys():
        raise ValueError("GRAPHNO_MISMATCH")

    examples = {}
    for name, pattern in SEARCH.items():
        hits = {}
        for source, report in inputs:
            for line in report.splitlines():
                sentence = line.strip()
                if re.search(pattern, sentence, re.I):
                    hits.setdefault(sentence, source)
        examples[name] = [dict(source_key=hits[s], sentence=s) for s in list(hits)[:5]]

    with TemporaryDirectory(dir=store.root) as tmp:
        path = Path(tmp) / "input.csv"
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["source_key", "report"])
            writer.writerows(inputs)
        manifest = store.import_data(path, "source_key", "report")
    if manifest["accepted"] != len(inputs):
        raise ValueError("INCOMPLETE_IMPORT")
    data = [dict(graphno=k, source_keys=v, draft_values=annotations[k]) for k, v in groups.items()]
    folder = store.root / "references" / manifest["dataset_id"] / digest(canonical([data, examples]))
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in [("groups.jsonl", "".join(canonical(r) + "\n" for r in data)),
                          ("examples.json", json.dumps(examples, ensure_ascii=False, indent=2))]:
        path = folder / name
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise ValueError("REFERENCE_MISMATCH")
        path.write_text(content, encoding="utf-8")
    return dict(dataset_id=manifest["dataset_id"], reports=len(inputs), groups=len(groups),
                multiple_versions=sum(len(v) > 1 for v in groups.values()),
                references=str(folder), examples={k: len(v) for k, v in examples.items()})
