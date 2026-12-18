import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from openpyxl import Workbook

from evaluation import evaluate
from physician import SCHEMA, prepare
from storage import Store


class PhysicianTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.file = Path(temp.name) / "test.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "reports"
        sheet.append(["IDCODE", "REPORT", "VIEW", *json.loads(SCHEMA.read_text())["findings"]])
        for key in (1, "002"):
            sheet.append([key, "same text", "PA", -1, *([0] * 14), "note", 1])
        self.sheet = sheet
        self.book = book

    def test_validation(self):
        for cell, val, error in [("A3", "1", "DUPLICATE_ID"), ("D2", -2, "INVALID_LABEL"),
                                 ("B1", "missing", "MISSING_OR_DUPLICATE_COLUMN")]:
            with self.subTest(cell=cell):
                old = self.sheet[cell].value
                self.sheet[cell] = val
                self.book.save(self.file)
                with self.assertRaisesRegex(ValueError, error):
                    prepare(self.store, self.file)
                self.sheet[cell] = old

    def test_conversion_and_scoring(self):
        self.book.save(self.file)
        output = prepare(self.store, self.file)
        self.assertEqual(output, prepare(self.store, self.file))
        with open(output["gold"]) as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 32)
        self.assertEqual(len({r["report_id"] for r in rows}), 2)
        self.assertNotIn("other", {r["finding_id"] for r in rows})
        self.assertEqual(rows[0]["label"], "UNCERTAIN")
        store = Mock()
        store.results.return_value = [dict(rows[1], label="NOT_MENTIONED"),
                                      dict(rows[2], label=None, decision_status="NEEDS_REVIEW")]
        for mode, expected in [(False, 0), (True, 0.5)]:
            result = evaluate(store, "job", output["gold"], physician=mode)
            self.assertEqual(result["missing_rows"], 30)
            self.assertEqual(result["findings"][rows[1]["finding_id"]]["specificity"], expected)
            self.assertEqual(result["findings"][rows[2]["finding_id"]]["specificity"], 0)
