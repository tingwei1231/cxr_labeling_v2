import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from main import demo
from result_view import highlight
from storage import Store


class Results(unittest.TestCase):
    def test_offsets_and_untrusted_markup(self):
        body, invalid = highlight("甲乙丙\n<script>!", [
            dict(start=2, end=3), dict(start=0, end=3), dict(start=12, end=13),
            dict(start=-1, end=2), dict(start=0, end=99), None])
        self.assertEqual(invalid, 3)
        self.assertEqual(body, "<mark>甲乙丙</mark>\n&lt;script&gt;<mark>!</mark>")
        self.assertEqual(highlight("a&b", []), ("a&amp;b", 0))

    def test_details_and_paging(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            job = demo(root, count=26)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("結果與匯出").run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe[0].value), 25)
            self.assertFalse(app.get("html"))
            first = Store(root).query(job, limit=1)[0][0]
            app.selectbox[2].select_index(0).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(len(app.get("html")), 1)
            text = Store(root).report_text(job, first["report_id"])
            self.assertIn(highlight(text, first["evidence"])[0], app.get("html")[0].proto.body)
            self.assertIn("最終標籤　" + (first["label"] or "尚未判定"), [t.value for t in app.text])
            self.assertIn("模型候選　" + (first["candidate_label"] or "無紀錄"), [t.value for t in app.text])
            app.number_input[0].set_value(2).run()
            self.assertEqual(len(app.dataframe[0].value), 1)
            self.assertFalse(app.get("html"))
            app.text_input[0].set_value("missing").run()
            self.assertEqual(app.number_input[0].value, 1)
            self.assertTrue(app.info)
            self.assertFalse(app.exception)
