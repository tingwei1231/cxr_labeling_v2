from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_stress import checked_batch, infer, settings
from gb10_stress_report import evidence_log, export, score
from storage import hash_file


def simulated():
    for i, group, text, targets, gold in checked_batch():
        clauses = [c["text"] for c in heading_offsets(text)]
        fallback = i in (38, 70, 71)
        if fallback:
            yield dict(index=i, group=group, arm="hybrid", targets=targets, seconds=1,
                       attempts=[dict(error="TimeoutError")])
        for names in ([[t] for t in targets] if fallback else [targets]):
            raw = []
            for name in names:
                label, phrase = gold[name]
                number = clauses.index(phrase)+1 if phrase else None
                if i in (50, 71) and name == "alpha":
                    label = "POSITIVE"
                if i == 110 and name == "alpha":
                    number = 2
                raw.append(dict(finding_id=name, label=label, clause_id=number))
            reply = resolve(raw, text, names, heading_offsets)
            attempts = [dict(raw=raw, reply=reply)]
            if i == 70 and names == ["beta"]:
                attempts = [dict(error="TimeoutError")] * 2
            yield dict(index=i, group=group, arm="hybrid", targets=names, seconds=1, attempts=attempts)


class StressTest(unittest.TestCase):
    def test_batch(self):
        data = checked_batch()
        self.assertEqual(Counter(r[1] for r in data), dict.fromkeys(
            ["previous", "contrast", "history", "sections", "long"], 20))
        self.assertTrue(all(len(text) > 2000 for _, g, text, *_ in data if g == "long"))

    def test_routes_and_silent_errors(self):
        totals, errors, _, _ = score(reversed(list(simulated())))
        counts = totals["all"]
        self.assertEqual(counts["calls"], 107)
        self.assertEqual(counts["retries"], 1)
        self.assertEqual(counts["fallback"], 3)
        self.assertEqual(counts["recovered"], 1)
        self.assertEqual(counts["review"], 1)
        self.assertEqual(counts["full"], 96)
        self.assertEqual(counts["exact"], 196)
        self.assertEqual(counts["wrong_label"], 2)
        self.assertEqual(counts["wrong_span_only"], 1)
        self.assertEqual(counts["missing"], 1)
        self.assertEqual(errors["TimeoutError"], 5)
        self.assertEqual(totals["new"]["full"], 76)

    def test_bad_requests(self):
        rows = list(simulated())
        for bad in (rows[:-1], rows + rows[:1], [r for r in rows if r["targets"] != ["beta"]]):
            with self.assertRaises(ValueError):
                score(bad)
        rows[0]["attempts"][0]["reply"][0]["start"] = -1
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            score(rows)

    def test_http_error_stops(self):
        with patch("gb10_stress.predict", return_value=[dict(attempts=[dict(error="HTTPError")])]):
            with self.assertRaisesRegex(RuntimeError, "HTTPError"):
                infer(settings(), "No alpha.", ["alpha", "beta"])

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "settings.json").write_text(json.dumps(settings()))
            (root / "timing.json").write_text(json.dumps(dict(seconds=120)))
            (root / "predictions.jsonl").write_text("\n".join(map(json.dumps, simulated())))
            summary = export(root)
            self.assertEqual(summary["rpm"], 50)
            self.assertEqual(summary["history_evidence"], [])
            self.assertEqual(summary["wrong_label"], [50, 71])
            self.assertEqual(summary["wrong_span_only"], [110])
            self.assertEqual(summary["review"], [70])
            self.assertEqual(summary["confusion"]["NOT_MENTIONED"]["MISSING"], 1)
            for name, digest in summary["sha256"].items():
                self.assertEqual(hash_file(root / name), digest)
            book = load_workbook(root / "comparison.xlsx", read_only=True)
            self.assertEqual(book["逐欄"].max_row, 201)
            self.assertEqual(book["差異"].max_row, 5)
            book.close()

    def test_history_evidence_and_current_evidence(self):
        raw = [dict(finding_id="beta", label="POSITIVE", clause_id=1),
               dict(finding_id="alpha", label="NEGATIVE", clause_id=2)]
        row = dict(index=70, group="history", targets=["beta", "alpha"], attempts=[dict(raw=raw)])
        history, current = evidence_log([row])
        self.assertEqual(history[8:], ["history", "Prior beta and suspected alpha"])
        self.assertEqual(current[8:], ["findings", "No convincing evidence of alpha"])
