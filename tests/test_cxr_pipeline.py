import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from cxr_pipeline import KEYS, NORMAL, export, ingest, process, revise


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

    def test_invalid(self):
        for raw in (None, {}, dict(self.raw, nodule=True), dict.fromkeys(KEYS)):
            r = process("Catheter.", raw, ["normal-v1"])
            self.assertIsNone(r["output"])
            with self.assertRaises(ValueError):
                revise(r, {}, "check")
        with self.assertRaises(ValueError):
            revise(process(" ", self.raw), self.raw, "check")

    def test_roundtrip(self):
        r = process("History of possible fracture.", self.raw)
        self.assertTrue({"history", "uncertain"} <= set(r["reasons"]))
        with TemporaryDirectory() as d:
            export([r], {"simulate": []}, d)
            folder, = Path(d).iterdir()
            path = folder / "queue.xlsx"
            book = load_workbook(path)
            ws = book["待覆核"]
            ws.cell(2, 3).value = 1
            ws.cell(2, len(KEYS)+3).value = "confirmed"
            book.save(path)
            ingest(folder)
            dst, = folder.glob("pipeline-*/audit.json")
            result = json.loads(dst.read_text())["records"][0]
            self.assertEqual(result["raw"], self.raw)
            self.assertEqual(result["revisions"][0]["edits"], {KEYS[0]: 1})
            self.assertEqual(result["status"], "reviewed")
            book["批次"]["A1"] = "wrong"
            book.save(path)
            with self.assertRaisesRegex(ValueError, "batch mismatch"):
                ingest(folder)
