import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluation import comparisons, evaluate_snapshot
from main import demo
from storage import Store


class Differences(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.job = demo(temp.name, 8)
        self.snapshot = self.store.snapshot(self.job)
        self.gold = Path(temp.name) / "gold.csv"
        labels = ["NEGATIVE", "POSITIVE", "POSITIVE", "NEGATIVE",
                  "NEGATIVE", "POSITIVE", "NEGATIVE", "POSITIVE"]
        self.gold.write_text("report_id,finding_id,label\n" + "".join(
            f"{r['report_id']},alpha,{label}\n" for r, label in zip(
                self.store.results(self.job), labels, strict=True)) + "absent,alpha,POSITIVE\n")

    def score(self, physician=False):
        return evaluate_snapshot(self.store, self.job, self.gold, snapshot=self.snapshot, physician=physician)

    def test_categories_and_evidence(self):
        for physician in (True, False):
            report = self.score(physician)
            rows = list(comparisons(self.store, self.snapshot, report, self.gold, "alpha"))
            expected = Counter(FP=1, FN=1, OTHER=2-int(physician), MATCH=1+int(physician),
                               INFERENCE_FAILED=2, NEEDS_REVIEW=1, MISSING=1)
            self.assertEqual(Counter(r["category"] for r in rows), expected)
            self.assertEqual(Counter(report["overall"]["categories"]), expected)
            self.assertTrue(rows[0]["evidence"])
            self.assertEqual(rows[3]["label"], "NOT_MENTIONED")
            self.assertNotIn(rows[0]["report_id"], json.dumps(report))
            self.assertEqual(rows[-1]["category"], "MISSING")

    def test_stale_inputs(self):
        report = self.score()
        with self.assertRaisesRegex(ValueError, "SNAPSHOT_MISMATCH"):
            list(comparisons(self.store, (*self.snapshot[:2], "changed"), report, self.gold, "alpha"))
        self.gold.write_text("changed")
        with self.assertRaisesRegex(ValueError, "SNAPSHOT_MISMATCH"):
            list(comparisons(self.store, self.snapshot, report, self.gold, "alpha"))

    def test_excel_matches_summary(self):
        from openpyxl import load_workbook
        from evaluation_export import export_differences
        self.gold.write_text(self.gold.read_text().replace("absent,", "=1+1,"))
        report = self.score(True)
        target = self.gold.with_suffix(".xlsx")
        export_differences(self.store, self.snapshot, report, self.gold, "alpha", target)
        book = load_workbook(target)
        self.assertEqual(len(book.sheetnames), 10)
        self.assertEqual(book["逐欄比較"].max_row, 10)
        for name, n in [("FP 誤判", 1), ("FN 漏判", 1), ("重試耗盡", 2), ("缺失", 1),
                        ("待審", 1), ("未決", 0), ("其他標籤差異", 1)]:
            self.assertEqual(book[name].max_row, n+1)
        self.assertEqual(book["缺失"]["A2"].data_type, "s")
        self.assertEqual(book["逐欄比較"]["D5"].value, "NOT_MENTIONED")
        self.assertEqual(book["逐欄比較"]["E5"].value, "NEGATIVE")
        self.assertEqual(sum(list(book["各病徵分布"].values)[1][2:]), 9)
        book.close()
        previous = target.read_bytes()
        report["findings"]["alpha"]["categories"]["FN"] += 1
        with self.assertRaisesRegex(ValueError, "TOTAL_MISMATCH"):
            export_differences(self.store, self.snapshot, report, self.gold, "alpha", target)
        self.assertEqual(previous, target.read_bytes())
