import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from validation_freeze import freeze


class ReadinessUI(unittest.TestCase):
    def test_readiness_refresh_and_drift(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, CLINICAL_WORK=directory):
            root = Path(directory)
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("驗證準備度").run()
            self.assertFalse(app.exception)
            self.assertIn("11 項阻塞", app.warning[0].value)
            self.assertEqual([button.label for button in app.button], ["重新檢查"])
            self.assertEqual(set(app.dataframe[0].value["狀態"]), {"阻塞"})
            identity = freeze(root, dict(format="validation-freeze/1", kind="worker", adapter="local"))
            evidence = root / "validation-evidence.json"
            evidence.write_text(json.dumps(dict(format="formal-evidence/1", synthetic_only=False,
                                                freeze=identity)))
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertIn("10 項阻塞", app.warning[0].value)
            self.assertEqual(app.code[0].value, identity)
            self.assertEqual(app.code[1].value, identity)
            self.assertEqual(app.get("download_button")[0].label, "下載技術佐證 JSON")
            self.assertEqual(app.get("download_button")[1].label, "下載驗證前總檢查 Excel")
            (root / "validation-freezes" / (identity + ".json")).write_text("{}")
            app.button[0].click().run()
            self.assertFalse(app.code)
            self.assertIn("11 項阻塞", app.warning[0].value)
            evidence.write_text('{"synthetic_only":true,"status":"PASS"}')
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertIn("BLOCKED", app.warning[0].value)
            self.assertIn("非正式用途", app.warning[1].value)

    def test_compare_snapshot_without_authorizing(self):
        from main import demo
        from storage import Store
        from validation_freeze import worker_profile

        with TemporaryDirectory() as directory, patch.dict(os.environ, CLINICAL_WORK=directory):
            job = demo(directory)
            profile = worker_profile(Store(directory), job)
            good = freeze(directory, profile)
            old = freeze(directory, dict(profile, python="old"))
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                    default_timeout=15).run()
            app.sidebar.radio[0].set_value("驗證準備度").run()
            app.selectbox[1].set_value(good).run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)
            self.assertIn("BLOCKED", app.warning[0].value)
            app.selectbox[1].set_value(old).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.success)
            self.assertEqual(app.code[0].value, "python")
