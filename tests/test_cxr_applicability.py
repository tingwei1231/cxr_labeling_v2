import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from cxr_applicability import in_focus, scope, stratify
from cxr_exam_scope import assess
from storage import hash_file


class Applicability(unittest.TestCase):
    def test_primary_and_incidental(self):
        for head, expected in (("Clavicle AP View", "clavicle"), ("Left shoulder X-ray", "shoulder"),
                               ("Scapular A-P+Lateral View", "scapula")):
            text = "(including both shoulders), " + head + "\nFindings: Visible lung clear."
            result = scope(text)
            self.assertEqual((result["code"], result["sites"]), ("C", expected))
            self.assertTrue(in_focus(result))

    def test_coverage_needs_chest(self):
        for text in ("Chest AP view including both shoulders", "(Including both shoulder), Chest PA",
                     "Frontal view of chest covering both clavicles"):
            self.assertEqual(scope(text)["code"], "B")
        for text in ("(including both shoulder) Normal heart.", "Lung fields are clear.",
                     "History: Shoulder AP view", ", KUB. No fracture."):
            self.assertEqual(scope(text)["code"], "E")

    def test_findings_and_multiple(self):
        for text in ("Chest PA. Old clavicle fracture.", "Chest AP view shows scapular fracture",
                     "Frontal view of chest_x000D_Findings: Shoulder pain"):
            self.assertEqual(scope(text)["code"], "A")
        for text in ("Chest AP and left shoulder AP", "Chest PA_x000D_Clavicle AP view",
                     "Pelvis AP view. Spine lateral view", "Chest AP including both shoulders and clavicle AP"):
            self.assertEqual(scope(text)["code"], "D")
        self.assertFalse(in_focus(scope("Pelvis AP. Spine lateral view")))

    def test_export_prior_flags_and_review_pairing(self):
        data = []
        for i, text in enumerate(("Chest AP", "Chest AP including both shoulders", "Clavicle AP",
                                  "Chest AP and shoulder AP", "Lungs clear."), 2):
            view = "Chest Mix View"
            data.append((dict(source_key=str(i), view=view, **assess(view, text)), text))
        with TemporaryDirectory() as directory, patch("cxr_applicability.development", return_value=data):
            root = Path(directory)
            (root/"split.json").write_text("{}")
            out = stratify(root)
            result = json.loads((out/"summary.json").read_text())
            self.assertEqual(result["focus"], 3)
            self.assertEqual(result["sample"], 5)
            self.assertTrue(all(row["previous_review"] for row in result["groups"]))
            for name, expected in result["sha256"].items():
                self.assertEqual(hash_file(out/name), expected)
            book = load_workbook(out/"focus.xlsx")
            self.assertEqual(len(book.worksheets[0].data_validations.dataValidation), 1)
            for page in (book.worksheets[0], book.worksheets[2]):
                self.assertEqual({r[0] for r in list(page.values)[1:]}, {3, 4, 5})
            book.close()
