from copy import deepcopy
import unittest
from unittest.mock import patch

from cxr_semantic_review import AT, PT, NORMAL, DISEASES, compare, contrasts, inventory, signals
from dataset_audit import normalized_hash


class SemanticReview(unittest.TestCase):
    def test_context_and_explicit_terms(self):
        self.assertIn("lung_review", signals("Findings: Left lung shrinkage."))
        self.assertIn("apical_review", signals("Mild right apical  pleural\nchanges."))
        self.assertIn("both", signals("Bilateral apical pleural change."))
        for text in ("Kidney shrinkage. Clear lungs.", "No lung shrinkage.",
                     "Prior shrunken lung.", "Lung shrinkage. Atelectatic band.",
                     "Clinical history: lung shrinkage.\nFindings: clear lungs."):
            self.assertNotIn("lung_review",signals(text))
        for text in ("Comparison: Apical pleural changes.", "Possible apical pleural change.",
                     "Pleural thickening. Bilateral apical pleural change."):
            self.assertNotIn("apical_review",signals(text))

    def test_no_overwrite_and_no_double_count(self):
        rows = [dict(line=i, pending={"combined":i==2}, errors=err)
                for i,err in enumerate(({AT:"FP"}, {}, {PT:"FN"}, {NORMAL:"FN"}))]
        flags = [{"lung_review","apical_review"},{"lung_review"},{"apical_review"},set()]
        before = deepcopy(rows)
        result = compare(rows,flags)
        self.assertEqual(rows,before)
        self.assertEqual(result["both_rules"]["added"],[0,1])
        self.assertEqual(result["both_rules"]["added_exact"],1)
        self.assertEqual(result["both_rules"]["FN"],1)
        self.assertEqual(result["combined"]["FP"],1)

    def test_opposed_references(self):
        negative = dict.fromkeys(DISEASES,0)
        rows = [(3,dict(negative,**{NORMAL:0})),(4,dict(negative,**{NORMAL:1})),
                (5,dict(negative,**{NORMAL:0,PT:1}))]
        result = contrasts(rows,[set(),{"apical_review"},{"apical_review"}])
        self.assertEqual(result[1]["force_positive_fp"],[4])
        self.assertEqual(result[1]["force_negative_fn"],[5])
        self.assertEqual(result[2]["force_positive_fp"],[3])

    def test_exclusion_overlap_and_alignment(self):
        texts = ["Lung shrinkage.", "lung   shrinkage.", "Apical pleural changes.", "APICAL PLEURAL CHANGES."]
        rows = [(dict(source_key=str(i),projection="AP"),t) for i,t in enumerate(texts,2)]
        routes = [dict(m,route="candidate") for m,_ in rows]
        with patch("cxr_semantic_review.development",return_value=rows):
            stats,sample = inventory(None,{normalized_hash(texts[0])},routes)
            self.assertEqual(stats["union"],dict(all=4,outside=2,unique=1))
            self.assertEqual(stats["scope_overlap"]["candidate"],4)
            self.assertEqual(list(sample),[4])
            with self.assertRaisesRegex(ValueError,"ROUTING_MISMATCH"):
                inventory(None,set(),reversed(routes))
