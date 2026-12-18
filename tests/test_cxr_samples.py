import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

from cxr_samples import SEARCH, prepare_samples
from storage import Store


class SamplesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.source = Path(tmp.name) / "reports.xlsx"
        self.draft = Path(tmp.name) / "draft.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "reports"
        sheet.append(["REPORT", "GRAPHNO"])
        sheet.append(["0.8 cm nodule.", "01"])
        sheet.append(["Normal.", "02"])
        sheet.append(["No nodule.", "01"])
        book.save(self.source)
        self.book = Workbook()
        self.sheet = self.book.active
        self.sheet.title = "最終標籤"
        self.sheet.append(["GRAPHNO", *SEARCH, "Other"])
        for key in ("02", "01"):
            self.sheet.append([key, *([key] * 16), "ignored"])

    def prepare(self):
        self.book.save(self.draft)
        return prepare_samples(self.store, self.source, self.draft)

    def test_grouping(self):
        result = self.prepare()
        self.assertEqual(result, self.prepare())
        folder = Path(result["references"])
        groups = list(map(json.loads, (folder / "groups.jsonl").read_text().splitlines()))
        self.assertEqual([len(g["source_keys"]) for g in groups], [2, 1])
        self.assertEqual(groups[0]["draft_values"], dict.fromkeys(SEARCH, "01"))
        examples = json.loads((folder / "examples.json").read_text())
        self.assertEqual(examples["nodule"][0]["sentence"], "0.8 cm nodule.")

    def test_invalid_drafts(self):
        for cell, value, message in [("A2", "01", "DUPLICATE"), ("A2", "03", "MISMATCH"),
                                     ("B2", None, "INVALID_CELL"), ("B1", "mass", "COLUMN")]:
            old = self.sheet[cell].value
            self.sheet[cell].value = value
            with self.assertRaisesRegex(ValueError, message):
                self.prepare()
            self.sheet[cell].value = old
