import unittest

from cxr_transfer import compare, support
from cxr_induction import KEYS


class Transfer(unittest.TestCase):
    def compare_text(self, key, quote, label, prefix="", suffix="", count=5, code=0):
        cases = [(i, dict(dict.fromkeys(KEYS, 0), report=f"{quote}. {i}", **{key:code}))
                 for i in range(count)]
        item = dict(finding=key, start=len(prefix), end=len(prefix)+len(quote), label=label)
        result = compare(item, prefix+quote+suffix, support(cases))
        self.assertEqual(result["label"], label)
        return result["comparison"]

    def test_whole_report_and_asymmetry(self):
        self.assertEqual(self.compare_text("mass","A nodule","POSITIVE"),"方向分歧")
        self.assertEqual(self.compare_text("mass","A nodule","POSITIVE",suffix=". Another mass."),"無適用條件")
        self.assertEqual(self.compare_text("nodule","A mass","POSITIVE"),"無適用條件")
        self.assertEqual(self.compare_text("pneumonia","Consolidation","UNCERTAIN"),"編碼待確認")
        self.assertEqual(self.compare_text("pneumonia","Consolidation","UNCERTAIN",
                                           suffix=", c/w pneumonia."),"無適用條件")
        self.assertEqual(self.compare_text("pneumonia","Patchy infiltrates","UNCERTAIN"),"無適用條件")

    def test_context_and_independent_support(self):
        self.assertEqual(self.compare_text("cardiomegaly","Unremarkable heart size","POSITIVE",
                                           suffix=" and position no pulmonary edema"),"方向分歧")
        self.assertEqual(self.compare_text("effusion","pleural effusion","NEGATIVE",
                                           prefix="No evidence of ",code=1),"語境待確認")
        self.assertEqual(self.compare_text("effusion","Obliteration of left costophrenic angle",
                                           "POSITIVE",code=1),"陽性一致")
        self.assertEqual(self.compare_text("effusion","pleural effusion","POSITIVE",
                                           count=4,code=1),"醫師樣本不足或有分歧")
        row = dict(dict.fromkeys(KEYS,0),report="Cardiomegaly",cardiomegaly=1)
        self.assertIsNone(support(list(enumerate([row]*10)))["心臟擴大且非 borderline"]["code"])
        cases = [(i,dict(row,report=f"Cardiomegaly {i}",cardiomegaly=int(i>0))) for i in range(6)]
        self.assertIsNone(support(cases)["心臟擴大且非 borderline"]["code"])
