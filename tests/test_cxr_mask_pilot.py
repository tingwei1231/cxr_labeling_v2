import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cxr_mask_pilot import Case, cases, evaluate, masked, pilot


class MaskPilot(unittest.TestCase):
    def test_original_uniqueness_and_offsets(self):
        case = Case("mixed", "tuberculosis", "H/O pulmonary TB. No pulmonary TB.",
                    "No pulmonary TB", "absent")
        view = masked(case)
        self.assertEqual(len(view), len(case.text))
        for value, expected in [
            ("absent|pulmonary TB", "ambiguous_quote"),
            ("absent|H/O pulmonary TB", "inside_mask"),
            ("absent|No pulmonary", "partial_evidence"),
            ("present|No pulmonary TB", "cue_mismatch"),
            ("absent|No pulmonary TB.", "evidence_match"),
            ("", "missed"),
        ]:
            result = evaluate(case, view, {case.key: value})
            self.assertEqual(result["outcome"], expected)
        self.assertEqual(evaluate(case, view, {case.key: "absent|No pulmonary TB"})["span"],
                         [case.text.index("No"), len(case.text)-1])

    def test_unsafe_scope_stops(self):
        for text in ["H/O pulmonary TB Heart size cannot be evaluated",
                     "H/O pulmonary TB. H/O pulmonary TB.", "No active TB."]:
            with self.assertRaises(ValueError):
                masked(Case("unsafe", "tuberculosis", text))

    def test_paired_replay(self):
        fixtures = cases()
        responses = {}
        for case in fixtures:
            view = masked(case)
            self.assertEqual(len(view), len(case.text))
            value = (case.cue or "possible") + "|" + case.evidence if case.evidence else ""
            responses[case.text] = responses[view] = (case.key, value)
        seen = []

        def send(report, keys, feedback):
            key, value = responses[report]
            self.assertEqual(keys, [key])
            self.assertEqual(feedback, {key: "historical_quote"})
            seen.append(report)
            return {key: value}

        with TemporaryDirectory() as tmp, patch("builtins.print"):
            pilot(Path(tmp), send)
            raw = (Path(tmp) / "mask-pilot.json").read_text()
            result = json.loads(raw)
        self.assertCountEqual(seen, list(responses))
        for counts in result["counts"].values():
            self.assertEqual(counts, {"history_only_empty": 2, "evidence_match": 6})
        self.assertNotIn("cavitation", raw)
        self.assertTrue(all(r["decision_status"] == "NEEDS_REVIEW" for r in result["cases"]))
