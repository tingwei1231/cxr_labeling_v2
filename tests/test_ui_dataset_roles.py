import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from main import demo

ROOT = Path(__file__).resolve().parents[1]


class DatasetRoleUI(unittest.TestCase):
    def test_holdout_hidden_in_mixed_workspace(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, CLINICAL_WORK=directory):
            demo(directory)
            source = Path(directory) / "reserved.csv"
            source.write_text("source_key,report\n1,Synthetic reserved report.\n")
            output = subprocess.check_output([sys.executable, "-B", str(ROOT / "main.py"),
                "--root", directory, "import", str(source), "--role", "holdout"], text=True)
            data = json.loads(output)
            self.assertEqual(data["role"], "holdout")
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
            for name in ("匯入與建任務", "規則探勘"):
                app.sidebar.radio[0].set_value(name).run()
                self.assertFalse(app.exception)
                self.assertFalse(app.error)
                options = next(s.options for s in app.selectbox if s.label == "資料集")
                self.assertEqual(len(options), 1)
                self.assertNotIn(data["dataset_id"], options)
