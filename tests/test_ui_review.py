import os
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from main import demo


class ReviewUI(unittest.TestCase):
    def test_navigation_filters_and_empty_state(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            with patch("pipeline.request", side_effect=TimeoutError):
                demo(root, count=8)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("人工覆核").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertTrue(app.warning)
            self.assertEqual(len(app.get("html")), 1)
            self.assertTrue(app.button[0].disabled)
            first = app.get("html")[0].proto.body
            app.button[1].click().run()
            self.assertNotEqual(first, app.get("html")[0].proto.body)
            app.button[0].click().run()
            self.assertEqual(first, app.get("html")[0].proto.body)
            app.button[1].click().run()
            app.selectbox[2].select("規則衝突").run()
            self.assertEqual([m.value for m in app.metric], ["1", "1", "0", "0"])
            self.assertTrue(all(b.disabled for b in app.button[:2]))
            self.assertIn("<mark>", app.get("html")[0].proto.body)
            self.assertFalse(app.warning)
            app.selectbox[1].select("未決").run()
            self.assertTrue(app.info)
            self.assertFalse(app.get("html"))
            app.selectbox[1].select("待審").run()
            app.text_input[0].set_value("missing").run()
            self.assertFalse(app.get("html"))
            self.assertFalse(app.exception)

    def test_save_and_revision(self):
        from storage import Store
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            job = demo(root)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("人工覆核").run()
            app.button[-1].click().run()
            self.assertTrue(app.error)
            self.assertEqual(Store(root).review_item(job)["fields"], 1)
            for version, label in enumerate(["NEGATIVE", "UNCERTAIN"], 1):
                app.selectbox[-1].select(label)
                app.text_input[-1].set_value("R1")
                app.text_area[0].set_value("checked")
                app.button[-1].click().run()
                self.assertFalse(app.exception)
                self.assertTrue(app.success)
                self.assertEqual(Store(root).review_item(job)["fields"], 0)
                if version == 1:
                    self.assertFalse(app.get("html"))
                    next(r for r in app.radio if r.label == "覆核進度").set_value("已覆核").run()
                self.assertEqual(len(app.dataframe[-1].value), version)
                self.assertEqual(app.dataframe[-1].value.iloc[0]["覆核標籤"], label)

    def test_accept_candidate(self):
        from storage import Store
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            with patch("pipeline.request", return_value=[dict(finding_id="alpha", label="NOT_MENTIONED")]):
                job = demo(root, count=8)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("人工覆核").run()
            app.selectbox[2].select("模型候選待確認").run()
            row = Store(root).review_item(job, reason="MODEL_SEMANTIC_REVIEW")["row"]
            app.selectbox[-1].select_index(0)
            app.text_input[-1].set_value("R2")
            app.text_area[0].set_value("confirmed")
            app.button[-1].click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)
            event, = Store(root).review_history(job, row["report_id"], "alpha")
            self.assertEqual((event["action"], event["label"]), ("accept", "NOT_MENTIONED"))
