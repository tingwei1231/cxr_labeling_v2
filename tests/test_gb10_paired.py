import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from gb10_paired import cases, classify
from gb10_paired_report import export, score


def perfect():
    for index, (group, text, gold) in enumerate(cases()):
        reply = [dict(finding_id=target, label=label, start=text.index(phrase),
                      end=text.index(phrase) + len(phrase)) for target, (label, phrase) in gold.items()]
        for enhanced in (False, True):
            yield dict(index=index, enhanced=enhanced, group=group, seconds=2.0,
                       attempts=[dict(reply=[item.copy() for item in reply])])


class Paired(unittest.TestCase):
    def test_synthetic_inputs(self):
        batch = list(cases())
        self.assertEqual(len({text for _, text, _ in batch}), 100)
        self.assertEqual(sum(len(gold) for _, _, gold in batch), 120)
        for group, text, gold in batch:
            self.assertLessEqual(len(text), 3000)
            self.assertEqual(len(text) > 1500, group == "long")
            for _, phrase in gold.values():
                self.assertEqual(text.count(phrase), 1)

    def test_retry_without_reference(self):
        _, text, gold = next(cases())
        with patch("gb10_paired.request", side_effect=[[], []]) as request:
            result = classify({}, text, list(gold))
        self.assertEqual(len(result["attempts"]), 2)
        self.assertEqual(result["attempts"][1]["error"], "MODEL_TARGET_MISSING")
        _, report, targets, context = request.call_args.args
        self.assertEqual(report, text)
        self.assertEqual(targets, ["alpha"])
        self.assertEqual(set(context["alpha"]), {"rules"})

    def test_paired_scoring(self):
        rows = list(perfect())
        rows[0]["attempts"] = [dict(error="MODEL_TARGET_MISSING")] * 2
        rows[3]["attempts"][0]["reply"][0]["start"] += 1
        rows[6]["attempts"][0]["reply"][1]["label"] = "POSITIVE"
        report, _ = score(rows)
        stats = report["totals"]["all"]
        self.assertEqual(stats["baseline"]["both"], 118)
        self.assertEqual(stats["baseline"]["valid"], 99)
        self.assertEqual(stats["baseline"]["requests"], 101)
        self.assertEqual(stats["offsets"]["labels"], 120)
        self.assertEqual(stats["offsets"]["spans"], 119)
        self.assertEqual(stats["offsets"]["reports_per_min"], 30)
        self.assertEqual((report["gained"], report["lost"]), (2, 1))
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            score(rows[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(rows + rows[:1])

    def test_reopen_summary(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "predictions.jsonl").write_text("".join(json.dumps(row)+"\n" for row in perfect()))
            (root / "settings.json").write_text("{}")
            export(root)
            book = load_workbook(root / "comparison.xlsx")
            self.assertEqual(book.worksheets[0]["H2"].value, 120)
            self.assertEqual(book.worksheets[2].max_row, 201)
            self.assertEqual(json.loads((root / "summary.json").read_text())["both_correct"], 100)
            with self.assertRaises(FileExistsError):
                export(root)
