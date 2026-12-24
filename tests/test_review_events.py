import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from unittest.mock import patch

from main import demo
from storage import Store


class Events(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with patch("pipeline.request", return_value=[dict(finding_id="alpha", label="NOT_MENTIONED")]):
            self.job = demo(folder.name, count=8)
        self.store = Store(folder.name)
        self.args = dict(expected_version=0, reviewer="test", rationale="checked", action="manual",
                         label="NEGATIVE")

    def test_accept_and_revise(self):
        before = list(self.store.results(self.job))
        row = self.store.review_item(self.job, reason="MODEL_SEMANTIC_REVIEW")["row"]
        key = (self.job, row["report_id"], "alpha")
        self.store.save_review(*key, **dict(self.args, action="accept"))
        self.assertEqual(self.store.review_item(self.job, reviewed=True)["row"]["review_version"], 1)
        self.assertEqual(self.store.review_item(self.job)["fields"], 2)
        self.store.save_review(*key, **dict(self.args, expected_version=1))
        first, second = self.store.review_history(*key)
        self.assertEqual(first["label"], "NOT_MENTIONED")
        self.assertEqual(second["previous_label"], first["label"])
        self.assertEqual(second["label"], "NEGATIVE")
        self.assertEqual(self.store.review_item(self.job, reviewed=True)["fields"], 1)
        self.assertEqual(list(self.store.results(self.job)), before)

    def test_conflict_and_validation(self):
        row = self.store.review_item(self.job, reason="RULE_CONFLICT")["row"]
        key = (self.job, row["report_id"], "alpha")
        for change in (dict(action="accept"), dict(label="unknown"), dict(reviewer=" "), dict(rationale="")):
            with self.assertRaises(ValueError):
                self.store.save_review(*key, **dict(self.args, **change))
        with self.assertRaisesRegex(ValueError, "UNKNOWN_RESULT"):
            self.store.save_review(self.job, "unknown", "alpha", **self.args)

        def submit(name):
            try:
                self.store.save_review(*key, **dict(self.args, reviewer=name))
                return "saved"
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(submit, ["A", "B"]), ["saved", "STALE_REVIEW"])
        self.assertEqual(len(self.store.review_history(*key)), 1)
