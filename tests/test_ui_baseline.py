"""Offline Streamlit smoke checks against a disposable synthetic workspace."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from main import demo
from pipeline import summary
from storage import Store


class OperatorBaseline(unittest.TestCase):
    def test_synthetic_workspace(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            self.assertFalse(app.exception)
            self.assertTrue(app.info)
            job = demo(root)
            stats = summary(Store(root), job)
            self.assertEqual(stats["counts"]["reports"], 6)
            self.assertEqual(stats["status"], "COMPLETED")
            for page in ("任務總覽", "匯入與建任務", "規則管理", "規則探勘", "評估", "模型", "結果與匯出"):
                with self.subTest(page=page):
                    app.sidebar.radio[0].set_value(page).run()
                    self.assertFalse(app.exception)
                    self.assertFalse(app.error)
            self.assertEqual(app.selectbox[0].value, job)
            self.assertEqual(len(app.dataframe[0].value), 6)
            next(b for b in app.button if b.label == "建立匯出快照").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(list((Path(root) / "exports").glob("*.csv"))), 1)
