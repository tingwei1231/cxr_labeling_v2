import unittest

from borderline_contrast import features, profile, paired, KEY, KEYS
from cxr_pipeline import process


class ContrastTests(unittest.TestCase):
    def test_other_profile_includes_normality(self):
        row = dict.fromkeys(KEYS, 0)
        self.assertEqual(profile(row), profile({**row, KEY:1}))
        self.assertNotEqual(profile(row), profile({**row, "no_abnormalities":1}))

    def test_context_and_projection(self):
        text = "Borderline cardiomegaly. Consolidation in left lower lung. Pleural effusion."
        flags = features("Chest A-P View", text)
        self.assertTrue({"view_AP","located_consolidation","explicit_effusion"} <= flags)
        self.assertNotIn("other_cardiac", flags)
        self.assertIn("other_cardiac", features("Chest P-A View", text+" Normal heart size."))

    def test_negation_and_history_are_not_joint_hits(self):
        text = "History: Pleural effusion. Findings: No consolidation in left lower lung."
        self.assertFalse({"explicit_effusion","located_consolidation"} & features("AP",text))

    def test_matching_requires_same_view_and_other_labels(self):
        raw = dict.fromkeys(KEYS,0)
        raw[KEY] = 1
        text = "Borderline cardiomegaly."
        ref = dict(raw,report=text,view="Chest A-P View")
        cases = [(1,{**ref,KEY:0}), (2,ref), (3,dict(ref,view="Chest P-A View")),
                 (4,dict(ref,effusion=1))]
        result = paired(cases,[process(text,raw) for _ in cases])
        matches = result["same_view_and_other_labels"]
        self.assertEqual(len(matches),1)
        self.assertFalse(matches[0]["model_differences"])
        with self.assertRaisesRegex(ValueError,"EXPECTED_SINGLE_NEGATIVE"):
            paired([],[])
