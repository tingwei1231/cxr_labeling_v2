from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook

from borderline_blind import select_pair, verify, workbook
from cxr_pipeline import KEYS


class BlindTests(unittest.TestCase):
    def test_no_key_and_literal_report(self):
        data = [("Chest A-P View","=1+1",dict(group="PRIVATE_KEY",original=0)),
                ("Chest P-A View","Borderline  cardiomegaly.",dict(prediction=1))]
        with TemporaryDirectory() as root:
            path = Path(root)/"test.xlsx"
            workbook(data,path)
            verify(path,data)
            with ZipFile(path) as z:
                self.assertFalse(any(b"PRIVATE_KEY" in z.read(n) for n in z.namelist()))
            book = load_workbook(path)
            self.assertEqual(str(book.active.data_validations.dataValidation[0].sqref),"D2:D3")
            self.assertEqual(str(book["Instructions"].data_validations.dataValidation[0].sqref),"B6")
            book.active["D2"] = 0
            book.save(path)
            with self.assertRaisesRegex(ValueError,"CONTENT_DRIFT"):
                verify(path,data)

    def test_exact_pair_selection(self):
        ref = dict(dict.fromkeys(KEYS,0),view="Chest A-P View",report="Borderline cardiomegaly.")
        positive = dict(ref,cardiomegaly=1)
        answers = [(1,ref),(2,positive),(3,positive),(4,dict(positive,view="Chest P-A View")),
                   (5,dict(positive,effusion=1))]
        self.assertEqual([i for i,_ in select_pair(answers)],[1,2,3])
        with self.assertRaises(ValueError):
            select_pair(answers[:2])
