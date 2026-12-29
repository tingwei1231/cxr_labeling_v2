import unittest

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_history import batch
from gb10_history_report import evaluate, flag, source


def candidates():
    for i, group, text, targets, gold in batch():
        clauses = [c["text"] for c in heading_offsets(text)]
        raw = []
        for name in targets:
            label, phrase = gold[name]
            number = clauses.index(phrase)+1 if phrase else None
            if not phrase:
                label, number = "POSITIVE", 1
            raw.append(dict(finding_id=name, label=label, clause_id=number))
        reply = resolve(raw, text, targets, heading_offsets)
        yield dict(index=i, group=group, arm="hybrid", targets=targets, seconds=1,
                   attempts=[dict(raw=raw, reply=reply)])


class HistoryTest(unittest.TestCase):
    def test_headers_and_offsets(self):
        text = "  CLINICAL  HISTORY : Prior alpha.\r\nFindings: No alpha."
        start = text.index("Prior")
        end = text.index(".")
        self.assertFalse(flag(text, start, end, "history"))
        self.assertTrue(flag(text, start, end, "extended"))
        self.assertFalse(flag(text, text.index("No"), len(text)-1, "extended"))
        self.assertFalse(flag(text, None, None, "extended"))
        with self.assertRaisesRegex(ValueError, "INVALID_SPAN"):
            source(text, start, len(text), True)

    def test_body_and_comparison(self):
        for text in ("Findings: Review of clinical history: no alpha.", "Comparison: Prior alpha."):
            self.assertFalse(flag(text, text.index(":")+2, len(text)-1, "extended"))

    def test_paired_policies(self):
        totals, reports, evidence = evaluate(candidates(), batch())
        self.assertEqual(len(reports), 96)
        self.assertEqual(len(evidence), 64)
        self.assertEqual([r["missed"] for r in totals[-3:]], [24, 16, 8])
        self.assertEqual([r["added"] for r in totals[-3:]], [0, 8, 16])
        self.assertTrue(all(r["passed"] == 8 and not r["correct_review"] for r in totals[-3:]))

    def test_bad_replay(self):
        rows = list(candidates())
        with self.assertRaisesRegex(ValueError, "MISSING_REQUEST"):
            evaluate(rows[1:], batch())
        rows[0]["attempts"][0]["reply"][0]["start"] = 0
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            evaluate(rows, batch())

    def test_missing_result_not_counted_twice(self):
        row = next(candidates())
        bad = dict(error="TimeoutError")
        split = [dict(row, attempts=[bad])]
        for item in row["attempts"][0]["raw"]:
            name = item["finding_id"]
            attempts = [bad, bad]
            if name == "beta":
                reply = resolve([item], batch()[0][2], [name], heading_offsets)
                attempts = [dict(raw=[item], reply=reply)]
            split.append(dict(row, targets=[name], attempts=attempts))
        totals, _, _ = evaluate(split, batch()[:1])
        self.assertEqual(totals[-1]["review"], 1)
        self.assertEqual(totals[-1]["hit"], 1)
        self.assertEqual(totals[-1]["added"], 0)
