import unittest

from cxr_evidence_review import evidence, triggers
from cxr_trial import TERMS


class EvidenceReviewTests(unittest.TestCase):
    def test_all_fields(self):
        self.assertEqual(set(evidence("")), set(TERMS))
        for key, term in TERMS.items():
            with self.subTest(key=key):
                self.assertEqual(evidence(term)[key], "POSITIVE")
                self.assertEqual(evidence("No " + term)[key], "NEGATIVE")
                self.assertEqual(evidence("Possible " + term)[key], "UNCERTAIN")

    def test_sections_and_negation(self):
        labels = evidence("Clinical History: Mass. Comparison: Pneumonia._x000D_"
                          "Findings: No pneumothorax or pleural effusion. Impression: Pneumothorax.")
        self.assertEqual(labels["mass"], "ABSENT")
        self.assertEqual(labels["pneumonia"], "ABSENT")
        self.assertEqual(labels["effusion"], "NEGATIVE")
        self.assertEqual(labels["pneumothorax"], "MIXED")
        self.assertEqual(evidence("No mass and unknown finding.")["mass"], "UNCERTAIN")
        self.assertEqual(evidence("Mass and nodule.")["nodule"], "POSITIVE")

    def test_missing_is_not_negative(self):
        labels = evidence("Possible mass. No nodule. Pneumonia.")
        raw = dict.fromkeys(labels, 0)
        raw.update(mass=1, nodule=1, effusion=1)
        self.assertEqual(triggers(labels, raw, "conflict"), {"nodule", "pneumonia"})
        self.assertEqual(triggers(labels, raw, "missing_term"), {"nodule", "pneumonia", "effusion"})
        self.assertEqual(triggers(labels, raw, "require_support"),
                         {"nodule", "pneumonia", "effusion", "mass"})
