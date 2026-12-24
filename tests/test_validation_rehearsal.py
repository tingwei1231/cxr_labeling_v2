import json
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
