import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cxr_freeze import client, cxr_profile
from validation_freeze import freeze, verify


class BinaryFreeze(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for file in ("config.json", "generation_config.json", "tokenizer.json",
                     "tokenizer_config.json", "chat_template.jinja", "synthetic.safetensors"):
            (self.folder / file).write_text("fixture")
        (self.folder / "model.safetensors.index.json").write_text(
            json.dumps({"weight_map": {"layer": "synthetic.safetensors"}}))

    def test_drift(self):
        profile = cxr_profile(self.folder)
        self.assertEqual(profile["simulated_rules"], [])
        self.assertEqual(profile["clients"], 32)
        token = freeze(self.folder, profile)
        verify(self.folder, token, cxr_profile(self.folder))
        with self.assertRaisesRegex(ValueError, "simulated_rules"):
            verify(self.folder, token, cxr_profile(self.folder, ["angle-v1"]))
        for name, value in [("PROMPT", "changed"), ("CLIENTS", 64),
                            ("GENERATION", {"temperature": 1})]:
            with patch.object(client, name, value), self.assertRaisesRegex(ValueError, "FREEZE_MISMATCH"):
                verify(self.folder, token, cxr_profile(self.folder))
        for file in ("tokenizer.json", "synthetic.safetensors"):
            (self.folder / file).write_text("changed")
            with self.assertRaisesRegex(ValueError, "model_sha256"):
                verify(self.folder, token, cxr_profile(self.folder))
            (self.folder / file).write_text("fixture")

    def test_incomplete_model(self):
        (self.folder / "synthetic.safetensors").unlink()
        with self.assertRaisesRegex(ValueError, "WEIGHT_INDEX_MISMATCH"):
            cxr_profile(self.folder)
