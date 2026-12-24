"""End-to-end synthetic acceptance through Streamlit, an independent worker and Excel."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from storage import Store

ROOT = Path(__file__).resolve().parents[1]


class OperatorJourney(unittest.TestCase):
    def test_from_upload_to_review_workbook(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, CLINICAL_WORK=directory):
            root = Path(directory)
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()

            def check():
                self.assertFalse(app.exception)
                self.assertFalse(app.error)

            def page(name):
                app.sidebar.radio[0].set_value(name).run()
                check()

            def click(name):
                next(b for b in app.button if b.label == name).click().run()
                check()

            page("規則管理")
            app.text_input[0].set_value("synthetic-test")
            click("發布合成規則")
            page("匯入與建任務")
            sample = (ROOT / "configs/synthetic-reports.csv").read_bytes()
            sample += b"0007,Findings: No interval change in alpha.\n"
            app.file_uploader[0].set_value(("reports.csv", sample, "text/csv"))
            click("匯入")
            self.assertIn("受理 7 筆", app.success[0].value)
            model = {"adapter": "fixed", "replies": {"Findings: No interval change in alpha.": [
                dict(finding_id="alpha", label="UNCERTAIN", start=10, end=37)]}}
            next(r for r in app.radio if r.label == "模式").set_value("full")
            app.file_uploader[1].set_value(("fixed.json", json.dumps(model).encode(), "application/json"))
            click("加入佇列")
            job = app.success[-1].value.split()[-1]
            store = Store(root)
            self.assertEqual(store.job(job)["status"], "PENDING")
            self.assertFalse(list((root / "uploads").iterdir()))
            worker = subprocess.Popen([sys.executable, "-B", str(ROOT / "main.py"),
                                       "--root", directory, "worker"], cwd=ROOT)
            try:
                deadline = time.monotonic() + 30
                while store.job(job)["status"] in ("PENDING", "RUNNING"):
                    self.assertIsNone(worker.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.1)
                self.assertEqual(store.job(job)["status"], "COMPLETED")
            finally:
                worker.terminate()
                worker.wait(timeout=10)
            page("任務總覽")
            self.assertIn("7 / 7", app.expander[0].label)
            original = list(store.results(job))
            self.assertEqual(len(original), 7)
            candidate, = [r for r in original if r["candidate_label"]]
            page("結果與匯出")
            self.assertEqual(len(app.dataframe[0].value), 7)
            click("建立匯出快照")
            self.assertEqual(len(list((root / "exports").glob("*.csv"))), 1)
            page("人工覆核")
            self.assertEqual([m.value for m in app.metric], ["3", "3", "1", "0"])
            app.selectbox[2].select("模型候選待確認").run()
            self.assertIn("<mark>", app.get("html")[0].proto.body)
            for idx, label in enumerate((None, "NEGATIVE"), 1):
                if label:
                    app.selectbox[-1].select(label)
                else:
                    app.selectbox[-1].select_index(0)
                app.text_input[-1].set_value(f"R{idx}")
                app.text_area[0].set_value(f"review {idx}")
                click("儲存覆核")
                self.assertTrue(app.success)
                if idx == 1:
                    self.assertFalse(app.get("html"))
                    next(r for r in app.radio if r.label == "覆核進度").set_value("已覆核").run()
                self.assertEqual(len(app.dataframe[-1].value), idx)
            page("結果與匯出")
            table = app.dataframe[0].value
            reviewed = table[table["報告 ID"] == candidate["report_id"][:12]].iloc[0]
            self.assertEqual((reviewed["原始標籤"], reviewed["模型候選"]), ("尚未判定", "UNCERTAIN"))
            self.assertIn("無紀錄", table["模型候選"].values)
            app.text_input[0].set_value("alpha").run()
            click("建立覆核 Excel 報表")
            ui = app.dataframe[-1].value.iloc[0]
            self.assertEqual((ui["完成率"], ui["修正率"]), ("33.33%", "100.00%"))
            path, = (root / "exports").glob("*-review-*.xlsx")
            book = load_workbook(path, read_only=True)
            try:
                sheets = {s.title: list(s.values)[1:] for s in book}
            finally:
                book.close()
            self.assertEqual(len(sheets), 8)
            self.assertEqual(dict(sheets["快照"])["job_id"], job)
            self.assertEqual(sheets["覆核統計"][0], ("alpha", 7, 3, 1, 2, 1/3, 1, 1, 1, 0))
            self.assertEqual(len(sheets["待覆核"]), 2)
            self.assertEqual([r[5] for r in sheets["覆核歷程"]], ["UNCERTAIN", "NEGATIVE"])
            self.assertEqual(sheets["差異"], [(candidate["report_id"], "alpha", "UNCERTAIN", "NEGATIVE", "修正", 2)])
            self.assertEqual(len(sheets["原始標註"]), 7)
            self.assertEqual(len(sheets["覆核後結果"]), 7)
            self.assertEqual(sum(r[3] for r in sheets["標籤分布"]), 7)
            self.assertEqual(original, list(store.results(job)))
