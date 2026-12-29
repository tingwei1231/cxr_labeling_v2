import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

from gb10_clause_id import resolve
from gb10_headers import heading_offsets
from gb10_schema import ARMS, CONDITIONAL_ARMS, cases, conditional_schema, response_schema, run
from jsonschema import Draft202012Validator
from gb10_schema_report import export, score
from openpyxl import load_workbook
from storage import hash_file


def perfect():
    for i, (group, text, targets, gold) in enumerate(cases()):
        clauses = [c["text"] for c in heading_offsets(text)]
        raw = [dict(finding_id=k, label=label, clause_id=clauses.index(phrase)+1 if phrase else None)
               for k, (label, phrase) in gold.items()]
        for arm in ARMS:
            reply = resolve(raw, text, targets, heading_offsets)
            yield dict(index=i, arm=arm, group=group, seconds=1, attempts=[dict(raw=raw, reply=reply)])


class SchemaTest(unittest.TestCase):
    def test_requested_ids_only(self):
        fmt = response_schema(["beta"])
        self.assertEqual(fmt["type"], "json_schema")
        array = fmt["json_schema"]["schema"]["properties"]["findings"]
        self.assertEqual(array["items"]["properties"]["finding_id"]["enum"], ["beta"])
        self.assertEqual((array["minItems"], array["maxItems"]), (1, 1))

    def test_duplicate_target_rejected(self):
        entry = dict(finding_id="alpha", label="POSITIVE", clause_id=1)
        with self.assertRaisesRegex(ValueError, "MODEL_TARGET_MISMATCH"):
            resolve([entry, entry], "Alpha.", ["alpha", "beta"], heading_offsets)

    def test_counts_and_retry(self):
        rows = list(perfect())
        bad = dict(raw=[dict(finding_id="absent", label="NEGATIVE", clause_id=1)],
                   error="MODEL_TARGET_MISMATCH")
        rows[0]["attempts"] = [bad, bad]
        rows[1]["attempts"].insert(0, bad)
        totals, pairs, details = score(rows)
        self.assertEqual(len(details), 108)
        self.assertEqual(pairs["single"]["gained"], [0])
        self.assertEqual(totals[-1]["exact"], 54)
        self.assertEqual(totals[-1]["full"], 42)
        self.assertEqual(totals[-1]["retries"], 1)
        self.assertEqual(totals[-2]["mismatch"], 2)

    def test_replay(self):
        rows = list(perfect())
        with self.assertRaisesRegex(ValueError, "MISSING_PAIR"):
            score(rows[:-1])
        with self.assertRaisesRegex(ValueError, "INVALID_PAIR"):
            score(rows + rows[:1])
        rows[0]["attempts"][0]["reply"][0]["start"] = -1
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            score(rows)

    def test_export(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "predictions.jsonl").write_text("\n".join(map(json.dumps, perfect())))
            (root / "settings.json").write_text("{}")
            export(root)
            summary = json.loads((root / "summary.json").read_text())
            for name, digest in summary["sha256"].items():
                self.assertEqual(hash_file(root / name), digest)
            book = load_workbook(root / "comparison.xlsx", read_only=True)
            self.assertEqual(book["逐欄"].max_row, 109)
            book.close()

    def test_conditional_evidence(self):
        fmt = conditional_schema(["alpha"], "Alpha seen. Other finding.")
        schema = fmt["json_schema"]["schema"]
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        for label in ("POSITIVE", "NEGATIVE", "UNCERTAIN", "NOT_MENTIONED"):
            for number in (None, 0, 1, 2, 3, True, "1"):
                valid = number is None if label == "NOT_MENTIONED" else type(number) is int and number in (1, 2)
                item = dict(finding_id="alpha", label=label, clause_id=number)
                self.assertEqual(validator.is_valid(dict(findings=[item])), valid, item)

    def test_conditional_pair_direction(self):
        rows = list(perfect())
        for row in rows:
            row["arm"] = CONDITIONAL_ARMS[ARMS.index(row["arm"])]
        bad = [dict(item) for item in rows[76]["attempts"][0]["raw"]]
        next(item for item in bad if item["label"] == "NOT_MENTIONED")["clause_id"] = 1
        rows[76]["attempts"] = [dict(raw=bad, error="UNEXPECTED_EVIDENCE")] * 2
        totals, pairs, _ = score(rows, CONDITIONAL_ARMS)
        self.assertEqual(pairs["multi"], dict(gained=[38], lost=[]))
        self.assertEqual(totals[-1]["full"], 42)
        self.assertEqual(totals[-2]["exact"], 52)

    def test_conditional_run_and_export(self):
        from gb10_schema import MODEL
        expected = list(perfect())
        with TemporaryDirectory() as directory, patch("gb10_schema.mkdtemp", return_value=directory), \
                patch("gb10_schema.fetch", return_value=json.dumps({"data": [{"id": MODEL}]})), \
                patch("gb10_schema.by_id", side_effect=[dict(attempts=r["attempts"], seconds=1)
                                                        for r in expected]) as send, redirect_stdout(StringIO()):
            run(True)
            root = Path(directory)
            settings = json.loads((root / "settings.json").read_text())
            for j, call in enumerate(send.call_args_list):
                i = j // 2
                key = "conditional" if (i + j) % 2 else "schemas"
                self.assertEqual(call.kwargs["response_format"], settings[key][i])
            totals, pairs = export(root)
            self.assertEqual(totals[-1]["full"], 42)
            self.assertEqual(pairs["all"], dict(gained=[], lost=[]))
            settings["conditional"].pop()
            (root / "settings.json").write_text(json.dumps(settings))
            with self.assertRaisesRegex(ValueError, "SCHEMA_MISMATCH"):
                export(root)
