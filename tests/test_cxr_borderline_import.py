import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from borderline_blind import workbook, normalized_hash, save, hash_file
from borderline_import import GROUPS, REVIEW, run


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.internal = self.root/"internal"
        self.internal.mkdir()
        (self.root/"physician").mkdir()
        self.template = self.root/"physician"/"Cardiomegaly-Blind-Review.xlsx"
        self.file = self.root/"return.xlsx"
        rows, key = [], {}
        for group,n in GROUPS.items():
            for i in range(n):
                text = f"Report {len(rows)}."
                rows.append(("Chest A-P View",text,None))
                meta = dict(group=group,digest=normalized_hash(text))
                if group=="paired":
                    meta.update(original=i%2,prediction=1)
                key[f"B{len(rows):03}"] = meta
        workbook(rows,self.template)
        save(self.internal/"key.json",key)
        save(self.internal/"manifest.json",dict(groups=GROUPS,workbook=hash_file(self.template),
                                                key=hash_file(self.internal/"key.json")))
        self.book = load_workbook(self.template)
        for i in range(2,26):
            self.book.active.cell(i,4,"1")
        self.book["Instructions"]["B6"] = 1

    def submit(self):
        self.book.save(self.file)
        return run(self.root,self.file)

    def test_binary_denominator_and_notes(self):
        self.book.active["D2"] = 0
        self.book.active["D4"] = REVIEW
        self.book.active["E4"] = "  保留醫師原文  "
        self.book["Instructions"]["B8"] = "例外"
        out = Path(self.submit()["folder"])
        result = json.loads((out/"analysis.json").read_text())
        self.assertEqual(result["agreement"]["original"]["rate"],1)
        self.assertEqual(result["agreement"]["prediction"]["rate"],0.5)
        self.assertEqual(result["agreement"]["original"]["binary_n"],2)
        self.assertEqual(result["agreement"]["prediction"]["counts"]["N/A"],21)
        self.assertEqual(result["agreement"]["general"]["binary_n"],23)
        self.assertEqual(result["rows"][2]["note"],"  保留醫師原文  ")
        self.assertEqual(result["exceptions"],"例外")
        self.assertEqual(hash_file(out/"response.xlsx"),hash_file(self.file))
        self.assertEqual(load_workbook(out/"comparison.xlsx")["Agreement"]["G3"].value,0.5)
        self.assertNotEqual(out,Path(self.submit()["folder"]))

    def test_no_binary(self):
        for i in range(2,26):
            self.book.active.cell(i,4).value = REVIEW
        self.book["Instructions"]["B6"] = REVIEW
        out = Path(self.submit()["folder"])
        result = json.loads((out/"analysis.json").read_text())
        for item in result["agreement"].values():
            self.assertIsNone(item["rate"])

    def test_incomplete_remains_blind(self):
        self.book.active["D3"] = None
        self.book["Instructions"]["B6"] = None
        self.assertEqual(self.submit(),dict(status="INCOMPLETE",missing=["B002","Instructions!B6"]))
        self.assertFalse(list(self.internal.glob("response-*")))

    def test_invalid_cells(self):
        for coord,value in [("A3","B001"),("B3","PA"),("C3","Changed"),("D3",True),
                            ("D3",2),("D3","=1"),("E3","=1"),("D26",0)]:
            with self.subTest(coord=coord,value=value):
                before = self.book.active[coord].value
                self.book.active[coord] = value
                with self.assertRaises(ValueError):
                    self.submit()
                self.book.active[coord] = before
        self.assertFalse(list(self.internal.glob("response-*")))

    def test_source_drift(self):
        (self.internal/"key.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"SOURCE_DRIFT"):
            self.submit()
