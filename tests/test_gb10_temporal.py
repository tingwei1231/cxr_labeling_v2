from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from gb10_clause_id import resolve
from gb10_context import ABS, NEG, POS
from gb10_headers import heading_offsets
from gb10_history_report import write_report
from gb10_temporal import batch
from gb10_temporal_report import POLICIES, cue, decisions, evaluate


def candidates():
    for i, group, text, targets, gold in batch():
        clauses = [c["text"] for c in heading_offsets(text)]
        raw = []
        for name in targets:
            label, phrase = gold[name]
            number = clauses.index(phrase)+1 if phrase else None
            if i == 162 and label == ABS:
                label, number = POS, 1
            if i == 170 and number == 1:
                label, number = ABS, None
            raw.append(dict(finding_id=name, label=label, clause_id=number))
        reply = resolve(raw, text, targets, heading_offsets)
        yield dict(index=i, group=group, arm="hybrid", targets=targets, seconds=1,
                   attempts=[dict(raw=raw, reply=reply)])


class TemporalTest(unittest.TestCase):
    def test_cues(self):
        self.assertEqual(cue("Alpha has resolved"), NEG)
        self.assertEqual(cue("No interval change in alpha"), POS)
        self.assertEqual(cue("Previously seen alpha is no longer visible"), NEG)
        self.assertEqual(cue("Prior alpha"), ABS)
        for phrase in ("No new alpha", "Possible new alpha", "Alpha not resolved",
                       "Alpha is unchanged or resolved", "Alpha"):
            self.assertIsNone(cue(phrase))

    def test_target_and_scope(self):
        text = "Comparison: New alpha and resolved beta."
        self.assertTrue(decisions(text, "alpha", POS, 12, len(text)-1)[0]["temporal"])
        text = "History: New alpha.\nFindings: No beta."
        self.assertTrue(all(decisions(text, "alpha", POS, 9, 18)[0].values()))
        self.assertFalse(any(decisions(text, "beta", NEG, text.index("No"), len(text)-1)[0].values()))

    def test_missing_evidence_and_past(self):
        past = "Comparison: Prior alpha."
        flags, _ = decisions(past, "alpha", ABS, None, None)
        self.assertTrue(flags["all_comparison"])
        self.assertFalse(flags["temporal"])
        flags, _ = decisions("Comparison: New alpha.", "alpha", ABS, None, None)
        self.assertFalse(flags["cited"])
        self.assertTrue(flags["temporal"])

    def test_pair_counts_and_export(self):
        result = evaluate(candidates(), batch())
        totals = result[0][-4:]
        self.assertEqual([r["missed"] for r in totals], [2, 0, 1, 0])
        self.assertEqual([r["correct_review"] for r in totals], [0, 30, 23, 0])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            write_report(root, [("新增", root, result, {})], [*POLICIES, "原因"])
            book = load_workbook(root/"comparison.xlsx", read_only=True)
            self.assertEqual(book["新增證據"].max_column, 16)
            self.assertEqual(book["新增分流"].max_row, 129)
            book.close()
