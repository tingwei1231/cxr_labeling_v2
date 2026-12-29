import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from cxr_exam_scope import assess
from cxr_real_split import prepare
from cxr_scope_patterns import analyze, classify, development
from storage import hash_file


def classify_text(view, text):
    return classify(dict(view=view, **assess(view, text)), text)


class ScopePatterns(unittest.TestCase):
    def test_inclusion_is_not_primary_exam(self):
        result = classify_text("AP", "(Including both shoulder), Clavicle AP View")
        self.assertEqual(result["sites"], "clavicle")
        self.assertTrue(result["includes_shoulders"])
        self.assertEqual(result["category"], "other")
        self.assertEqual(classify_text("AP", "Scapular A-P+Lateral View")["sites"], "scapula")
        self.assertEqual(classify_text("AP", "(Including both shoulders) Normal heart.")["category"], "coverage")

    def test_keep_mix_and_boundaries(self):
        for heading in ["_x000D_Frontal view of chest", "Chest P-A view", "Frontal chest radiograph"]:
            result = classify_text("Chest Mix View", heading + " shows old clavicle fracture.")
            self.assertTrue(result["candidate_review"])
            self.assertEqual(result["category"], "chest")
        self.assertEqual(classify_text("Chest Mix View", "Lung clear.")["category"], "unknown")
        self.assertEqual(classify_text("PA", "Chest PA and shoulder AP")["category"], "combined")

    def test_kub_heading_only(self):
        for opening in ("(Supine), KUB", ", KUB", "KUB", "(Including both shoulder), KUB"):
            result = classify_text("PA", opening + " Normal heart size.")
            self.assertEqual(result["category"], "kub")
            self.assertTrue(result["candidate_review"])
        self.assertFalse(classify_text("PA", "History: prior KUB.")["candidate_review"])

    def test_development_only(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"source.xlsx"
            book = Workbook()
            book.active.append(["View", "Report"])
            for n in range(25):
                book.active.append(["AP", f", KUB. Synthetic {n}"])
            book.save(source)
            info = prepare(source, (set(), {}, "test"), root, 25)
            paths = []
            def record_hash(path):
                paths.append(path)
                return hash_file(path)
            with patch("cxr_scope_patterns.hash_file", side_effect=record_hash):
                out = analyze(root)
            self.assertFalse(any("holdout-inputs" in path.parts for path in paths))
            report = json.loads((out/"summary.json").read_text())
            self.assertEqual(report["sample"], 10)
            self.assertEqual(report["groups"], [dict(view="AP", category="kub", count=20, prior_review=False)])
            review = load_workbook(out/"sample.xlsx", read_only=True)
            self.assertEqual(review.worksheets[0].max_row, 11)
            review.close()
            with sqlite3.connect(root/"state.sqlite") as db:
                db.execute("UPDATE datasets SET manifest=json_set(manifest,'$.role','holdout') WHERE id=?",
                           (info["roles"]["development"]["dataset_id"],))
            with self.assertRaisesRegex(ValueError, "WRONG_DATASET"):
                list(development(root))
