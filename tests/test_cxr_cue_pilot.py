import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cxr_cue_pilot import cue_check, expanded_cases, masked, pilot


class CuePilot(unittest.TestCase):
    def test_clause_and_target_scope(self):
        for text, quote, cue, expected in [
            ("No pneumonia.", "pneumonia", "present", "cue_conflict"),
            ("No evidence of pneumonia.", "pneumonia.", "absent", "consistent"),
            ("Pneumonia cannot be excluded.", "Pneumonia", "possible", "consistent"),
            ("Pneumonia is not excluded.", "Pneumonia", "absent", "cue_conflict"),
            ("No effusion. Pneumonia is present.", "Pneumonia", "present", "consistent"),
            ("No effusion, possible pneumonia.", "pneumonia", "present", "unclassified"),
            ("No change in pneumonia.", "pneumonia", "absent", "unclassified"),
            ("No pneumonia.", "No", "present", "unclassified"),
        ]:
            with self.subTest(text=text):
                start = text.index(quote)
                self.assertEqual(cue_check("pneumonia", text, [start, start + len(quote)], cue), expected)

    def test_paired_single_request_no_relabel(self):
        fixtures = expanded_cases()
        by_view = {masked(case): case for case in fixtures}
        calls = []

        def send(view, keys, feedback):
            calls.append(view)
            case = by_view[view]
            cue = "present" if case.name in ("pn-negative", "tb-negative") else case.cue or "present"
            return {case.key: cue + "|" + case.evidence if case.evidence else ""}

        with TemporaryDirectory() as tmp, patch("builtins.print"):
            pilot(Path(tmp), send)
            result = json.loads((Path(tmp) / "cue-pilot.json").read_text())
        self.assertEqual(len(calls), 14)
        self.assertCountEqual(calls, list(by_view))
        self.assertEqual(result["summary"]["metrics"], {"flagged_mismatch": 2})
        self.assertEqual(result["summary"]["checks"],
                         dict(consistent=9, no_candidate=2, cue_conflict=2, unclassified=1))
        for row in result["cases"]:
            self.assertEqual(row["decision_status"], "NEEDS_REVIEW")
            if row["check"] == "cue_conflict":
                self.assertEqual(row["masked"]["cue"], "present")

    def test_tb_rejection_diagnostics_never_become_candidates(self):
        from cxr_cue_pilot import compare_case, evaluate
        for case in expanded_cases():
            if case.name not in ("tb-present", "tb-exclude"):
                continue
            view = masked(case)
            for report, start, end, expected, overlap in [
                (view, 0, 16, "inside_mask", 16),
                (view, 4, len(view), "crosses_mask", 12),
                (case.text, 16, len(view), "history_before_boundary", 0),
                (case.text, 0, 16, "history_in_quote", 0),
                (case.text, 4, 16, "history_in_prefix", 0),
            ]:
                with self.subTest(case=case.name, start=start, reason=expected):
                    reply = {case.key: case.cue + "|" + case.text[start:end]}
                    result = evaluate(case, report, reply)
                    self.assertEqual(result["outcome"], expected)
                    info = result["diagnostic"]
                    self.assertEqual(info["quote_span"], [start, end])
                    self.assertEqual(info["mask_span"], [0, 16] if report == view else None)
                    self.assertEqual(info["overlap_chars"], overlap)
                    self.assertEqual(info["visible"], overlap == 0)
                    self.assertNotIn("span", result)
                    self.assertNotIn(case.text[start:end], json.dumps(result))
                    self.assertEqual(compare_case(case, result)["check"], "no_candidate")

    def test_tb_mask_boundary_rechecks_span_and_cue(self):
        from cxr_cue_pilot import compare_case, evaluate
        for case in expanded_cases():
            if case.name not in ("tb-present", "tb-exclude"):
                continue
            for cue in ("present", "possible", "absent"):
                with self.subTest(case=case.name, cue=cue):
                    reply = {case.key: cue + "|" + case.text[16:]}
                    result = evaluate(case, masked(case), reply)
                    self.assertEqual(result["normalization"], dict(
                        original_span=[16, len(case.text)], normalized_span=[18, len(case.text)],
                        mask_span=[0, 16]))
                    self.assertEqual(result["span"], [18, len(case.text)])
                    self.assertEqual(result["cue"], cue)
                    self.assertEqual(result["outcome"], "evidence_match" if cue == case.cue else "cue_mismatch")
                    self.assertEqual(compare_case(case, result)["check"],
                                     "consistent" if cue == case.cue else "cue_conflict")

    def test_boundary_rejects_ambiguous_and_unsafe_quotes(self):
        from cxr_mask_pilot import Case, evaluate
        for suffix, quote, outcome in [
            (" No TB. Also No TB.", ". No TB.", "ambiguous_quote"),
            (" History of pneumonia.", ". History of pneumonia.", "history_in_quote"),
            (" No TB.", ". ", "history_before_boundary"),
            ("5 cm opacity.", ".5 cm opacity.", "history_before_boundary"),
            (" No TB.", ". no TB.", "quote_not_found"),
        ]:
            with self.subTest(quote=quote):
                case = Case("guard", "tuberculosis", "H/O pulmonary TB." + suffix)
                result = evaluate(case, masked(case), {case.key: "absent|" + quote})
                self.assertEqual(result["outcome"], outcome)
                self.assertNotIn("span", result)
