import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cxr_repeat64 import analyze, read, run, save, validate


class Repeat64(unittest.TestCase):
    def test_label_and_span_differences(self):
        outputs = {n: {"2": {"a": ["POSITIVE", [n, n+1], "", ""]},
                       "3": {"a": [None if n < 3 else "NEGATIVE", None, "",
                                    "MODEL_RETRY_EXHAUSTED" if n < 3 else ""]}}
                   for n in (1, 2, 3)}
        result = analyze(outputs)
        self.assertEqual(result["pairs"]["1-2"]["fields"], 1)
        self.assertEqual(result["pairs"]["1-2"]["label_fields"], 0)
        self.assertEqual(result["identical_label_reports"], 1)
        self.assertEqual(result["recurring_exhaustion"], [["3", "a", [1, 2]]])

    def test_resume_and_reject_simulated(self):
        def fake_group(base, level, **kwargs):
            folder = base / str(level)
            folder.mkdir()
            save(folder / "summary.json", [dict(simulated=False, level=64, clients=64,
                 request_error_rate=0, run=1, reports=512, reports_per_min=320, p95_s=15, stats={})])
            save(folder / "1.json", read(base / "v5.json"))
            save(folder / "1-diff.json", [])
            (folder / "1-metrics.jsonl").write_text(
                '{"MemAvailable":1024,"pswpout":0,"vllm:num_requests_running":64}')
        with TemporaryDirectory() as d, patch("cxr_repeat64.remaining", return_value=[]), \
                patch("cxr_repeat64.group", side_effect=fake_group) as group, redirect_stdout(StringIO()):
            from cxr_gb10 import resources
            root = Path(d)
            save(root / "v5.json", {str(i): {"a": [None]*4} for i in range(2, 514)})
            save(root / "excel_rows.json", list(range(2, 514)))
            fake_group(root, 64)
            save(root / "64/resources.json", resources(root / "64/1-metrics.jsonl"))
            with patch("cxr_repeat64.group", side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    run(root)
            run(root)
            self.assertEqual(group.call_count, 2)
            (root / "64-repeat-3").rename(root / "archived")
            run(root)
            run(root)
            self.assertEqual(group.call_count, 3)
            self.assertEqual(read(root / "64-stability.json")["identical_label_reports"], 512)
            save(root / "64-repeat-2/summary.json", [{"simulated": True}])
            with self.assertRaises(ValueError):
                validate(root, root / "64-repeat-2")
