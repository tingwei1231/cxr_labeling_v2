import unittest

from cxr_review_ablation import ablate, metrics


class ReviewAblationTests(unittest.TestCase):
    def test_overlap_keeps_conflict_and_counts_fields_separately(self):
        rows = [({"candidate"}, {}), ({"candidate", "conflict"}, {"a": "FP"}),
                ({"cue"}, {"a": "FP", "b": "FN"}), (set(), {"c": "FN"})]
        rules = ablate(rows)
        candidate = rules["candidate"]
        self.assertEqual(candidate["overlap"], 1)
        self.assertEqual(candidate["unique_exact"], 1)
        self.assertEqual(candidate["without"]["FP"], 0)
        self.assertEqual(rules["conflict"]["without"], metrics(rows))
        self.assertEqual(rules["cue"]["unique_wrong"], 1)
        self.assertEqual(rules["cue"]["without"],
                         dict(review=2, remaining=2, wrong_reports=2,
                              FP=1, FN=2, reviewed_exact=1))
        self.assertEqual(rows[0][0], {"candidate"})

    def test_no_triggers(self):
        self.assertEqual(ablate([(set(), {})]), {})
