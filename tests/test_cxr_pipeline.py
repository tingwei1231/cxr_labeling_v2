import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from cxr_pipeline import KEYS, NORMAL, process


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.raw = dict.fromkeys(KEYS, 0)

    def test_default_and_simulation(self):
        text = "Obliteration of left costophrenic angle. Catheter in place."
        self.raw[NORMAL] = 1
        a = process(text, self.raw)
        self.assertEqual(a["output"], self.raw)
        self.assertEqual(a["status"], "pending")
        self.assertTrue(a["events"][0]["evidence"])
        b = process(text, self.raw, ["angle-v1"])
        self.assertEqual(b["output"]["effusion"], 1)
        self.assertIn("inconsistent:output", b["reasons"])
        self.assertEqual(self.raw["effusion"], 0)
        with self.assertRaises(ValueError):
            process(text, self.raw, ["unknown"])
