from contextlib import closing
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from main import demo
from storage import Store
from validation_drift import compare
from validation_freeze import freeze, worker_profile


class Drift(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = demo(tmp.name)
        self.store = Store(tmp.name)
        self.profile = worker_profile(self.store, self.job)
        self.identity = freeze(self.store.root, self.profile)

    def test_match_and_corruption(self):
        with patch.object(self.store, "checked_path", side_effect=AssertionError):
            self.assertEqual(compare(self.store, self.job, self.identity)["status"], "MATCH")
        path = self.store.root / "validation-freezes" / (self.identity + ".json")
        path.write_text("{}")
        for key in (self.identity, "../x", "0" * 64):
            self.assertEqual(compare(self.store, self.job, key)["status"], "INVALID")

    def test_changes_redacted(self):
        self.profile["sources"]["core.py"] = "private-value"
        self.profile["dependencies"]["duckdb"] = "old"
        self.profile["versions"] = dict(self.profile["versions"], prompt="old")
        self.profile["generation"] = {"private-field": 0}
        self.profile["python"] = "old"
        self.profile["rule_version"] = "old"
        key = freeze(self.store.root, self.profile)
        result = compare(self.store, self.job, key)
        self.assertEqual(result["status"], "DRIFT")
        self.assertEqual(set(result["changes"]), {"sources.core.py", "dependencies.duckdb",
                         "versions.prompt", "generation", "python", "rule_version"})
        self.assertNotIn("private", json.dumps(result))

    def test_model_and_prompt(self):
        data = json.loads(self.store.job(self.job)["manifest"])
        data["model"]["generation"] = {"temperature": 0.1}
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE jobs SET manifest=? WHERE id=?", (json.dumps(data), self.job))
        self.assertEqual(compare(self.store, self.job, self.identity)["changes"],
                         ["generation.temperature", "model_sha256"])
        with patch("inference.PROMPT", "private-prompt"):
            result = compare(self.store, self.job, self.identity)
            self.assertEqual(result["status"], "INVALID")
            self.assertIn("Prompt", result["reason"])
