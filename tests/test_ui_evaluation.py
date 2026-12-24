import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from evaluation import evaluate_snapshot
from main import demo
from storage import Store


class EvaluationUI(unittest.TestCase):
    def test_snapshot_and_upload(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            job = demo(root, count=8)
            store = Store(root)
            results = list(store.results(job))
            gold = Path(root) / "answers.csv"
            gold.write_text("report_id,finding_id,label\n" + "".join(
                f"{row['report_id']},alpha,{row['label'] or 'NEGATIVE'}\n" for row in results))
            report = evaluate_snapshot(store, job, gold)
            self.assertEqual(report["snapshot"]["source"], "FINAL")
            self.assertEqual(report["overall"]["inference_failed"], 2)
            self.assertEqual(report["overall"]["needs_review"], 1)
            self.assertNotIn(results[0]["report_id"], json.dumps(report))
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("評估").run()
            app.file_uploader[0].set_value(("gold.csv", gold.read_bytes(), "text/csv")).run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.metric[0].value, "62.50%")
            self.assertEqual(app.metric[3].value, "62.50%")
            self.assertEqual(app.dataframe[1].value.iloc[0]["重試耗盡"], 2)
            self.assertEqual(len(app.get("download_button")), 1)
            self.assertFalse(list((Path(root) / "uploads").iterdir()))

    def test_unmatched_upload(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            job = demo(root)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("評估").run()
            content = b"report_id,finding_id,label\nunknown,alpha,POSITIVE\n"
            app.file_uploader[0].set_value(("gold.csv", content, "text/csv")).run()
            app.button[0].click().run()
            self.assertIn("未配對", app.error[0].value)
            self.assertFalse(app.metric)
            self.assertFalse(app.exception)
            path = Path(root) / "gold.csv"
            path.write_bytes(content)
            result = evaluate_snapshot(Store(root), job, path)
            self.assertEqual((result["matched_rows"], result["extra_rows"], result["missing_rows"]), (0, 6, 1))
