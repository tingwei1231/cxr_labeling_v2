import unittest

from cxr_induction import KEYS, analyze, features


def case(text, **labels):
    return dict(dict.fromkeys(KEYS, 0), report=text, other=None, **labels)


class InductionTest(unittest.TestCase):
    def test_report_counts_and_duplicate_conflicts(self):
        data = [(2, case("Nodules.", nodule=1)), (3, case(" NODULES. ", nodule=0))]
        result = analyze(data)
        self.assertEqual(result["unique"], 1)
        self.assertEqual(result["conflicts"], 1)
        self.assertEqual(result["exceptions"], [[3,"nodule",1,0]])
        self.assertEqual(sum(c[0]+c[1]+c[-1] for c in result["counts"].values()), 32)

    def test_additional_patterns_are_report_specific(self):
        data = [(2, case("Obliteration of left costophrenic angle.", effusion=1)),
                (3, case("Nodular density, nipple shadow.")),
                (4, case("Nodules.", nodule=1)),
                (5, case("Consolidation.", consolidation=1))]
        result = analyze(data)
        self.assertFalse(result["exceptions"])
        self.assertEqual(result["counts"]["nodule"]["hit1"], 1)
        self.assertEqual(result["counts"]["pneumonia"]["hit"], 0)
        self.assertFalse(features("Obliteration of heart border. Costophrenic angle.")[1]["angle"])

    def test_normal_is_independent(self):
        result = analyze([(2, case("No definite active lung lesion.", no_abnormalities=0)),
                          (3, case("Suspect pneumonia.", pneumonia=-1))])
        self.assertEqual(result["counts"]["pneumonia"][-1], 1)
        self.assertIn([2,"no_abnormalities",1,0],result["exceptions"])
        self.assertEqual(result["markers"]["suspect"], 1)
