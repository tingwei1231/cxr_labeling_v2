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
