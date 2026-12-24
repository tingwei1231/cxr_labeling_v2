import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cxr_concurrency as benchmark


class Integrated(unittest.TestCase):
    def test_mask_normalization_and_conflict(self):
        text = "H/O pulmonary TB. No active pulmonary TB."
        calls = []

        def send(report, keys, **kwargs):
            calls.append((report, keys))
            result = dict.fromkeys(keys, "")
            if len(calls) == 1:
                result["tuberculosis"] = "absent|H/O pulmonary TB"
            elif len(calls) == 3:
                result["tuberculosis"] = "present|. No active pulmonary TB."
            return result

        audit, events = {}, []
        _, rows, stats, _ = benchmark.process((2, text), send, events, audit=audit)
        self.assertEqual(calls[-1], (" " * 16 + text[16:], ["tuberculosis"]))
        self.assertEqual(rows["tuberculosis"], ["POSITIVE", [18, 41], "NEEDS_REVIEW", "MODEL_CUE_CONFLICT"])
        self.assertEqual(audit["tuberculosis"]["normalization"]["original_span"], [16, 41])
        self.assertEqual((stats["requests"], stats["retries"], stats["exhausted"]), (3, 2, 0))
        self.assertNotIn("pulmonary TB", json.dumps(audit))

    def test_no_mask_for_ambiguous_history(self):
        text = "H/O pulmonary TB. H/O pulmonary TB, completed treatment."
        def send(report, keys, **kwargs):
            result = dict.fromkeys(keys, "")
            result["tuberculosis"] = "absent|H/O pulmonary TB."
            return result
        audit = {}
        _, rows, stats, _ = benchmark.process((2, text), send, audit=audit)
        self.assertEqual(audit["tuberculosis"]["mask"], "no_unique_mask")
        self.assertEqual(stats["requests"], 2)
        self.assertEqual(rows["tuberculosis"][3], "MODEL_RETRY_EXHAUSTED")

    def test_masked_failure_preserves_review(self):
        text = "H/O pulmonary TB. No active pulmonary TB."
        for outcome, value in [("empty", ""), ("inside_mask", "absent|H/O pulmonary TB"),
                               ("OSError", None)]:
            with self.subTest(outcome=outcome):
                def send(report, keys, **kwargs):
                    result = dict.fromkeys(keys, "")
                    if report == text:
                        result["tuberculosis"] = "absent|H/O pulmonary TB"
                    elif value is None:
                        raise OSError()
                    else:
                        result["tuberculosis"] = value
                    return result
                audit, events = {}, []
                _, rows, stats, _ = benchmark.process((2, text), send, events, audit=audit)
                self.assertEqual(audit["tuberculosis"]["mask"], outcome)
                self.assertEqual(events[-1]["attempt"], 3)
                self.assertEqual(stats["exhausted"], 1)
                self.assertEqual(rows["tuberculosis"], [None, None, "NEEDS_REVIEW", "MODEL_RETRY_EXHAUSTED"])

    def test_paired_full_pipeline(self):
        # Use all synthetic rows without requiring a local v5 benchmark export.
        data = benchmark.reports()
        def send(report, keys, **kwargs):
            reply = dict.fromkeys(keys, "")
            if report == data[292]:
                reply["tuberculosis"] = ("bad|tb" if not kwargs else
                                         "absent|h/o pulmonary tb, completed treatment")
            elif report == data[292][:18] + " " * 37 + data[292][55:]:
                reply["tuberculosis"] = "present|" + data[292][110:164]
            return reply

        with TemporaryDirectory() as tmp, patch.object(benchmark, "local", send), \
                patch.object(benchmark, "monitor", lambda stop, path: path.write_text("{}")), patch("builtins.print"):
            root = Path(tmp)
            benchmark.save(root / "excel_rows.json", list(range(2, 514)))
            benchmark.save(root / "v5.json", {})
            benchmark.retry_ab(root, integrated=True)
            summary = json.loads((root / "retry-summary.json").read_text())
            review = json.loads((root / "retry-review.json").read_text())
            h = summary["integrated"]
            self.assertEqual(h["reports"], 512)
            self.assertEqual(summary["history"]["stats"]["exhausted"], 1)
            self.assertEqual(h["stats"]["exhausted"], 0)
            self.assertEqual(h["history_metrics"]["third_quoted"], 1)
            self.assertEqual(h["history_metrics"]["third_requests"], 1)
            self.assertEqual(h["integration"]["mask"], {"quoted": 1})
            self.assertEqual(summary["changes"], 1)
            self.assertTrue(any(r["excel_row"] == 294 and r["integrated"]["span"] == [110, 164]
                                for r in review))
