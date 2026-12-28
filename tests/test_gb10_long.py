import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from gb10_long import ARMS, prepare, predict, reports
from gb10_long_report import export, score
from gb10_paired import PHRASES


def perfect():
    for i, (group, text, label, phrase) in enumerate(reports()):
        for arm in ARMS:
            view, shift, fallback = prepare(text, arm)
            start = view.index(phrase)
            entry = dict(finding_id="alpha", label=label, start=start, end=start + len(phrase))
            yield dict(index=i, group=group, arm=arm, attempts=[dict(reply=[entry])],
                       shift=shift, fallback=fallback, chars=len(view), seconds=1, label=label,
                       span=[start+shift, start+shift+len(phrase)])


class LongReports(unittest.TestCase):
    def test_new_and_regression_separate(self):
        batch = list(reports())
        self.assertEqual(len(set(t for _, t, _, _ in batch)), 31)
        new = [row for row in batch if row[0] == "new"]
        self.assertEqual(len(new), 24)
        self.assertEqual(len({r[3] for r in new}), 8)
        for _, text, _, phrase in new:
            self.assertNotIn(phrase, sum(PHRASES, ()))
            self.assertTrue(1500 < len(text) <= 3000)
            self.assertEqual(text.count(phrase), 1)

    def test_fallback(self):
        for text in ["History: Alpha.", "Findings: No other change.",
                     "Findings: Alpha. No alpha.", "Findings: Alpha.\nImpression: Stable.",
                     "Findings: Alphabet."]:
            self.assertEqual(prepare(text, "clause"), (text, 0, True))

    def test_original_offsets(self):
        text = "History: Alpha.\nFindings:  舊資料.   Alpha confirmed."
        entry = dict(finding_id="alpha", start=10, end=25, label="POSITIVE")
        with patch("gb10_long.classify", return_value=dict(attempts=[dict(reply=[entry])])):
            row = predict({}, text, "clause")
        self.assertEqual(row["span"], [text.rindex("Alpha"), len(text)-1])
        self.assertEqual(text[slice(*row["span"])], "Alpha confirmed")

    def test_integrity(self):
        rows = list(perfect())
        summary, _ = score(rows)
        self.assertEqual(summary["new"]["clause"]["exact"], 24)
        self.assertEqual(summary["regression"]["sections"]["positive"], 7)
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            score(rows[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(rows + rows[:1])
        rows[-1]["span"][0] += 1
        with self.assertRaisesRegex(ValueError, "SPAN_MISMATCH"):
            score(rows)

    def test_workbook(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "predictions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in perfect()))
            (root / "settings.json").write_text("{}")
            export(root)
            book = load_workbook(root / "comparison.xlsx")
            self.assertEqual(book.worksheets[1].max_row, 94)
            self.assertEqual(book.worksheets[0]["H2"].value, 24)
