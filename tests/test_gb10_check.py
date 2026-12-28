import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gb10_check as check
from storage import Store


class GB10(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "model.json"
        self.model = dict(adapter="local", engine="vllm", model="demo", model_revision="r1",
                          tokenizer_revision="r2", quantization="test", max_report_chars=512,
                          endpoint="http://127.0.0.1:8200/v1/chat/completions",
                          generation=dict(max_tokens=16, temperature=0))
        self.file.write_text(json.dumps(self.model))
        store = Store(self.root)
        with closing(store.connect()) as db, db:
            db.execute("INSERT INTO jobs VALUES (?,?, 'COMPLETED','t','t',NULL)",
                       ("one", json.dumps(dict(model=self.model))))

    def test_healthy_then_wrong_name_and_down(self):
        responses = {"/_stcore/health": b"ok", "/health": b"", "/v1/models": b'{"data":[{"id":"demo"}]}'}
        with patch.object(check, "fetch", side_effect=lambda host, port, path: responses[path]), \
                patch.object(check, "worker", return_value=True), patch.object(check, "gpu", return_value=True), \
                patch("platform.machine", return_value="aarch64"), patch("platform.system", return_value="Linux"):
            self.assertEqual(check.inspect_services(self.root, job="one")["status"], "PASS")
            responses["/v1/models"] = b'{"data":[]}'
            result = check.inspect_services(self.root, self.file)
            self.assertEqual(result["status"], "BLOCKED")
            self.assertEqual(result["checks"]["served_model"], "FAIL")
            del responses["/health"]
            result = check.inspect_services(self.root, self.file)
            self.assertEqual(result["checks"]["model_health"], "FAIL")
            self.assertEqual(result["checks"]["served_model"], "NOT_CHECKED")

    def test_invalid_config(self):
        for updates in [dict(adapter="fixed"), dict(generation={}), dict(model="verified-example"),
                        dict(endpoint="http://example.org/v1/chat/completions"),
                        dict(generation=dict(temperature=0, max_tokens=False))]:
            with self.assertRaises(ValueError):
                check.config(dict(self.model, **updates))
        with self.assertRaises(ValueError):
            check.fetch("example.org", 80, "/health")

    def test_missing_database_and_model(self):
        missing = self.root / "missing"
        with patch.object(check, "fetch", side_effect=ConnectionRefusedError), \
                patch.object(check, "gpu", side_effect=FileNotFoundError):
            result = check.inspect_services(missing)
            self.assertFalse(missing.exists())
            self.assertEqual(result["checks"]["database"], "FAIL")
            self.assertEqual(result["checks"]["inference_config"], "NOT_CHECKED")
            self.assertEqual(result["status"], "BLOCKED")

    def test_worker_workspace(self):
        proc = self.root / "123"
        proc.mkdir()
        (proc / "cwd").symlink_to(check.MAIN.parent)
        (proc / "cmdline").write_bytes(b"\0".join(s.encode() for s in
            ["python3", "main.py", "--root", str(self.root), "worker", ""]))
        self.assertTrue(check.worker(self.root, self.root))
        self.assertFalse(check.worker(self.root / "other", self.root))
