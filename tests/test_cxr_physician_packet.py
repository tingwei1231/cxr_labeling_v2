from io import BytesIO
import unittest

from openpyxl import load_workbook

from physician_packet import BL, SCOPE, SEM, TOPICS, make, topic
from physician_packet_import import parse, convert


class PacketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        refs={n:dict(view="Chest A-P View",report=f"Report {n}.") for n in range(2,102)}
        blind=[("B001","AP","=1+1",None,None)]
        cases=[(1,"Atelectasis."),(2,"Pleural thickening."),(3,"Atelectasis. Pleural thickening.")]
        q=[(None,)*6+("既有回覆",)]*len(TOPICS)
        book,cls.specs=make(blind,refs,cases,q)
        stream=BytesIO()
        book.save(stream)
        cls.data=stream.getvalue()

    def setUp(self):
        self.template=load_workbook(BytesIO(self.data))
        self.book=load_workbook(BytesIO(self.data))

    def test_unique_semantic_group_and_links(self):
        self.assertEqual(topic("Atelectasis. Apical pleural changes."),SEM[2])
        self.assertEqual([self.book[n].max_row for n in SEM],[3,3,3])
        self.assertEqual(self.book[BL]["C3"].data_type,"s")
        self.assertEqual(self.book.active["B4"].hyperlink.location,f"'{BL}'!A1")
        self.assertTrue(all(s.sheet_state=="visible" for s in self.book))

    def test_block_invalid_returns(self):
        for name,addr,value in [(BL,"C3","Changed"),(SCOPE,"D3","Z"),(SEM[0],"C3","=1"),
                                ("Coding","D3",1),("Uncertainty","C4","Edited")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                book=load_workbook(BytesIO(self.data))
                book[name][addr]=value
                parse(self.template,book,self.specs)

    def test_capture_responses(self):
        _,missing=parse(self.template,self.book,self.specs)
        self.assertIn("Cardiomegaly!D3",missing)
        self.assertNotIn("Exam Scope!F3",missing)
        for name,spec in self.specs.items():
            for addr,field in spec["fields"].items():
                if field["required"]:
                    self.book[name][addr]=(field["options"] or ["醫師意見"])[0]
        data,missing=parse(self.template,self.book,self.specs)
        self.assertFalse(missing)
        form,details=convert(self.book,data)
        self.assertEqual(form["cases"]["B001"]["answer"],1)
        self.assertEqual(details["tasks"][SCOPE][0]["scope"],"A")
        self.assertEqual(details["tasks"][SEM[2]][0]["source_row"],3)
        self.assertEqual(len(details["questions"]),10)
