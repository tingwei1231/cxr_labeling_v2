import json
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import canonical
from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run
from rule_mining import backtest, mine
from storage import Store, development_datasets


class DatasetRoles(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.path = self.store.root / "synthetic.csv"
        self.path.write_text("key,report\n1,Findings: No alpha.\n")
        with closing(self.store.connect()) as db:
            self.package = publish(db, synthetic_package(), "test")

    def test_holdout_excluded_before_shard_access(self):
        data = self.store.import_data(self.path, "key", "report", role="holdout")
        self.assertTrue(data["shards"][0]["path"].startswith("holdout-inputs/"))
        dataset = data["dataset_id"]
        with patch.object(self.store, "checked_path", side_effect=AssertionError("read holdout")):
            for action in (lambda: mine(self.store, dataset),
                           lambda: backtest(self.store, dataset, synthetic_package()),
                           lambda: create_job(self.store, dataset, self.package, "full", {"adapter": "fixed"}),
                           lambda: create_job(self.store, dataset, self.package, "rule-only"),
                           lambda: create_job(self.store, dataset, self.package, "benchmark", {"adapter": "fixed"})):
                with self.assertRaisesRegex(ValueError, "DEVELOPMENT_DATASET_REQUIRED"):
                    action()
        with closing(self.store.connect()) as db:
            self.assertFalse(list(development_datasets(db)))
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
        self.assertFalse((self.store.root / "candidates").exists())

    def test_same_source_cannot_switch_roles(self):
        with self.assertRaisesRegex(ValueError, "INVALID_DATASET_ROLE"):
            self.store.import_data(self.path, "key", "report", role="unknown")
        holdout = self.store.import_data(self.path, "key", "report", role="holdout")
        self.assertEqual(holdout, self.store.import_data(self.path, "key", "report", role="holdout"))
        copy = self.path.with_name("renamed.csv")
        copy.write_bytes(self.path.read_bytes())
        with self.assertRaisesRegex(ValueError, "DATASET_ROLE_CONFLICT"):
            self.store.import_data(copy, "key", "report", shard_size=1)

    def test_legacy_dataset_remains_development(self):
        data = self.store.import_data(self.path, "key", "report")
        self.assertEqual(data.pop("role"), "development")
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE datasets SET manifest=?", (canonical(data),))
        job = create_job(self.store, data["dataset_id"], self.package, "rule-only")
        self.assertEqual(data, self.store.import_data(self.path, "key", "report"))
        with self.assertRaisesRegex(ValueError, "DATASET_ROLE_CONFLICT"):
            self.store.import_data(self.path, "key", "report", role="holdout")
        run(self.store, job)
        self.assertEqual(self.store.job(job)["status"], "COMPLETED")
        self.assertEqual(json.loads(mine(self.store, data["dataset_id"]).read_text())["status"], "CANDIDATE")
        self.assertEqual(backtest(self.store, data["dataset_id"], synthetic_package())["counts"]["reports"], 1)

    def test_concurrent_registration_cannot_split_roles(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from storage import mapped_rows
        gate = Barrier(2)

        def simultaneous(*args):
            gate.wait(timeout=10)
            yield from mapped_rows(*args)

        def attempt(role):
            try:
                return self.store.import_data(self.path, "key", "report", role=role)["role"]
            except ValueError as error:
                return str(error)

        with patch("storage.mapped_rows", simultaneous), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ("development", "holdout")))
        self.assertEqual(results.count("DATASET_ROLE_CONFLICT"), 1)
        self.assertEqual(len(list(self.store.root.rglob("*.parquet"))), 1)
