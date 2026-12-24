import json
from contextlib import closing
from tempfile import TemporaryDirectory
import unittest

from dataset_audit import audit
from storage import Store


class Audit(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.file = self.store.root / "test.csv"

    def add(self, body, role="development"):
        self.file.write_text("id,report\n" + body, encoding="utf-8")
        return self.store.import_data(self.file, "id", "report", role=role, shard_size=1)

    def test_overlap_in_either_direction(self):
        self.add("a,Alpha  present.\nb,No beta.\n")
        for body in ("c,No beta.\nd,Alpha  present.\n", "e, ＡLPHA\tpresent. \n"):
            with self.assertRaisesRegex(ValueError, "CROSS_ROLE_REPORT_OVERLAP"):
                self.add(body, "holdout")
        self.assertFalse((self.store.root / "holdout-inputs").exists())
        self.add("z,No alpha.\n", "holdout")
        with self.assertRaisesRegex(ValueError, "CROSS_ROLE_REPORT_OVERLAP"):
            self.add("f,NO ALPHA.\n")
        self.assertEqual(audit(self.store)["reports"], 3)

    def test_aggregate_only_and_legacy_overlap(self):
        self.assertEqual(audit(self.store)["status"], "EMPTY")
        self.add("a,SecretText\nb,SecretText\n")
        data = self.add("c,secrettext\n")
        result = audit(self.store)
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual(result["original"]["extra_rows"], 1)
        self.assertEqual(result["normalized"]["extra_rows"], 2)
        self.assertEqual(result["normalized"]["cross_dataset_groups"], 1)
        self.assertNotIn("secrettext", json.dumps(result).lower())
        self.assertNotIn(data["dataset_id"], json.dumps(result))
        data["role"] = "holdout"
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE datasets SET manifest=? WHERE id=?", (json.dumps(data), data["dataset_id"]))
        self.assertEqual(audit(self.store)["status"], "BLOCKED")

    def test_corrupt_shard_blocks_registration(self):
        data = self.add("a,Alpha\n")
        (self.store.root / data["shards"][0]["path"]).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "HASH_MISMATCH"):
            self.add("z,Beta\n", "holdout")

    def test_concurrent_normalized_overlap(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch
        from storage import mapped_rows
        barrier = Barrier(2)
        def parse(*args):
            barrier.wait(timeout=10)
            yield from mapped_rows(*args)

        def register(role):
            path = self.file.with_name(role + ".csv")
            value = "alpha" if role == "holdout" else "ALPHA"
            path.write_text(f"id,report\n{role},{value}\n")
            try:
                self.store.import_data(path, "id", "report", role=role)
                return "registered"
            except ValueError as exc:
                return str(exc)

        with patch("storage.mapped_rows", parse), ThreadPoolExecutor(2) as workers:
            outcomes = list(workers.map(register, ["holdout", "development"]))
        self.assertCountEqual(outcomes, ["registered", "CROSS_ROLE_REPORT_OVERLAP"])
        self.assertEqual(len(list(self.store.root.rglob("*.parquet"))), 1)

    def test_cli_aggregate_report(self):
        from pathlib import Path
        import subprocess
        import sys
        self.add("a,TOPsecret\nb,topsecret\n")
        self.add("c,Distinct\n", "holdout")
        output = subprocess.check_output(
            [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "main.py"),
             "--root", str(self.store.root), "audit-datasets"], text=True)
        result = json.loads(output)
        self.assertNotIn("topsecret", output.lower())
        self.assertEqual(result["reports"], 3)
        self.assertEqual(result["status"], "REVIEW")
        self.assertEqual(result["normalized"]["cross_role_groups"], 0)
