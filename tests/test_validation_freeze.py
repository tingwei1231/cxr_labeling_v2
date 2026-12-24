import json
from contextlib import closing
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from main import demo
from storage import Store
from validation_freeze import freeze, verify, worker_profile


class ValidationFreeze(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.job = demo(temp.name)

    def test_freeze_and_tamper(self):
        root = self.store.root
        profile = worker_profile(self.store, self.job)
        identity = freeze(root, profile)
        self.assertEqual(identity, freeze(root, profile))
        verify(root, identity, worker_profile(self.store, self.job))
        with self.assertRaisesRegex(ValueError, "chunk_size"):
            verify(root, identity, dict(profile, chunk_size=2))
        path = root / "validation-freezes" / (identity + ".json")
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "CONTENT_MISMATCH"):
            freeze(root, profile)
        self.assertEqual(path.read_text(), "{}")

    def test_drift_and_redaction(self):
        profile = worker_profile(self.store, self.job)
        identity = freeze(self.store.root, profile)
        with patch("inference.PROMPT", "changed"), self.assertRaisesRegex(ValueError, "PROMPT"):
            worker_profile(self.store, self.job)
        manifest = json.loads(self.store.job(self.job)["manifest"])
        manifest["model"]["replies"] = {"secret-report": []}
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE jobs SET manifest=?", (json.dumps(manifest),))
        current = worker_profile(self.store, self.job)
        self.assertNotIn("secret-report", json.dumps(current))
        with self.assertRaisesRegex(ValueError, "model_sha256"):
            verify(self.store.root, identity, current)
        with closing(self.store.connect()) as db, db:
            db.execute("DELETE FROM rule_index")
        with self.assertRaisesRegex(ValueError, "RULE_INDEX_MISMATCH"):
            worker_profile(self.store, self.job)

    def test_preflight_stops_before_run(self):
        import main
        from io import StringIO
        with patch("sys.argv", ["main.py", "--root", str(self.store.root), "freeze-job", self.job]), \
                patch("sys.stdout", new_callable=StringIO) as stream:
            main.main()
            identity = json.loads(stream.getvalue())["freeze_id"]
        args = ["main.py", "--root", str(self.store.root), "run", self.job, "--freeze-id", identity]
        with patch("sys.argv", args), patch("main.run") as execute:
            with patch("inference.PROMPT", "changed"), self.assertRaisesRegex(ValueError, "PROMPT"):
                main.main()
            execute.assert_not_called()
            with patch("sys.stdout", new_callable=StringIO):
                main.main()
            execute.assert_called_once()
