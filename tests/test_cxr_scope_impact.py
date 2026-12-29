from copy import deepcopy
import unittest

from cxr_induction import KEYS, NORMAL
from cxr_scope_impact import analyze


def fixture():
    answers, records, scopes = [], [], []
    for i, (code, route, pending) in enumerate((
        ("C","priority",False), ("E","priority",True), ("A","review",False),
        ("E","insufficient",False), ("E","priority",False)),2):
        raw = dict.fromkeys(KEYS,0)
        gold = raw.copy()
        if i == 2:
            raw[NORMAL] = 1
        if i in (3,5):
            gold["nodule"] = 1
        answers.append((i,gold))
        records.append(dict(raw=raw, output=raw.copy(), status="pending" if pending else "unflagged"))
        scopes.append(dict(line=i,code=code,route=route,reason="test"))
    return answers,records,scopes


class Impact(unittest.TestCase):
    def test_union_preserves_prior_and_errors(self):
        batch = fixture()
        snapshot = deepcopy(batch)
        result, per_key, details = analyze(*batch)
        self.assertEqual(batch,snapshot)
        self.assertEqual(len(per_key),4*len(KEYS))
        self.assertEqual(len(details),3)
        self.assertEqual(result["raw"]["FP"],1)
        self.assertEqual(result["raw"]["FN"],2)
        self.assertEqual(sum(result["raw"].values()),5*len(KEYS))
        p = result["policies"]
        self.assertEqual(p["baseline"]["normal_FP"],1)
        self.assertEqual(p["sites"]["added"],[2])
        self.assertEqual(p["priority"]["added"],[2,6])
        self.assertEqual(p["combined"]["added"],[2,4,6])
        self.assertEqual(p["combined"]["review"],4)
        self.assertEqual(p["combined"]["added_exact"],2)
        self.assertEqual(p["combined"]["disease_FN"],1)
        self.assertEqual(p["combined"]["normal_FP"],0)

    def test_no_remaining_denominator(self):
        batch = fixture()
        for r in batch[1]:
            r["status"]="pending"
        totals = analyze(*batch)[0]["policies"]
        self.assertTrue(all(t["remaining"]==0 and not t["added"] for t in totals.values()))

    def test_reject_unpaired_or_modified(self):
        for change in ("order","simulated","incomplete","duplicate","invalid_scope"):
            a,r,s = fixture()
            if change=="order":
                s.reverse()
            elif change=="simulated":
                r[0]["output"][NORMAL]=0
            elif change=="incomplete":
                a.pop()
            elif change=="duplicate":
                a.append(a[0]); r.append(r[0]); s.append(s[0])
            else:
                s[0]["route"]="candidate"
            with self.assertRaises(ValueError):
                analyze(a,r,s)
