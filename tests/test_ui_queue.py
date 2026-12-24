"""Exercise operator controls and FINAL statistics without a live model."""
import os
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run, summary
from storage import Store


class Queue(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, CLINICAL_WORK=folder.name)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(folder.name)
        source = Path(folder.name) / "input.csv"
        source.write_text("key,text\n1,Findings: No interval change in alpha.\n2,Findings: No alpha.\n")
        self.dataset = self.store.import_data(source, "key", "text")["dataset_id"]
        with closing(self.store.connect()) as db:
            self.package = publish(db, synthetic_package(), "test")
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                     default_timeout=15)

    def check_metrics(self, resolved, review, unresolved):
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.error)
        self.assertEqual({m.label: m.value for m in self.app.metric},
                         {"已判定欄位": str(resolved), "待審欄位": str(review), "未決欄位": str(unresolved)})

    def test_queue_controls_and_rule_only(self):
        job = create_job(self.store, self.dataset, self.package, "rule-only")
        self.check_metrics(0, 0, 0)
        self.assertIn("僅規則", self.app.expander[0].label)
        for label, state in [("暫停", "PAUSED"), ("續跑", "PENDING")]:
            next(b for b in self.app.button if b.label == label).click().run()
            self.assertEqual(self.store.job(job)["status"], state)
        run(self.store, job)
        self.check_metrics(1, 0, 1)
        self.assertFalse(self.app.warning)

    def test_failed_attempts_and_exhausted_fields(self):
        job = create_job(self.store, self.dataset, self.package, "full", {"adapter": "fixed"}, chunk_size=1)
        with patch("pipeline.request", side_effect=TimeoutError):
            run(self.store, job, max_units=1)
        self.check_metrics(0, 1, 0)
        self.assertIn("重試耗盡 1 欄", self.app.expander[0].label)
        self.assertTrue(any("近 60 秒提交 1 份" in c.value for c in self.app.caption))
        self.assertTrue(any("失敗嘗試 2 次" in c.value for c in self.app.caption))
        self.assertEqual(len(self.app.warning), 1)
        run(self.store, job)
        self.check_metrics(1, 1, 0)
        self.assertEqual(summary(self.store, job)["counts"]["reports"], 2)
        self.assertFalse(any("預估剩餘" in c.value for c in self.app.caption))
