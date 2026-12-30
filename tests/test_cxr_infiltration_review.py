import unittest

from cxr_infiltration_review import variants, trigger


class InfiltrationReviewTests(unittest.TestCase):
    def test_plural(self):
        for site in ("right middle, left lower", "bilateral lower"):
            hits = variants(f"Pulmonary infiltration(s) in {site} lung field (s).")
            self.assertEqual(hits, {"plural"})
            self.assertFalse(trigger(hits, {"infiltration": 0}, "baseline"))
            self.assertTrue(trigger(hits, {"infiltration": 0}, "plural"))
            self.assertTrue(trigger(hits, {"infiltration": 0}, "spelling"))
            self.assertFalse(trigger(hits, {"infiltration": 1}, "spelling"))

    def test_typo_separate(self):
        hits = variants("Infiltration(s) over bialteral lung fields.")
        self.assertEqual(hits, {"spelling"})
        self.assertFalse(trigger(hits, {"infiltration": 0}, "plural"))
        self.assertTrue(trigger(hits, {"infiltration": 0}, "spelling"))

    def test_context_and_existing_coverage(self):
        phrase = "Infiltration(s) in left lung field (s)"
        for prefix in ("Clinical history: ", "Indication: ", "Comparison: ", "No ",
                       "Possible ", "No evidence of ", "Prior "):
            self.assertFalse(variants(prefix + phrase))
        self.assertFalse(variants(phrase + " cannot be excluded."))
        self.assertFalse(variants("Infiltration in left lung field(s)."))
        self.assertFalse(variants("Infiltration(s) in bialterally lower lungs."))
