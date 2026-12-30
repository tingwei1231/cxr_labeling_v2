import unittest

from borderline_audit import candidate, form, still_review
from cxr_pipeline import KEYS, NORMAL, process


class BorderlineAuditTests(unittest.TestCase):
    def test_closed_forms(self):
        self.assertEqual(form("  BORDERLINE  cardiomegaly."), "borderline cardiomegaly")
        self.assertEqual(form("Heart size is borderline."), "heart size is borderline")
        self.assertEqual(form("Borderline cardiomegaly with edema."), "other_cardiomegaly_word")
        self.assertEqual(form("Borderline unknown text."), "other")

    def test_only_single_unqualified_sentence(self):
        phrase = "Borderline cardiomegaly."
        self.assertTrue(candidate(phrase))
        for text in ("History:\n"+phrase, "Comparison:\n"+phrase, "No "+phrase,
                     phrase+" Possible mass.", phrase+phrase, "Borderline heart size."):
            self.assertFalse(candidate(text))

    def test_retain_conflict_scope_and_other_candidates(self):
        phrase = "Borderline cardiomegaly. Metallic clips."
        raw = dict.fromkeys(KEYS,0)
        reasons = {"language_or_candidate"}
        rec = process(phrase, raw)
        self.assertFalse(still_review(phrase, rec, reasons))
        self.assertIn("uncertain", rec["reasons"])
        self.assertTrue(still_review(phrase, rec, reasons | {"scope"}))
        self.assertTrue(still_review(phrase, process(phrase,{**raw,NORMAL:1}), reasons))
        text = phrase+" History of pain."
        self.assertTrue(still_review(text, process(text,raw), reasons))
