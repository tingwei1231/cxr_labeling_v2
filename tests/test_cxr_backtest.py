import unittest
from unittest.mock import patch
from io import BytesIO
import json

from cxr_binary_client import predict
from cxr_backtest import KEYS, freeze, score
from cxr_adjudication import adjudicate, DECISIONS, RUN


class Backtest(unittest.TestCase):
    def test_seven_decisions(self):
        items = [dict(excel_row=i, finding=k, label=v) for (i,k),v in DECISIONS.items()]
        items.extend(dict(excel_row=i, finding="edema", label="NEGATIVE") for i in range(350))
        rows = [dict(x,decision_status="NEEDS_REVIEW",reference_code=0,
                     comparison="方向分歧" if x["label"]=="POSITIVE" else "編碼待確認") for x in items]
        output = adjudicate(items,dict(source=RUN,candidates=rows))
        self.assertEqual(sum(r["final_code"]==0 for r in output),7)
        self.assertEqual(sum(r["adjudication"]=="模型錯誤" for r in output),4)
        self.assertTrue(all(r["final_code"] is None for r in output[7:]))
        self.assertNotIn("final_code",rows[0])
        rows[0]["reference_code"]=1
        with self.assertRaises(ValueError):
            adjudicate(items,dict(source=RUN,candidates=rows))

    def test_isolated_payload_retries(self):
        with patch("cxr_binary_client.build_opener") as opener:
            def answer(value):
                return BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value)))])).encode())
            opener.return_value.open.side_effect=[answer({"mass": True}),answer({"mass":0})]
            self.assertEqual(predict("synthetic",["mass"]),{"mass":0})
            req=opener.return_value.open.call_args.args[0]
            body=json.loads(req.data)
            self.assertEqual(json.loads(body["messages"][1]["content"]),dict(targets=["mass"],report="synthetic"))
            self.assertTrue(req.full_url.startswith("http://127.0.0.1:8000/"))

    def test_missing_and_confusion(self):
        positive=dict.fromkeys(KEYS,1)
        negative=dict.fromkeys(KEYS,0)
        m, review=score([(i,r) for i,r in enumerate([positive,negative,positive,negative,positive])],
                        [positive,positive,negative,negative,dict.fromkeys(KEYS)])
        self.assertEqual(len(review),48)
        self.assertEqual(m["ALL"]["n"],80)
        self.assertEqual(m["ALL"]["missing_pos"],16)
        self.assertEqual(m["ALL"]["precision"],.5)
        self.assertAlmostEqual(m["ALL"]["recall"],1/3)
        self.assertAlmostEqual(m["ALL"]["f1"],.4)

    def test_raw_is_preserved(self):
        raw=dict.fromkeys(KEYS,0)
        result=freeze(["Findings: Cardiomegaly."],[raw])
        self.assertEqual(result["binary"][0]["cardiomegaly"],0)
        self.assertEqual(result["with_explicit"][0]["cardiomegaly"],1)
        with self.assertRaises(ValueError):
            freeze(["synthetic"],[dict(raw,mass=-1)])
