import unittest

from cxr_benchmark import TERMS
from cxr_evidence import DIRECT, classify, label_variants, replay


class EvidenceReview(unittest.TestCase):
    def test_target_and_marker_scope(self):
        self.assertEqual(set(TERMS), set(DIRECT))
        for key, quote, expected, markers in [
            ("tuberculosis", "No evidence of pleural effusion.", "possible_mismatch", ["negation"]),
            ("mass", "a 1.2 cm nodule", "possible_mismatch", []),
            ("nodule", "mass and nodule", "direct", []),
            ("pneumonia", "Patchy infiltrates", "related", []),
            ("pneumonia", "Clear lungs.", "unclassified", []),
            ("tuberculosis", "Cavitary lesion at RUL, c/w active pulmonary TB.", "direct", ["c/w"]),
            ("tuberculosis", "TB, activity undetermined", "direct", ["activity_undetermined"]),
            ("pneumonia", "r/o pneumonia", "direct", ["r/o"]),
            ("mass", "massive", "unclassified", []),
            ("pneumothorax", "No pneumothrax", "direct", ["negation"]),
        ]:
            with self.subTest(quote=quote):
                category, _, actual = classify(key, quote)
                self.assertEqual((category, actual), (expected, markers))

    def test_alignment_and_no_relabel(self):
        rows = {"2": {"tuberculosis": ["NEGATIVE", [0, 8], "NEEDS_REVIEW", "MODEL_SEMANTIC_REVIEW"]}}
        audit = {"2": {"tuberculosis": dict(span=[0, 8], cue="absent", check="unclassified")}}
        item, = replay(["Effusion"], rows, audit)
        self.assertEqual(item["category"], "possible_mismatch")
        self.assertEqual(item["label"], "NEGATIVE")
        self.assertNotIn("Effusion", str(item))
        for data in [[], ["Effusion Effusion"], ["short"]]:
            with self.assertRaises(ValueError):
                replay(data, rows, audit)
        audit["2"]["tuberculosis"]["cue"] = "present"
        with self.assertRaises(ValueError):
            replay(["Effusion"], rows, audit)

    def test_variant_groups_require_same_target(self):
        items = [dict(excel_row=i, finding=k, start=0, end=len(t), label=l)
                 for i, k, t, l in [(2, "tuberculosis", "TB.", "POSITIVE"),
                                     (3, "tuberculosis", "tb", "UNCERTAIN"),
                                     (4, "pneumonia", "TB.", "NEGATIVE")]]
        self.assertEqual(label_variants(["TB.", "tb", "TB."], items),
                         [dict(finding="tuberculosis", rows_by_label={"POSITIVE": [2], "UNCERTAIN": [3]})])
