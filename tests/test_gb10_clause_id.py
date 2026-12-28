import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from gb10_clause_id import ARMS, cases, payload, resolve
from gb10_clause_report import export, score


def rows():
    for i, (group, text, targets, _) in enumerate(cases()):
        raw = [dict(finding_id=k, clause_id=None, label="NOT_MENTIONED") for k in targets]
        reply = resolve(raw, text, targets)
        for arm in ARMS:
            yield dict(index=i, group=group, arm=arm, seconds=1, attempts=[dict(raw=raw, reply=reply)])


class ClauseID(unittest.TestCase):
    def setUp(self):
        self.text = "History: 舊資料. Alpha present.\nFindings: Alpha present."
        self.entry = dict(finding_id="alpha", label="POSITIVE", clause_id=3)

    def test_duplicate_phrase_and_unicode(self):
        data = payload(self.text, ["alpha"])
        self.assertEqual(data["report"], self.text)
        self.assertEqual(data["clauses"][-1], dict(clause_id=3, text="Alpha present"))
        result = resolve([self.entry], self.text, ["alpha"])[0]
        self.assertEqual(result["start"], self.text.rindex("Alpha"))
        self.assertEqual(self.text[result["start"]:result["end"]], "Alpha present")

    def test_malformed(self):
        for number in (True, 0, -1, 4, 1.0, None, "1"):
            with self.assertRaisesRegex(ValueError, "INVALID_CLAUSE_ID"):
                resolve([dict(self.entry, clause_id=number)], self.text, ["alpha"])
        for reply in ([], [self.entry]*2, [dict(self.entry, start=0)],
                      [dict(self.entry, label="NOT_MENTIONED")],
                      [dict(self.entry, finding_id="beta")]):
            with self.assertRaises(ValueError):
                resolve(reply, self.text, ["alpha"])

    def test_pairing(self):
        batch = list(rows())
        totals, _, pairs = score(batch)
        self.assertEqual((totals[0]["fields"],totals[0]["scored"]), (30,24))
        self.assertEqual(pairs["unrepresentable"], 6)
        self.assertEqual(pairs["kept"], 2)
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            score(batch[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(batch + batch[:1])
        batch[1]["attempts"][0]["reply"][0]["start"] = 8
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            score(batch)

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "predictions.jsonl").write_text("".join(json.dumps(x)+"\n" for x in rows()))
            (root / "settings.json").write_text("{}")
            export(root)
            book = load_workbook(root / "comparison.xlsx")
            self.assertEqual(book.worksheets[1].max_row, 73)
            self.assertEqual(book.worksheets[0]["G3"].value, 30)
