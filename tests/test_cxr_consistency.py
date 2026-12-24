import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

from cxr_consistency import prioritize, signal, workbook


class Consistency(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(signal("cardiomegaly", "Unremarkable heart size."), "normal_heart")
        self.assertEqual(signal("mass", "Unremarkable heart size."), "not_assessed")
        self.assertEqual(signal("pneumonia", "Clear lungs."), "general_normal")
        self.assertEqual(signal("pneumonia", "Clear lungs. Possible pneumonia."), "uncertain_wording")
        for text in ["Mass cannot be excluded", "Pneumothorax is unlikely", "R/O TB", "Possible pneumonia"]:
            self.assertEqual(signal("mass", text), "uncertain_wording")
        self.assertEqual(signal("tuberculosis", "c/w TB"), "not_assessed")

    def test_group_and_priorities(self):
        texts = ["Normal heart size.", "normal heart size", "A nodule", "Possible mass", "Mass"]
        labels = ["NEGATIVE", "POSITIVE", "POSITIVE", "NEGATIVE", "POSITIVE"]
        items = [dict(excel_row=i+2, finding="cardiomegaly" if i<2 else "mass", start=0,
                      end=len(t), label=labels[i], cue_check="unsupported",
                      category="possible_mismatch" if i==2 else "direct") for i,t in enumerate(texts)]
        rows = prioritize(texts, items)
        self.assertEqual([r["priority"] for r in rows], ["P0","P0","P0","P1","P2"])
        self.assertEqual(rows[0]["group"], rows[3]["group"])
        self.assertEqual(len(rows[0]["flags"]), 2)
        self.assertNotIn("flags", items[0])
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"review.xlsx"
            workbook(path, rows)
            wb = load_workbook(path)
            self.assertEqual(wb.active.max_row, 5)
            self.assertEqual(wb.active["B2"].value, 3)
            self.assertEqual(wb.active["D2"].value, "POSITIVE")
            self.assertIsNone(wb.active["K2"].value)
            wb.close()
