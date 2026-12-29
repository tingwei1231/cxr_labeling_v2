import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_hybrid import ARMS, cases, config, predict
from gb10_split_report import export, score


def simulated(*, exhaust=False, wrong=False):
    cfg = config()
    for i, group, text, targets, gold in cases():
        clauses = [c["text"] for c in heading_offsets(text)]

        def respond(model, report, names, splitter, *, response_format, retry):
            raw = []
            for name in names:
                label, phrase = gold[name]
                raw.append(dict(finding_id=name, label=label,
                                clause_id=clauses.index(phrase)+1 if phrase else None))
            if i == 38 and "alpha" in names and (len(names) == 2 or exhaust):
                next(r for r in raw if r["finding_id"] == "alpha")["clause_id"] = 1
                bad = dict(raw=raw, error="UNEXPECTED_EVIDENCE")
                return dict(attempts=[bad] * (2 if retry else 1), seconds=2 if retry else 1)
            if wrong and i == 30 and not retry:
                raw[0]["label"] = "POSITIVE"
            reply = resolve(raw, report, names, splitter)
            return dict(attempts=[dict(raw=raw, reply=reply)], seconds=1)

        with patch("gb10_hybrid.by_id", side_effect=respond):
            for arm in ARMS:
                for row in predict(cfg, text, targets, arm):
                    yield dict(index=i, group=group, arm=arm, **row)


class HybridTest(unittest.TestCase):
    def test_fallback_cost(self):
        totals, pairs, _ = score(simulated(), hybrid=True)
        self.assertEqual(pairs["fallback"], [38])
        self.assertEqual(pairs["joint"]["gained"], [38])
        self.assertEqual(pairs["review"], [])
        self.assertEqual([r["calls"] for r in totals[-3:]], [21, 40, 22])
        self.assertEqual(totals[-1]["full"], 20)

    def test_review_partial_and_silent_error(self):
        totals, pairs, _ = score(simulated(exhaust=True, wrong=True), hybrid=True)
        self.assertEqual(pairs["review"], [38])
        self.assertEqual(pairs["fallback"], [38])
        self.assertEqual(pairs["joint"]["lost"], [30])
        self.assertEqual(totals[-1]["accepted_wrong"], 1)
        self.assertEqual(totals[-1]["exact"], 38)
        self.assertEqual(totals[-1]["calls"], 23)

    def test_reject_inconsistent_route(self):
        rows = list(simulated())
        fallback = next(r for r in rows if r["index"] == 38 and r["arm"] == "hybrid")
        with self.assertRaisesRegex(ValueError, "MISSING_REQUEST"):
            score([r for r in rows if r is not fallback], hybrid=True)
        fallback["attempts"] *= 2
        with self.assertRaisesRegex(ValueError, "INVALID_ATTEMPTS"):
            score(rows, hybrid=True)

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "settings.json").write_text(json.dumps(config()))
            (root / "predictions.jsonl").write_text("\n".join(map(json.dumps, simulated(exhaust=True))))
            export(root, hybrid=True)
            book = load_workbook(root / "comparison.xlsx", read_only=True)
            self.assertEqual(book["逐欄"].max_row, 121)
            self.assertEqual(book["合成比較"].max_column, 15)
            self.assertEqual(list(book["混合分流"].values)[9], (38, True, True, "alpha"))
            book.close()
