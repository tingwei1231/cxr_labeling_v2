import json
from pathlib import Path
from unittest.mock import patch

import validation_rehearsal as flow
from tempfile import TemporaryDirectory
import unittest

from storage import hash_file
from validation_rehearsal import rehearse


class Rehearsal(unittest.TestCase):
    def test_end_to_end(self):
        with TemporaryDirectory() as parent:
            root = rehearse(parent)
            status = json.loads((root / "rehearsal.json").read_text())
            self.assertEqual(status["status"], "PASS")
            self.assertEqual(status["holdout_access"], "rejected")
            self.assertEqual(status["audit"]["status"], "NO_DUPLICATES")
            self.assertEqual(status["worker"]["reason:MODEL_EVIDENCE_SUPPORTED"], 64)
            self.assertEqual(status["worker"]["reason:MODEL_RETRY_EXHAUSTED"], 64)
            self.assertEqual(status["exact"], 192)
            self.assertEqual(status["categories"], dict(MATCH=704, FP=64, FN=64, OTHER=64,
                             INFERENCE_FAILED=64, NEEDS_REVIEW=64, MISSING=0, UNRESOLVED=0))
            metrics = json.loads((root / "evaluation.json").read_text())
            self.assertEqual(metrics["overall"]["accuracy"], 704/1024)
            self.assertEqual(metrics["exact_match"], 192/512)
            for name, checksum in status["sha256"].items():
                self.assertEqual(hash_file(root / name), checksum)

    def test_cross_role_copy_stops_before_job(self):
        rows = [("changed-key", "  FINDINGS:  Synthetic isolation check. ")]
        with TemporaryDirectory() as parent, patch.object(flow, "inputs", return_value=rows), \
                patch.object(flow, "run") as run:
            with self.assertRaisesRegex(ValueError, "CROSS_ROLE_REPORT_OVERLAP"):
                rehearse(parent)
            run.assert_not_called()
            self.assertFalse(list(Path(parent).rglob("rehearsal.json")))

    def test_config_change_stops_before_scoring_batch(self):
        def change(store, job):
            profile = original(store, job)
            if worker.call_count:
                profile["chunk_size"] += 1
            return profile
        original = flow.worker_profile
        with TemporaryDirectory() as parent, patch.object(flow, "worker_profile", side_effect=change), \
                patch.object(flow, "run", wraps=flow.run) as worker:
            with self.assertRaisesRegex(ValueError, "FREEZE_MISMATCH: chunk_size"):
                rehearse(parent)
            self.assertEqual(worker.call_count, 1)
            self.assertFalse(list(Path(parent).rglob("synthetic-gold.csv")))
            self.assertFalse(list(Path(parent).rglob("rehearsal.json")))

    def test_missing_retries_cannot_pass(self):
        from inference import request

        def inject(model, text, targets, context):
            return request(model, text, targets, context) or [
                dict(finding_id="alpha", label="NOT_MENTIONED")]

        with TemporaryDirectory() as parent, patch("pipeline.request", side_effect=inject):
            with self.assertRaisesRegex(ValueError, "MODEL_PATH_MISMATCH"):
                rehearse(parent)
            self.assertFalse(list(Path(parent).rglob("rehearsal.json")))

    def test_wrong_export_is_detected_after_reopening(self):
        from openpyxl import load_workbook
        export = flow.export_differences

        def damage(store, snapshot, report, gold, finding, path):
            export(store, snapshot, report, gold, finding, path)
            book = load_workbook(path)
            book["FP 誤判"]["A2"] = "changed"
            book.save(path)
            book.close()

        with TemporaryDirectory() as parent, patch.object(flow, "export_differences", side_effect=damage):
            with self.assertRaisesRegex(ValueError, "EXCEL_EXCEPTION_MISMATCH"):
                rehearse(parent)
            self.assertFalse(list(Path(parent).rglob("rehearsal.json")))

    def test_gate_rejects_before_target_and_gold(self):
        cases = [
            ("missing", patch.object(flow, "mock_approval", return_value=None),
             "SYNTHETIC_APPROVAL_REQUIRED"),
            ("stale", patch.object(flow, "mock_approval", return_value={
                "decision": "approved-synthetic", "scope": "0" * 64}),
             "SYNTHETIC_APPROVAL_REQUIRED"),
        ]
        for reason, value in [("PATIENT_OVERLAP", ("patient-dev", 1)),
                              ("TIME_OVERLAP", ("patient-0", 0)),
                              ("SPLIT_METADATA", ("", 1)),
                              ("SPLIT_KEYS", None)]:
            split = flow.synthetic_split()
            if value is None:
                del split["0"]
            else:
                split["0"] = value
            cases.append((reason, patch.object(flow, "synthetic_split", return_value=split), reason))
        for name, change, reason in cases:
            with self.subTest(name=name), TemporaryDirectory() as parent, change, \
                    patch.object(flow, "run", wraps=flow.run) as worker:
                with self.assertRaisesRegex(ValueError, reason):
                    rehearse(parent)
                self.assertEqual(worker.call_count, 1)  # Only the development template.
                for filename in ("synthetic-gold.csv", "evaluation.json", "rehearsal.json"):
                    self.assertFalse(list(Path(parent).rglob(filename)))
