import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

from cxr_scope_routing import Counter, export, hash_file, physician, route, totals


class ScopeRouting(unittest.TestCase):
    def test_other_site_overrides_chest_description(self):
        for header, site in (("(Including both shoulders), Clavicle AP View", "clavicle"),
                             ("Scapular A-P+Lateral View", "scapula")):
            result = route("Chest A-P View", header + "\nFindings: Normal heart. Both lungs clear.")
            self.assertEqual((result["route"],result["code"],result["sites"]), ("priority","C",site))
            self.assertIsNone(result["content"])
            self.assertFalse(result["added"])

    def test_new_review_signals(self):
        for i, text in enumerate(("Clavicle injury. In the visible lung field no opacity.",
                                  "Shoulder pain. Joint intact. Lung clear.",
                                  "Shoulder pain. No fracture. Normal heart. Lung clear.")):
            result = route("Chest P-A View", text)
            self.assertTrue(result["added"])
            self.assertEqual((result["route"],result["reason"]), ("priority", f"signal{i}"))
            result = route("Chest Mix View", text)
            self.assertEqual(result["route"], "priority")
            self.assertFalse(result["added"])

    def test_prior_flags_and_uncertainty(self):
        for v, t in (("Chest Mix View", "Frontal view of chest"), ("AP", "(Supine), KUB"),
                     ("AP", "Chest AP including both shoulders"), (None, "Both lungs and heart clear.")):
            self.assertEqual(route(v,t)["route"], "review")
        self.assertEqual(route("AP","Normal heart.")["route"], "insufficient")
        self.assertEqual(route("PA","Both lungs clear. Normal heart.")["route"], "candidate")
        self.assertEqual(route("AP","Chest AP and Shoulder AP")["reason"], "D")

    def test_regression_does_not_use_answers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"test.xlsx"
            book = Workbook()
            book.active.title = "reports"
            book.active.append(["View","Report","Other"])
            for i in range(100):
                book.active.append(["AP","Both lungs clear. Normal heart.",i%2])
            book.save(path)
            cases = physician(root,hash_file(path))
            self.assertEqual(len(cases), 100)
            self.assertEqual(len({r["route"] for _,r,_ in cases}),1)
            self.assertEqual([cases[0][0],cases[-1][0]], [2,101])
            with self.assertRaisesRegex(ValueError,"REFERENCE_DRIFT"):
                physician(root,"wrong")
            counts = Counter({("candidate","AP",False,False):100})
            self.assertEqual(totals(counts)[-1][5:], [100,0,0])
            (root/"routing.parquet").touch()
            (root/"summary.json").write_text("{}")
            export(root,cases,counts,Counter(),root)
            summary = json.loads((root/"summary.json").read_text())
            self.assertEqual(len(summary["physician"]),100)
            check = load_workbook(root/"physician-review.xlsx")
            self.assertEqual(check.worksheets[0].max_row,101)
            self.assertEqual(len(check.worksheets[0].data_validations.dataValidation),2)
            check.close()
