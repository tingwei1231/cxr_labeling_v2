from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from validation_preflight import inspect_readiness, inventory
from validation_report import workbook_bytes


class Report(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def export(self, comparison=None):
        result = inspect_readiness(self.root)
        report = inventory(self.root, result["datasets"])
        book = load_workbook(BytesIO(workbook_bytes(result, report, comparison)))
        self.assertEqual(book.sheetnames, ["驗證總覽", "準備度", "技術佐證候選", "環境比對"])
        self.assertEqual(book.worksheets[0]["B2"].value, "BLOCKED")
        self.assertEqual(book.worksheets[0]["B3"].value, len(result["blockers"]))
        self.assertEqual(book.worksheets[1].max_row, 1 + len(result["blockers"]))
        self.assertFalse(any(c.data_type == "f" for page in book for row in page for c in row))
        return book

    def test_missing_and_invalid(self):
        self.assertEqual(self.export()["環境比對"]["A2"].value, "未比對")
        (self.root / "validation-evidence.json").write_text('{"secret":"private-report"}')
        book = self.export()
        self.assertNotIn("private-report", str([list(page.values) for page in book]))
        self.assertEqual(book["準備度"]["A13"].value, "佐證清單")

    def test_environment(self):
        for check in [{"status": "MATCH"}, {"status": "DRIFT", "changes": ["python", "sources.core.py"]},
                      {"status": "INVALID", "reason": "=1+1"}]:
            book = self.export(("a" * 32, "b" * 64, check))
            self.assertEqual(book["驗證總覽"]["B8"].value, "b" * 64)
            self.assertEqual(book["環境比對"]["A2"].value, check["status"])
            if check["status"] == "DRIFT":
                self.assertEqual(book["環境比對"]["B3"].value, "sources.core.py")
