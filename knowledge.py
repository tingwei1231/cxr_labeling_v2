import json
from pathlib import Path

import yaml

from core import canonical, digest, validate_package


def load_package(path):
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            package = {}
            for index, (key, value) in enumerate(workbook["Package"].iter_rows(
                    min_row=2, max_col=2, values_only=True), 2):
                if not key:
                    continue
                if key in package:
                    raise ValueError(f"Package!A{index}: duplicate field")
                try:
                    package[key] = json.loads(value) if key in ("findings", "rules") else value
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"Package!B{index}: invalid JSON") from exc
        finally:
            workbook.close()
        return validate_package(package)
    return validate_package(yaml.safe_load(path.read_text(encoding="utf-8-sig")))


def publish(db, package, publisher):
    validate_package(package)
    if not publisher.strip():
        raise ValueError("publisher required")
    # Clinical publication requires an approved schema and migration process.
    if package["purpose"] != "synthetic":
        raise ValueError("CLINICAL_PUBLICATION_PENDING_APPROVAL")
    payload = canonical(package)
    fingerprint = digest(payload)
    with db:
        db.execute("INSERT OR IGNORE INTO packages VALUES (?, ?, ?, ?, ?, 'PUBLISHED')",
                   (fingerprint, package["department"], package["version"], payload, publisher))
        row = db.execute("SELECT hash,status FROM packages WHERE department=? AND version=?",
                         (package["department"], package["version"])).fetchone()
        if row["hash"] != fingerprint:
            raise ValueError("PACKAGE_VERSION_ALREADY_EXISTS")
        if row["status"] != "PUBLISHED":
            raise ValueError("PACKAGE_RETIRED")
        for rule in package["rules"]:
            db.execute("INSERT OR IGNORE INTO rule_index VALUES (?, ?, ?, ?)",
                       (fingerprint, rule["finding"], rule["id"], canonical(rule)))
        if not db.execute("SELECT 1 FROM examples_fts WHERE package_hash=? LIMIT 1", (fingerprint,)).fetchone():
            for finding, config in package["findings"].items():
                db.executemany("INSERT INTO examples_fts VALUES (?,?,?)",
                               ((fingerprint, finding, example) for example in config.get("examples", [])))
    return fingerprint


def retrieve(db, fingerprint, targets):
    return {finding: [json.loads(row[0]) for row in db.execute(
        "SELECT payload FROM rule_index WHERE package_hash=? AND finding=? ORDER BY rule_id",
        (fingerprint, finding))] for finding in targets}


def retire(db, fingerprint):
    with db:
        if not db.execute("UPDATE packages SET status='RETIRED' WHERE hash=? AND status='PUBLISHED'",
                          (fingerprint,)).rowcount:
            raise ValueError("UNKNOWN_PUBLISHED_PACKAGE")


def representative_examples(db, fingerprint, finding, query, limit=5):
    # Quote tokens so report text cannot supply FTS operators.
    import re
    tokens = re.findall(r"\w+", query)[:24]
    if not tokens:
        return []
    expression = " OR ".join(f'"{token}"' for token in tokens)
    return [row[0] for row in db.execute("""SELECT example FROM examples_fts
        WHERE examples_fts MATCH ? AND package_hash=? AND finding=?
        ORDER BY rank LIMIT ?""", (expression, fingerprint, finding, limit))]
