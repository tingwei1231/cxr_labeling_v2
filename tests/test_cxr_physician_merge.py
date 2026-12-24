import unittest

from cxr_physician_merge import merge


class Review(unittest.TestCase):
    def test_merge_and_notes(self):
        a = [[t, "觀察", "界線", "對照", "舊意見"] for t in
             "編碼 心臟大小 胸膜增厚 無異常 不確定語氣 病史與當前 腫塊與結節 乳頭影".split()]
        b = [[t, "甲 及 乙", "問題？", "補充"] for t in
             "無異常 胸膜與無異常 肺不張 心臟大小 候選規則".split()]
        rows = merge(a, b)
        self.assertEqual(len({r[0] for r in rows}), 10)
        self.assertIn("舊意見", rows[0][5])
        self.assertIn("補充", rows[0][5])
        self.assertEqual(rows[4][1], "甲")
        self.assertTrue(all(r[-1] is None for r in rows))
        with self.assertRaises(ValueError):
            merge(a, b[::-1])
