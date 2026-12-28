import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from gb10_clause_id import payload, resolve
from gb10_headers import ARMS, fixtures, heading_offsets
from gb10_headers_report import score, export
from inference import clause_offsets


def rows():
    for i, (group, text, target, label, phrase) in enumerate(fixtures()):
        for arm, splitter in ARMS.items():
            idx = next(j for j, c in enumerate(splitter(text), 1) if phrase in c["text"])
            raw = [dict(finding_id=target, label=label, clause_id=idx)]
            reply = resolve(raw, text, [target], splitter)
            yield dict(index=i, group=group, arm=arm, seconds=1, attempts=[dict(raw=raw, reply=reply)])


class Headers(unittest.TestCase):
    def test_positions(self):
        text = "History: 先前影像.\r\n REPORT ：  Alpha seen.\nReport: Alpha seen."
        result = heading_offsets(text)
        self.assertEqual([c["text"] for c in result], ["先前影像", "Alpha seen", "Alpha seen"])
        self.assertEqual(result[-1]["start"], text.rindex("Alpha"))
        for c in result:
            self.assertEqual(text[c["start"]:c["end"]], c["text"])
        self.assertEqual(payload(text, ["alpha"], heading_offsets)["report"], text)
        self.assertEqual(payload(text, ["alpha"])["clauses"][1]["text"], "REPORT ：  Alpha seen")

    def test_body_and_empty_heading(self):
        for text in ["Measurements: 3:1.", "Findings: Report: Alpha.", "One. Report: Alpha.",
                     "The report: Alpha.", "Reportable: Alpha.", "Unknown: Alpha."]:
            self.assertEqual(heading_offsets(text), clause_offsets(text))
        self.assertEqual(heading_offsets("Report:\nAlpha.")[0]["start"], 8)
        self.assertEqual(heading_offsets("Report:"), [])

    def test_fixture_coverage(self):
        self.assertEqual(len({r[1] for r in fixtures()}), 30)
        totals, _, pairs = score(rows())
        self.assertEqual(totals[0]["exact"], 12)
        self.assertEqual(totals[1]["exact"], 30)
        self.assertEqual(totals[-1]["changed"], 0)
        self.assertEqual(pairs["gained"], 18)

    def test_invalid_replay(self):
        batch = list(rows())
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            score(batch[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(batch+batch[:1])
        batch[1]["attempts"][0]["reply"][0]["start"] = 0
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            score(batch)

    def test_workbook(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text("{}")
            (root / "predictions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows()))
            export(root)
            book = load_workbook(root / "comparison.xlsx")
            self.assertEqual(book.worksheets[0]["H3"].value, 30)
            self.assertEqual(book.worksheets[1].max_row, 61)
