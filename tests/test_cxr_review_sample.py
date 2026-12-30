import unittest
from unittest.mock import patch

from cxr_review_sample import policy, summarize, evaluate, predict
from cxr_pipeline import KEYS
from pathlib import Path
from tempfile import TemporaryDirectory
from storage import hash_file
import json


class SampleTests(unittest.TestCase):
    def test_lower_bound(self):
        for text in ("Metallic clips.", "Possible mass.", "History of pneumonia.",
                     "Consolidation and/or mass with atelectasis in medial left upper lung fields."):
            minimum = policy("Chest A-P View", text)
            for value in (0, 1):
                self.assertLessEqual(minimum, policy("Chest A-P View", text, dict.fromkeys(KEYS,value)))

    def test_overlap(self):
        self.assertEqual(summarize([{"a","b"},set(),{"b"}]),
                         dict(n=3, review=2, overlap=1, reasons={"a":1,"b":2}))

    def test_invalid_prediction(self):
        with self.assertRaises(ValueError):
            evaluate([("1","fresh","Chest A-P View","Mass.")], [{}])

    @patch("cxr_review_sample.model")
    @patch("cxr_review_sample.read_sample")
    def test_prediction_freeze(self, read, model):
        read.return_value = [("1","fresh","Chest A-P View","Possible mass.")]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"plan.json").write_text("{}")
            (folder/"minimum.json").write_text(json.dumps(dict(plan=hash_file(folder/"plan.json"))))
            model.return_value = [None]
            with self.assertRaisesRegex(ValueError,"INCOMPLETE_BINARY"):
                predict(folder,"id","docker")
            self.assertFalse(list(folder.glob("*/summary.json")))
            model.return_value = [dict.fromkeys(KEYS,0)]
            out = predict(folder,"id","docker")
            model.assert_called_with(["Possible mass."],"id",False)
            self.assertEqual(json.loads((out/"summary.json").read_text())["groups"]["fresh"]["review"],1)
