import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from gb10_context import ARMS, cases, prepare, route
from gb10_context_report import export, score


def simulated():
    for i, (group, text, targets, gold) in enumerate(cases()):
        for arm in ARMS:
            view, shift, fallback = prepare(text, arm)
            reply = []
            for key in targets:
                label, phrase = gold[key] if gold else ("NOT_MENTIONED", None)
                if phrase and phrase in view:
                    a = view.index(phrase)
                    reply.append(dict(finding_id=key, label=label, start=a, end=a+len(phrase)))
                else:
                    reply.append(dict(finding_id=key, label="NOT_MENTIONED", start=None, end=None))
            yield dict(index=i, arm=arm, group=group, shift=shift, fallback=fallback,
                       attempts=[dict(reply=reply)])


class Context(unittest.TestCase):
    def test_routing(self):
        self.assertEqual(route("Findings: Alpha.", ["alpha"]), "sections")
        self.assertEqual(route("History: ALPHA.\nFindings: Clear.", ["alpha"]), "full")
        self.assertEqual(route("No beta.\nFindings: Alpha.", ["alpha", "beta"]), "full")
        for text in ("No alpha.", "Findings:   ", "Impression: No alpha.\nFindings: Alpha."):
            self.assertEqual(route(text, ["alpha"]), "review")

    def test_coverage_and_remapping(self):
        self.assertEqual(len(set(text for _, text, _, _ in cases())), 30)
        totals, _ = score(simulated())
        full, cropped, policy = totals[:3]
        self.assertEqual((full["fields"], full["complete"]), (30, 24))
        self.assertEqual(cropped["lost"], 8)
        self.assertEqual(cropped["complete"], 16)
        self.assertEqual((policy["review"], policy["scored"], policy["lost"]), (14, 16, 0))
        self.assertEqual(policy["exact"], policy["fields"])

    def test_input_mismatch(self):
        batch = list(simulated())
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            score(batch[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(batch + batch[:1])
        batch[1]["shift"] += 1
        with self.assertRaisesRegex(ValueError, "INPUT_MISMATCH"):
            score(batch)

    def test_invalid_counts_as_failure(self):
        batch = list(simulated())
        batch[0]["attempts"] = [dict(error="MODEL_TARGET_MISSING")]*2
        totals, _ = score(batch)
        self.assertEqual(totals[0]["labels"], 29)
        self.assertEqual(totals[0]["exact"], 29)

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "settings.json").write_text("{}")
            (root / "predictions.jsonl").write_text("".join(json.dumps(r)+"\n" for r in simulated()))
            export(root)
            book = load_workbook(root / "comparison.xlsx")
            self.assertEqual(book.worksheets[0].max_row, 19)
            self.assertEqual(book.worksheets[0]["H3"].value, 8)
            self.assertEqual(book.worksheets[0]["E3"].value, 14)
