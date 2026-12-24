from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from evaluation import evaluate, interval


class Evaluation(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.gold = Path(temp.name) / "gold.csv"
        self.store = Mock()

    def score(self, pairs):
        data = ["report_id,finding_id,label"]
        results = []
        for report, finding, truth, value in pairs:
            data.append(f"{report},{finding},{truth}")
            if value is not None:
                failed = value == "INFERENCE_FAILED"
                pending = value in ("UNRESOLVED", "NEEDS_REVIEW") or failed
                results.append(dict(report_id=str(report), finding_id=finding, label=None if pending else value,
                                    decision_status="NEEDS_REVIEW" if failed else value,
                                    reason_code="MODEL_RETRY_EXHAUSTED" if failed else None))
        self.gold.write_text("\n".join(data))
        self.store.results.return_value = results
        return evaluate(self.store, "job", self.gold)

    def test_binary_and_report_denominators(self):
        pos, neg = "POSITIVE", "NEGATIVE"
        r = self.score([(1,"a",pos,pos), (2,"a",pos,neg), (3,"a",neg,pos), (4,"a",neg,neg),
                        (1,"b",pos,pos), (2,"b",neg,neg), (3,"b",neg,neg), (4,"b",neg,neg)])
        m = r["overall"]
        self.assertEqual([m[k] for k in ("TP", "FP", "TN", "FN")], [2,1,4,1])
        self.assertEqual((m["accuracy"], m["specificity"], m["precision"], m["recall"]), (.75,.8,2/3,2/3))
        self.assertEqual((r["exact_reports"], r["exact_match"]), (2,.5))
        self.assertEqual((r["micro_f1"], r["macro_f1"]), (2/3,.75))
        self.assertAlmostEqual(r["exact_match_ci95"][0], .150039, places=5)
        self.assertAlmostEqual(interval(1, 1)[0], .20655, places=5)

    def test_no_silent_negatives(self):
        r = self.score([(1,"a","POSITIVE",None), (2,"a","NEGATIVE","INFERENCE_FAILED"),
                        (3,"a","POSITIVE","UNRESOLVED"), (4,"a","NEGATIVE","NEEDS_REVIEW"),
                        (5,"a","UNCERTAIN","UNCERTAIN"), (6,"a","POSITIVE","POSITIVE"),
                        (6,"b","NOT_MENTIONED","NOT_MENTIONED")])
        m = r["findings"]["a"]
        self.assertEqual([m[k] for k in ("missing","inference_failed","needs_review","unresolved")], [1]*4)
        self.assertEqual((m["TN"], m["FN"], m["recall"], m["specificity"]), (0,0,1/3,0))
        self.assertEqual((m["f1"], m["uncertainty_recall"]), (.5,1))
        self.assertEqual((r["overall"]["accuracy"], r["exact_match"]), (3/7,2/6))
        self.assertEqual((r["partial_gold_reports"], r["macro_findings"]), (5,1))
        self.assertIsNone(r["findings"]["b"]["precision_ci95"])
        self.assertIsNone(r["findings"]["b"]["f1"])

    def test_invalid_or_duplicate_keys(self):
        for file in ("label", "report_id,finding_id,label\n,a,POSITIVE",
                     "report_id,finding_id,label\nx,a,POSITIVE\nx,a,NEGATIVE"):
            self.gold.write_text(file)
            with self.assertRaises(ValueError):
                evaluate(self.store, "job", self.gold)
        self.score([(1, "a", "NEGATIVE", "NEGATIVE")])
        self.store.results.return_value *= 2
        with self.assertRaisesRegex(ValueError, "DUPLICATE_PREDICTION"):
            evaluate(self.store, "job", self.gold)
