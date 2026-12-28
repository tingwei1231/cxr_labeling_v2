import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core import canonical, digest
from validation_freeze import freeze
from storage import Store
from validation_evidence import generate, receipt_path, versions
from validation_preflight import inventory
from validation_preflight import FIELDS, inspect_readiness


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "validation-evidence.json"

    def check(self, record):
        self.path.write_text(json.dumps(record))
        result = inspect_readiness(self.root)
        self.assertEqual(result["status"], "BLOCKED")
        return result["blockers"]

    def fixture(self, adapter="local"):
        scope = {key: digest(key) for key in FIELDS}
        store = Store(self.root)
        for role in ("development", "holdout"):
            data = self.root / f"{role}.csv"
            data.write_text(f"id,report\nkey,Private {role} text\n")
            manifest = store.import_data(data, "id", "report", role=role)
            scope[role] = digest(canonical(manifest))
        scope["duplicate_audit"], status = generate(store)
        self.assertEqual(status, "NO_DUPLICATES")
        scope["freeze"] = freeze(self.root, dict(format="validation-freeze/1",
                                                kind="worker", adapter=adapter))
        return dict(scope, format="formal-evidence/1", synthetic_only=False,
                    approval=dict(decision="approved", scope=digest(canonical(scope)),
                                  evidence=digest("fixture")))

    def test_absent_read_only(self):
        result = inspect_readiness(self.root)
        self.assertEqual(set(result["blockers"]), set(FIELDS) | {"approval", "authority", "runner"})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_synthetic_and_invalid_records(self):
        for record in [dict(status="PASS", synthetic_only=True),
                       dict(self.fixture(), synthetic_only=True), []]:
            self.assertIn("record", self.check(record))
        for raw in ['{', '{"x":1,"x":2}']:
            self.path.write_text(raw)
            self.assertIn("record", inspect_readiness(self.root)["blockers"])

    def test_local_claims_never_authorize_and_scope_change_voids_approval(self):
        record = self.fixture()
        self.assertEqual(set(self.check(record)), {"authority", "runner"})
        for key in FIELDS:
            with self.subTest(key=key):
                self.assertIn("approval", self.check(dict(record, **{key: digest("changed")})))
        self.assertIn("holdout", self.check(dict(record, holdout=record["development"])))

    def test_fixed_missing_and_modified_snapshot(self):
        self.assertIn("freeze", self.check(self.fixture("fixed")))
        record = self.fixture()
        path = self.root / "validation-freezes" / (record["freeze"] + ".json")
        path.write_text("{}")
        self.assertIn("freeze", self.check(record))
        path.unlink()
        self.assertIn("freeze", self.check(record))
        self.assertIn("freeze", self.check(dict(record, freeze="../invalid")))

    def test_inventory_and_stale_audit(self):
        record = self.fixture()
        report = inventory(self.root, versions(self.root))
        for key, candidates in report["candidates"].items():
            self.assertEqual(candidates, [record[key]])
        self.assertNotIn("Private", json.dumps(report))
        self.assertIn("record", self.check(report))
        swapped = dict(record, development=record["holdout"], holdout=record["development"])
        self.assertTrue({"development", "holdout"} <= self.check(swapped).keys())
        data = self.root / "extra.csv"
        data.write_text("id,report\nother,Private development text\n")
        store = Store(self.root)
        store.import_data(data, "id", "report")
        self.assertIn("duplicate_audit", self.check(record))
        identity, status = generate(store)
        self.assertEqual(status, "REVIEW")
        self.assertIn("duplicate_audit", self.check(dict(record, duplicate_audit=identity)))
        self.assertEqual(inventory(self.root, versions(self.root))["candidates"]["duplicate_audit"], [])

    def test_tampered_audit_cannot_be_replaced(self):
        record = self.fixture()
        path = receipt_path(self.root, record["duplicate_audit"])
        self.assertNotIn("Private", path.read_text())
        path.write_text("{}")
        self.assertIn("duplicate_audit", self.check(record))
        with self.assertRaisesRegex(ValueError, "AUDIT_CONTENT_MISMATCH"):
            generate(Store(self.root))
