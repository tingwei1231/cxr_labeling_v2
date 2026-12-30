from collections import Counter, defaultdict
import unittest

from uncertain_audit import add, contexts


class UncertainAuditTests(unittest.TestCase):
    def stats(self, text):
        stats = defaultdict(Counter)
        add(stats, list(contexts(text)))
        return stats

    def test_occurrence_and_report_denominators(self):
        stats = self.stats("Possible mass. Possible nodule. Maybe pneumonia.")
        self.assertEqual(stats["occurrences"]["possible"], 2)
        self.assertEqual(stats["triggers"]["possible"], 1)
        self.assertEqual(stats["reports"]["multiple_terms"], 1)
        self.assertFalse(stats["sole_trigger"])
        self.assertEqual(stats["features"]["direct_term"], 1)

    def test_background_and_current_section(self):
        stats = self.stats("Clinical history: R/O mass. Comparison: Possible nodule.")
        self.assertEqual(stats["reports"]["only_background"], 1)
        stats = self.stats("Indication: R/O mass._x000D_Findings: Possible pneumonia.")
        self.assertFalse(stats["reports"]["only_background"])
        self.assertEqual(stats["features"]["current_section_term"], 1)
        self.assertNotIn("current_section_term", stats["by_term_r/o"])

    def test_negative_context_and_boundaries(self):
        stats = self.stats("No mass. Cannot be excluded; no edema.")
        self.assertEqual(stats["sole_trigger"]["cannot be excluded"], 1)
        self.assertEqual(stats["reports"]["no_same_sentence_term"], 1)
        self.assertFalse(stats["features"])
        stats = self.stats("No change, possible 1.2 cm mass without edema.")
        self.assertTrue({"negative_before","negative_after","direct_term"} <= stats["features"].keys())
        self.assertEqual(stats["sections"]["unknown"], 1)

    def test_template_and_frozen_boundaries(self):
        stats = self.stats("Nodular density maybe due to nipple(s).")
        self.assertTrue({"nodular","due_to","nipple"} <= stats["features"].keys())
        self.assertFalse(list(contexts("_x000D_possible mass.")))

    def test_borderline_partition_is_report_level(self):
        stats = self.stats("Borderline cardiomegaly. Borderline heart size.")
        self.assertEqual(stats["borderline_only"], {"cardiomegaly_word|heart_size_word": 1})
        self.assertEqual(self.stats("Borderline. Heart size normal.")["borderline_only"], {"other":1})
        self.assertFalse(self.stats("Borderline heart size. Possible mass.")["borderline_only"])
