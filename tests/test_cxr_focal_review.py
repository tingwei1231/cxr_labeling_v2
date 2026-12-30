import unittest

from cxr_focal_review import cues, flags


class FocalReviewTests(unittest.TestCase):
    def test_size_and_pairs(self):
        for phrase, key in (
            ("A 1.2 cm lung mass in right upper lung.", "mass"),
            ("6mm pulmonary nodule over left lung field.", "nodule"),
            ("Nodules and infiltration over bilateral lung fields.", "nodule"),
            ("Consolidation and nodules in right lower lung field (s).", "nodule"),
            ("Plate atelectasis in bilateral middle, lower lung fields.", "atelectasis"),
        ):
            self.assertEqual(cues(phrase), {key})
            self.assertEqual(flags({key}, {key: 0}, "direct"), {key})
            self.assertFalse(flags({key}, {key: 1}, "combined"))

    def test_density_is_optional(self):
        hits = cues("History: Mass in left lung._x000D_Findings: Nodular density(ies) over right lung.")
        self.assertEqual(hits, {"density"})
        self.assertFalse(flags(hits, {"nodule": 0}, "direct"))
        self.assertEqual(flags(hits, {"nodule": 0}, "density"), {"nodule"})

    def test_uncertain_compound_is_report_level(self):
        hits = cues("Consolidation and/or mass with atelectasis in medial left upper lung fields.")
        self.assertEqual(hits, {"ambiguous"})
        self.assertFalse(flags(hits, {}, "density"))
        self.assertEqual(flags(hits, {}, "combined"), {"ambiguous"})

    def test_exclusions(self):
        for prefix in ("Comparison: ", "Indication: ", "Clinical history: ", "Possible ", "No "):
            self.assertFalse(cues(prefix + "mass in right lung."))
        self.assertFalse(cues("Nodular density at right lower lung maybe due to nipple(s)."))
        self.assertFalse(cues("Focal atelectasis in left lung cannot be excluded."))
