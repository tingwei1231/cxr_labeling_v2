import json
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory

from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run
from storage import Store


class Lookup(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        path = self.store.root / "sample.csv"
        path.write_text("id,text\n1,甲\n2,乙\n3,丙\n", encoding="utf-8")
        self.data = self.store.import_data(path, "id", "text", shard_size=1)
        with closing(self.store.connect()) as db:
            package = publish(db, synthetic_package(), "test")
        self.job = create_job(self.store, self.data["dataset_id"], package, "rule-only")
        run(self.store, self.job)

    def test_pages_and_input_hash(self):
        rows, _ = self.store.query(self.job, "alpha")
        pages = [self.store.query(self.job, "alpha", 1, offset=i)[0][0] for i in range(3)]
        self.assertEqual(rows, pages)
        self.assertEqual(len({r["report_id"] for r in rows}), 3)
        self.assertEqual({self.store.report_text(self.job, r["report_id"]) for r in rows}, set("甲乙丙"))
        self.assertFalse(self.store.query(self.job, "unknown")[0])
        with self.assertRaises(ValueError):
            self.store.query(self.job, offset=-1)
        with self.assertRaisesRegex(ValueError, "REPORT_NOT_FOUND"):
            self.store.report_text(self.job, "unknown")
        (self.store.root / self.data["shards"][0]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "HASH_MISMATCH"):
            self.store.report_text(self.job, rows[0]["report_id"])

    def test_changed_manifest(self):
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE datasets SET manifest=?", (json.dumps({}),))
        with self.assertRaisesRegex(ValueError, "MANIFEST_MISMATCH"):
            self.store.report_text(self.job, "unknown")
