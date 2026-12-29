from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

from cxr_exam_scope import assess
from cxr_real_split import prepare, reserve, read_rows
from cxr_scope_review import export
from dataset_audit import normalized_hash


class ExamScope(unittest.TestCase):
    def test_other_site_on_standard_projection(self):
        for header, site in (("Clavicle AP View", "clavicle"), ("Scapular A-P+Lateral View", "scapula"),
                             ("Shoulder X-ray", "shoulder"), ("C-Spine 3 Views", "spine")):
            result = assess("Chest  A-P  View", header + "\nFindings: Lung clear.")
            self.assertEqual(result["reason"], "OTHER_SITE_CUE")
            self.assertIn(site, result["sites"])

    def test_mix_and_multi(self):
        self.assertEqual(assess(" Chest MIX View ", "Clear.")["reason"], "MIX_UNRESOLVED")
        self.assertEqual(assess("PA", "Chest PA and left shoulder AP")["reason"], "MULTI_SITE")
        self.assertEqual(assess(None, "Clear.")["reason"], "UNKNOWN_VIEW")

    def test_finding_not_exam(self):
        for text in ("Chest PA view. Old clavicle fracture.", "Findings: Shoulder AP view.",
                     "History: Shoulder AP view.\nFindings: Clear.", "Chest PA\nRight clavicle fracture."):
            self.assertFalse(assess("Chest P-A View", text)["review"])

    def test_group_balance(self):
        groups = {str(i):Counter(AP=4, MIX=1) for i in range(20)}
        known = {"1"}
        hold, short = reserve(groups, known)
        self.assertEqual(len(hold), 4)
        self.assertNotIn("1", hold)
        self.assertFalse(any(short.values()))
        self.assertEqual(reserve(dict(reversed(list(groups.items()))), known)[0], hold)

    def test_local_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/"source.xlsx"
            book = Workbook()
            page = book.active
            page.append(["view", "reports", None])
            for i in range(20):
                page.append(["Chest Mix View" if i % 2 else "Chest AP View", f"Synthetic text {i}"])
            page.append(["AP", "Ｓynthetic   TEXT 1 "])
            page.append(["AP", None])
            book.save(source)
            result = prepare(source, ({normalized_hash("Synthetic text 1")}, {}, "fixture"), root, 22)
            self.assertEqual(result["reference_matches"], 2)
            self.assertEqual(result["empty_rows"], [23])
            self.assertEqual(result["audit"]["normalized"]["cross_role_groups"], 0)
            self.assertEqual(result["roles"]["holdout"]["count"], 4)
            self.assertEqual(export(root), 8)
            review = load_workbook(root/"development-review.xlsx")
            self.assertEqual(review.worksheets[0].max_row, 9)
            self.assertEqual(len(review.worksheets[0].data_validations.dataValidation), 1)
            review.close()
            result["roles"]["development"] = result["roles"]["holdout"]
            (root/"split.json").write_text(json.dumps(result))
            with self.assertRaisesRegex(ValueError, "METADATA_DRIFT"):
                export(root)

    def test_no_formula_or_extra_columns(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample.xlsx"
            for row in (["AP", "=1+1", None], ["AP", "example", "extra"]):
                book = Workbook()
                book.active.append(["View", "Report", None])
                book.active.append(row)
                book.save(path)
                with self.assertRaises(ValueError):
                    list(read_rows(path))
