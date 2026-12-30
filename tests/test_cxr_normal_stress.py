import unittest

from cxr_normal_stress import KEYS, NORMAL, TARGET, eligible, process, stress


class NormalStressTests(unittest.TestCase):
    def setUp(self):
        self.raw = dict.fromkeys(KEYS, 0)
        self.text = "Metallic clips."

    def test_only_agreeing_unmodified_candidate(self):
        rec = process(self.text, self.raw)
        self.assertTrue(eligible(rec, {TARGET}))
        for extra in ("scope:priority:C", "semantic:lung_review"):
            self.assertFalse(eligible(rec, {TARGET, extra}))
        self.assertFalse(eligible(process(self.text, self.raw, ["normal-v1"]), {TARGET}))
        rec["events"][0]["evidence"] = []
        self.assertFalse(eligible(rec, {TARGET}))

    def test_other_pipeline_reasons_and_invalid_inputs(self):
        for raw in (None, {}, {**self.raw, NORMAL: 1}):
            self.assertFalse(eligible(process(self.text, raw), {TARGET}))
        for text in ("", "History of pain. Metallic clips.", "Possible edema. Metallic clips."):
            self.assertFalse(eligible(process(text, self.raw), {TARGET}))

    def test_single_fault_blind_spots(self):
        raw = {**self.raw, "atelectasis": 1}
        before = raw.copy()
        faults = list(stress(self.text, raw))
        self.assertEqual(len(faults), 16)
        self.assertIn((NORMAL, "FP", False), faults)
        self.assertIn(("atelectasis", "FN", True), faults)
        self.assertIn(("edema", "FP", True), faults)
        self.assertEqual(raw, before)
