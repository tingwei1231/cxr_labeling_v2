import unittest

from cxr_location_review import extra, located


class LocationReviewTests(unittest.TestCase):
    def test_locations_and_negation(self):
        hits = located("Mild pulmonary infiltrations in bil. lower lung field(s). "
                       "No evidence of patchy consolidation over right perihilar and lower lung fields.")
        self.assertEqual(hits, {"infiltration": {1}, "consolidation": {0}})
        self.assertEqual(extra(hits, dict(infiltration=0, consolidation=1)), set(hits))
        self.assertFalse(extra(hits, dict(infiltration=1, consolidation=0)))

    def test_exclude_context_and_unparsed_suffix(self):
        for prefix in ("Clinical History: ", "Comparison: ", "Indication: ", "Possible ",
                       "Prior ", "No change in ", "Cannot exclude "):
            self.assertFalse(located(prefix + "infiltration over left lung.")["infiltration"])
        for phrase in ("Consolidation in bil. lungs either due to edema or infection.",
                       "Consolidation and/or mass in left lung.",
                       "Consolidation over left lung?",
                       "Consolidation in right lung has resolved."):
            self.assertFalse(located(phrase)["consolidation"])

    def test_mixed_statements_and_section_reset(self):
        hits = located("History: Consolidation over left lung._x000D_Findings: "
                       "Infiltration in right middle, left lower lung fields. "
                       "No infiltration over left lung.")
        self.assertEqual(hits, {"infiltration": {0, 1}, "consolidation": set()})
        for value in (0, 1):
            self.assertEqual(extra(hits, dict(infiltration=value, consolidation=0)), {"infiltration"})
