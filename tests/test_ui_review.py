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
            self.assertTrue(all(b.disabled for b in app.button))
            self.assertIn("<mark>", app.get("html")[0].proto.body)
            self.assertFalse(app.warning)
            app.selectbox[1].select("未決").run()
            self.assertTrue(app.info)
            self.assertFalse(app.get("html"))
            app.selectbox[1].select("待審").run()
            app.text_input[0].set_value("missing").run()
            self.assertFalse(app.get("html"))
            self.assertFalse(app.exception)
