import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from main import demo
from storage import Store


class ReviewReportUI(unittest.TestCase):
    def test_review_statistics_and_workbook(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, CLINICAL_WORK=root):
            job = demo(root)
            store = Store(root)
            row = store.review_item(job)["row"]
            store.save_review(job, row["report_id"], "alpha", expected_version=0, reviewer="test",
                              rationale="test", action="manual", label="POSITIVE")
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("結果與匯出").run()

            def button(label):
                return next(b for b in app.button if b.label == label)

            self.assertTrue(button("建立覆核 Excel 報表").disabled)
            button("計算覆核統計").click().run()
            self.assertEqual(app.dataframe[-1].value.iloc[0]["完成率"], "100.00%")
            app.text_input[0].set_value("alpha").run()
            button("建立覆核 Excel 報表").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)
            path, = (Path(root) / "exports").glob("*-review-*.xlsx")
            book = load_workbook(path)
            self.assertEqual(book["覆核歷程"].max_row, 2)
            self.assertEqual(book["待覆核"].max_row, 1)
            book.close()
