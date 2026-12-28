"""Local technical evidence. Only the explicit CLI audit reads report shards."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

from core import canonical, digest
from dataset_audit import audit
from storage import Store


def versions(root):
    result = {"development": {}, "holdout": {}}
    path = root / "state.sqlite"
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for (raw,) in db.execute("SELECT manifest FROM datasets"):
                data = json.loads(raw)
                if not isinstance(data, dict) or type(data.get("accepted")) is not int or data["accepted"] < 0:
                    raise ValueError("INVALID_DATASET_MANIFEST")
                role = data.get("role", "development")
                if role not in result:
                    raise ValueError("INVALID_DATASET_ROLE")
                result[role][digest(raw)] = data["accepted"]
    return result


def receipt_path(root, identity):
    return root / "validation-audits" / f"{identity}.json"


def generate(store):
    # Keep registration stable while the existing auditor reads via its own connection.
    with closing(store.connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        datasets = versions(store.root)
        summary = audit(store)
    receipt = dict(format="dataset-audit/1", datasets=datasets, summary=summary)
    payload = canonical(receipt)
    identity = digest(payload)
    path = receipt_path(store.root, identity)
    path.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staging = Path(temp.name)
        temp.write(payload.encode())
    try:
        try:
            path.hardlink_to(staging)
        except FileExistsError:
            if path.read_text() != payload:
                raise ValueError("AUDIT_CONTENT_MISMATCH")
    finally:
        staging.unlink(missing_ok=True)
    return identity, summary["status"]


def matches(receipt, identity, datasets):
    summary = receipt.get("summary")
    return (all(any(group.values()) for group in datasets.values())
            and digest(canonical(receipt)) == identity and receipt.get("format") == "dataset-audit/1"
            and receipt.get("datasets") == datasets and isinstance(summary, dict)
            and summary.get("status") == "NO_DUPLICATES" and summary.get("unsafe_mappings") == 0
            and summary.get("datasets") == sum(map(len, datasets.values()))
            and summary.get("reports") == sum(sum(group.values()) for group in datasets.values())
            and all(isinstance(summary.get(k), dict) and summary[k].get("duplicate_groups") == 0
                    for k in ("original", "normalized")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(os.environ.get("CLINICAL_WORK", "work")))
    parser.add_argument("--audit", required=True, action="store_true", help="Scan all registered shards")
    args = parser.parse_args()
    if not (args.root / "state.sqlite").is_file():
        parser.error("Missing workspace database")
    identity, status = generate(Store(args.root))
    print(json.dumps(dict(duplicate_audit=identity, status=status)))
