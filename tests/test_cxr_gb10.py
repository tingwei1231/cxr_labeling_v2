import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cxr_gb10 import resources, run


class GB10(unittest.TestCase):
    def test_metrics(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "metrics"
            path.write_text("\n".join(json.dumps({"MemAvailable": 1024*i, "pswpout": i,
                "vllm:num_requests_running": i}) for i in (1, 2)))
            self.assertEqual(resources(path)["min_available_mib"], 1)
            self.assertEqual(resources(path)["swap_out_pages"], 1)
            path.write_text("{}")
            with self.assertRaises(ValueError):
                resources(path)
            with self.assertRaises(ValueError):
                run(Path(d), 128)

    def test_timeout_retry_and_exhaustion(self):
        from collections import Counter
        from cxr_benchmark import TERMS, candidates
        for recover in (True, False):
            rows = {k: dict(decision_status="UNRESOLVED") for k in TERMS}
            stats = Counter()

            def send(text, keys):
                if stats["requests"] == 1 or not recover:
                    raise TimeoutError()
                return dict.fromkeys(keys, "")

            candidates("synthetic", rows, stats, send)
            self.assertEqual(stats["requests"], 2)
            self.assertEqual(stats["retries"], 1)
            self.assertEqual(stats["exhausted"], 0 if recover else len(rows))

    def test_resume_only_verified_levels(self):
        from unittest.mock import patch
        from cxr_gb10 import remaining, save

        def prepare(root):
            save(root / "v5.json", {"2": {"finding": []}})
            save(root / "excel_rows.json", [2])

        with TemporaryDirectory() as d, patch("cxr_gb10.prepare_full", prepare):
            root = Path(d)
            prepare(root)
            folder = root / "16"
            folder.mkdir()
            summary = dict(level=16, simulated=False, clients=64, reports=512,
                           request_error_rate=0, run=1)
            save(folder / "summary.json", [summary])
            save(folder / "1.json", {"2": {"finding": []}})
            save(folder / "1-diff.json", [])
            path = folder / "1-metrics.jsonl"
            path.write_text(json.dumps({"MemAvailable": 1024, "pswpout": 1,
                                        "vllm:num_requests_running": 1}))
            save(folder / "resources.json", resources(path))
            (root / "attempt-32-interrupted").mkdir()
            self.assertEqual(remaining(root), [32, 64])
            save(folder / "summary.json", [dict(summary, simulated=True)])
            with self.assertRaises(ValueError):
                remaining(root)
