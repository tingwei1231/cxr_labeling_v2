import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

from main import demo
from review_export import build, export_review
from storage import Store


class ReviewExport(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.path = Path(temp.name) / "report.xlsx"
        with patch("pipeline.request", return_value=[dict(finding_id="alpha", label="NOT_MENTIONED")]):
            self.job = demo(temp.name, count=8)

    def save(self, reason, label):
        row = self.store.review_item(self.job, reason=reason)["row"]
        key = (self.job, row["report_id"], "alpha")
        self.store.save_review(*key, expected_version=0, reviewer="=1+1", rationale="=A1",
                               action="manual", label=label)
        return key

    def test_latest_and_history(self):
        original = list(self.store.results(self.job))
        key = self.save("MODEL_SEMANTIC_REVIEW", "NEGATIVE")
        self.store.save_review(*key, expected_version=1, reviewer="test", rationale="update",
                               action="manual", label="POSITIVE")
        self.save("RULE_CONFLICT", "UNCERTAIN")
        report = export_review(self.store, self.job, "alpha", self.path)
        stats = report["summary"]["alpha"]
        self.assertEqual(stats["completion"], 2/3)
        self.assertEqual((stats["correction"], stats["added"], stats["pending"]), (1, 1, 1))
        book = load_workbook(self.path)
        self.assertEqual(len(book.sheetnames), 8)
        self.assertEqual(book["覆核歷程"].max_row, 4)
        self.assertEqual(book["差異"].max_row, 3)
        self.assertEqual(book["待覆核"].max_row, 2)
        self.assertEqual(book["原始標註"].max_row, 9)
        rows = list(book["覆核後結果"].values)[1:]
        self.assertEqual(next(r for r in rows if r[0] == key[1])[4:], ("POSITIVE", "REVIEWED", 2))
        self.assertIsNone(next(r for r in rows if r[5] == "NEEDS_REVIEW")[4])
        self.assertTrue(all(c.data_type != "f" for row in book["覆核歷程"] for c in row))
        self.assertEqual(sum(r[3] for r in list(book["標籤分布"].values)[1:]), 8)
        book.close()
        self.assertEqual(original, list(self.store.results(self.job)))

    def test_frozen_snapshot(self):
        results = self.store.results
        def during_export(job, snapshot):
            self.save("RULE_CONFLICT", "POSITIVE")
            yield from results(job, snapshot)
        with patch.object(self.store, "results", during_export):
            stats = build(self.store, self.job)["summary"]["alpha"]
        self.assertEqual(stats["reviewed"], 0)
        self.assertIsNone(stats["correction"])
        self.assertEqual(build(self.store, self.job)["summary"]["alpha"]["reviewed"], 1)

    def test_limits_preserve_existing_file(self):
        self.path.write_bytes(b"previous")
        for key in (None, "unknown"):
            with self.assertRaises(ValueError):
                export_review(self.store, self.job, key, self.path)
        with patch("review_export.MAX_ROWS", 3), self.assertRaisesRegex(ValueError, "EXCEL_ROW_LIMIT"):
            export_review(self.store, self.job, "alpha", self.path)
        self.assertEqual(self.path.read_bytes(), b"previous")
