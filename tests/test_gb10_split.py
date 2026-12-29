import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_split import ARMS, batch, requests_for, settings
from gb10_split_report import export, score


def perfect():
    for i, group, text, targets, gold in batch():
        clauses = [c["text"] for c in heading_offsets(text)]
        for arm in ARMS:
            for names in requests_for(targets, arm):
                raw = []
                for name in names:
                    label, phrase = gold[name]
                    raw.append(dict(finding_id=name, label=label,
                                    clause_id=clauses.index(phrase)+1 if phrase else None))
                reply = resolve(raw, text, names, heading_offsets)
                yield dict(index=i, group=group, arm=arm, targets=names, seconds=1,
                           attempts=[dict(raw=raw, reply=reply)])


class SplitTest(unittest.TestCase):
    def test_partial_failure_and_cost(self):
        rows = list(perfect())
        bad = dict(error="UNEXPECTED_EVIDENCE",
                   raw=[dict(finding_id="alpha", label="NOT_MENTIONED", clause_id=1)])
        next(r for r in rows if r["index"] == 38 and r["targets"] == ["alpha"])["attempts"] = [bad, bad]
        totals, pairs, _ = score(reversed(rows))
        self.assertEqual(pairs, dict(gained=[], lost=[38]))
        self.assertEqual(totals[-1]["exact"], 31)
        self.assertEqual(totals[-1]["calls"], 33)
        self.assertEqual(totals[-1]["failed"], 1)
        self.assertEqual(totals[-2]["calls"], 16)

    def test_wrong_but_accepted(self):
        rows = list(perfect())
        attempt = rows[0]["attempts"][0]
        for k in ("raw", "reply"):
            attempt[k][0]["label"] = "POSITIVE"
        totals, pairs, _ = score(rows)
        self.assertEqual(totals[-2]["accepted_wrong"], 1)
        self.assertEqual(pairs["gained"], [30])

    def test_integrity(self):
        rows = list(perfect())
        for broken in (rows[1:], rows + rows[:1]):
            with self.assertRaises(ValueError):
                score(broken)
        rows[1]["attempts"][0]["reply"][0]["start"] = -1
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            score(rows)

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "settings.json").write_text(json.dumps(settings()))
            (root / "predictions.jsonl").write_text("\n".join(map(json.dumps, perfect())))
            totals, _ = export(root)
            self.assertEqual(totals[-1]["full"], 16)
            book = load_workbook(root / "comparison.xlsx", read_only=True)
            self.assertEqual(book["逐欄"].max_row, 65)
            book.close()
