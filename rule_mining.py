"""Candidate-only discovery, with original-text provenance."""
import json
import re
import sqlite3
import uuid
from contextlib import closing

import pyarrow.parquet as pq

from collections import Counter

from storage import development_manifest
from core import canonical, classify_rules, sections, validate_package


def mine(store, dataset_id, limit=100, ngram=3):
    if not 1 <= ngram <= 6 or limit < 1:
        raise ValueError("INVALID_MINING_SETTINGS")
    with closing(store.connect()) as db:
        dataset = db.execute("SELECT manifest FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if dataset is None:
        raise ValueError("UNKNOWN_DATASET")
    data = development_manifest(dataset["manifest"])
    folder = store.root / "candidates"
    folder.mkdir(exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE patterns (kind TEXT, section TEXT, pattern TEXT, occurrences INTEGER, "
                   "example TEXT, PRIMARY KEY(kind,section,pattern))")
        for shard in data["shards"]:
            for batch in pq.ParquetFile(store.checked_path(shard)).iter_batches():
                for row in batch.to_pylist():
                    report = row["text"]
                    for section, start, end in sections(report):
                        for sentence in re.finditer(r"[^.!?\n]+", report[start:end]):
                            raw = sentence[0]
                            text = raw.strip()
                            if not text:
                                continue
                            offset = start + sentence.start() + len(raw) - len(raw.lstrip())
                            evidence = canonical(dict(report_id=row["report_id"], start=offset,
                                                      end=offset + len(text)))
                            normalized = re.sub(r"\b\d+(?:[.,]\d+)?\b", "[NUMBER]", text.casefold())
                            words = re.findall(r"\[NUMBER\]|[\w'-]+", normalized)
                            candidates = [("sentence", normalized)]
                            candidates.extend(("ngram", " ".join(words[index:index + ngram]))
                                              for index in range(len(words) - ngram + 1))
                            db.executemany("""INSERT INTO patterns VALUES (?, ?, ?, 1, ?)
                                ON CONFLICT(kind,section,pattern)
                                DO UPDATE SET occurrences=occurrences+1""",
                                ((kind, section, pattern, evidence) for kind, pattern in candidates))
        records = db.execute("SELECT * FROM patterns ORDER BY occurrences DESC,kind,section,pattern LIMIT ?",
                             (limit,)).fetchall()
    output = path.with_suffix(".json")
    output.write_text(canonical(dict(dataset_id=dataset_id, status="CANDIDATE",
        patterns=[dict(kind=kind, section=section, text=pattern, count=count, evidence=json.loads(example))
                  for kind, section, pattern, count, example in records])), encoding="utf-8")
    return output


def backtest(store, dataset_id, package, sample_size=50):
    """Count candidate matches and collect bounded provenance for review."""
    validate_package(package)
    with closing(store.connect()) as db:
        row = db.execute("SELECT manifest FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if row is None:
        raise ValueError("UNKNOWN_DATASET")
    counts, samples = Counter(), []
    for shard in development_manifest(row[0])["shards"]:
        for batch in pq.ParquetFile(store.checked_path(shard)).iter_batches():
            for report in batch.to_pylist():
                counts["reports"] += 1
                for finding, decision in classify_rules(report["text"], package).items():
                    reason = decision["reason_code"]
                    counts[reason] += 1
                    counts.update(f"rule:{rule_id}" for rule_id in decision["rule_ids"])
                    if reason in ("RULE_MATCH", "RULE_CONFLICT") and len(samples) < sample_size:
                        samples.append(dict(report_id=report["report_id"], finding_id=finding, **decision))
    return dict(status="CANDIDATE", dataset_id=dataset_id, counts=dict(counts), review_samples=samples)
