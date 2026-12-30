from collections import Counter
import unittest

from review_floor import classify, report


class ReviewFloorTests(unittest.TestCase):
    def test_overlap_counts_reports_once(self):
        result = report(Counter({():4, ("history",):2, ("history","uncertain"):3,
                                 ("history","scope","uncertain"):1}))
        self.assertEqual((result["rows"],result["minimum"],result["pending_model"]), (10,6,4))
        self.assertEqual(result["overlap"],4)
        self.assertEqual(result["reasons"]["history"],dict(hits=6,exclusive=2,overlap=4))
        self.assertEqual(result["reasons"]["scope"]["exclusive"],0)

    def test_frozen_bucket_expands(self):
        meta = dict(source_key="1",view="Chest A-P View")
        _,_,broad,detail = classify((meta,"History of pain. Possible mass."))
        self.assertIn("language_or_candidate",broad)
        self.assertTrue({"history","uncertain"} <= set(detail))
        self.assertNotIn("language_or_candidate",detail)

    def test_normal_candidate_alone_is_not_mandatory(self):
        meta = dict(source_key="1",view="Chest A-P View")
        _,_,broad,detail = classify((meta,"Metallic clips."))
        self.assertNotIn("language_or_candidate",broad)
        self.assertNotIn("candidate:normal-v1",detail)
