import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run
from storage import Store


class ReviewItem(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        path = self.store.root / "sample.csv"
        path.write_text("id,text\n1,Findings: No alpha.\n2,Findings: No interval change in alpha.\n"
                        "3,Findings: Alpha is present. No alpha.\n")
        self.dataset = self.store.import_data(path, "id", "text")["dataset_id"]
        with closing(self.store.connect()) as db:
            self.package = publish(db, synthetic_package(), "test")

    def test_filters_and_priority(self):
        job = create_job(self.store, self.dataset, self.package, "full", {"adapter": "fixed"}, chunk_size=1)
        self.assertEqual(self.store.review_item(job)["fields"], 0)
        with patch("pipeline.request", side_effect=TimeoutError):
            run(self.store, job)
        query = self.store.review_item
        all_rows = query(job)
        self.assertEqual((all_rows["fields"], all_rows["pending"], all_rows["exhausted"]), (2, 2, 1))
        self.assertEqual(all_rows["row"]["reason_code"], "MODEL_RETRY_EXHAUSTED")
        self.assertEqual(query(job, offset=1)["row"]["reason_code"], "RULE_CONFLICT")
        self.assertIsNone(query(job, offset=2)["row"])
        self.assertEqual(query(job, reason="RULE_CONFLICT", finding="alpha")["reports"], 1)
        self.assertEqual(query(job, status="UNRESOLVED")["fields"], 0)
        self.assertEqual(query(job, finding="missing")["fields"], 0)
        with self.assertRaises(ValueError):
            query(job, status="RESOLVED")
        with self.assertRaises(ValueError):
            query(job, offset=-1)

    def test_unresolved_and_distinct_reports(self):
        job = create_job(self.store, self.dataset, self.package, "rule-only")
        run(self.store, job)
        result = self.store.review_item(job, status="UNRESOLVED")
        self.assertEqual((result["reports"], result["unresolved"], result["pending"]), (1, 1, 0))
        self.assertIsNone(self.store.review_item(job, status="UNRESOLVED", reason="RULE_CONFLICT")["row"])
