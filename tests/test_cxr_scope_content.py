from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import load_workbook

from cxr_scope_content import describe, run, unresolved
from storage import hash_file


class ScopeContent(unittest.TestCase):
    def test_thoracic_regions_not_diagnoses(self):
        text = "Normal heart. Both lungs clear. Degenerative thoracic spine."
        r = describe(text)
        self.assertEqual(r["category"], "broad")
        self.assertEqual((r["chest"],r["bone"]), (2,1))
        self.assertTrue(r["bilateral"])
        self.assertEqual(describe("Lung clear. Normal heart. Clear C-P angles.")["category"], "broad")
        self.assertEqual(describe("Normal heart.")["category"], "other")

    def test_visibility(self):
        for text in ("No visible lung lesion.", "Partial lung collapse.", "Right upper lung opacity."):
            self.assertFalse(describe(text)["limited"])
        self.assertEqual(describe("In the visible lung field, no opacity.")["category"], "limited")
        self.assertEqual(describe("Clavicle fracture. Over the visualized left upper lung.")["category"],
                         "limited_bone")

    def test_excluded_context(self):
        text = "Clinical history: Shoulder injury._x000D_Comparison: Fracture.\nFindings: Normal heart."
        r = describe(text)
        self.assertEqual(r["bone"], 0)
        self.assertFalse(r["shoulder"])
        self.assertFalse(describe("(Including both shoulders) Heart normal.")["shoulder"])

    def test_conflicting_and_tied_cues(self):
        self.assertEqual(describe("Left shoulder dislocation. Fracture. Lung clear.")["category"], "bone")
        self.assertEqual(describe("Shoulder pain. Clavicle fracture. Joint intact. Heart normal. Both lungs clear.")["category"], "mixed")
        tie = describe("Scapular injury. No fracture. Heart normal. Lung clear.")
        self.assertEqual((tie["bone"], tie["chest"], tie["category"]), (2, 2, "other"))

    def test_mapping_and_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root/"prior"
            folder.mkdir()
            (root/"split.json").write_text("{}")
            rows = [dict(source_key=str(i), projection="AP", code=code, previous_review=False)
                    for i, code in enumerate("ACE")]
            path = folder/"candidates.parquet"
            pq.write_table(pa.Table.from_pylist(rows), path)
            spec = dict(split_hash=hash_file(root/"split.json"), sha256={path.name:hash_file(path)},
                        groups=[dict(view="AP", code=code, previous_review=False, count=1)
                                for code in "ACE"], reports=3)
            (folder/"summary.json").write_text(json.dumps(spec))
            data = [(dict(source_key=str(i), projection="AP", view="AP", review=False), t)
                    for i,t in enumerate(("Chest.", "Shoulder.", "Heart normal. Both lungs clear."))]
            with patch("cxr_scope_content.development", return_value=data):
                out = run(folder)
                summary = json.loads((out/"summary.json").read_text())
                self.assertEqual(summary["reports"], 1)
                book = load_workbook(out/"review.xlsx", read_only=True)
                self.assertEqual(list(book.worksheets[0].values)[1][0], 2)
                book.close()
                data[2][0]["review"] = True
                with self.assertRaisesRegex(ValueError, "SCOPE_MAPPING"):
                    list(unresolved(folder))
                (root/"split.json").write_text("changed")
                with self.assertRaisesRegex(ValueError, "SOURCE_DRIFT"):
                    list(unresolved(folder))

    def test_focus_order_and_review_boundary(self):
        from cxr_scope_focus import priority
        for index, text in enumerate((
            "Shoulder dislocation. In the visible lung field no opacity.",
            "Clavicle fracture. Shoulder deformity. Clear lungs.",
            "Scapular injury. No fracture. Normal heart. Lung opacity.",
        )):
            row = describe(text)
            self.assertEqual(priority(dict(row, previous_review=False)), index)
            self.assertIsNone(priority(dict(row, previous_review=True)))
        self.assertIsNone(priority(dict(describe("Normal heart. Both lungs clear."), previous_review=False)))
