import unittest

from cxr_concurrency import process, reports


class Failures(unittest.TestCase):
    def test_blank_retry_only_failed_key(self):
        for bad in ("   ", "present| ", "absent|", "possible|\t"):
            calls = []

            def send(text, keys, **kwargs):
                calls.append(list(keys))
                return dict.fromkeys(keys, "") | {"pneumonia": bad if len(calls) == 1 else "absent|clear"}

            events = []
            _, rows, stats, _ = process((2, "clear"), send, events)
            self.assertEqual(calls[1:], [["pneumonia"]])
            self.assertEqual(events[0]["reason"], "blank_quote")
            self.assertEqual(rows["pneumonia"][0], "NEGATIVE")
            self.assertEqual(stats["exhausted"], 0)

    def test_synthetic_exhaustion(self):
        data = reports()
        cases = [(4, {"tuberculosis"}, "invalid|x", "invalid|x"),
                 (9, {"pneumonia"}, "present|missing-token", "present|missing-token"),
                 (127, set("atelectasis consolidation edema emphysema fibrosis infiltration mass "
                           "nodule pneumonia pneumothorax tuberculosis".split()),
                  "present|missing-token", "absent| ")]
        for i, failed, first, second in cases:
            calls = []

            def send(text, keys):
                calls.append(set(keys))
                return {k: (first if len(calls) == 1 else second) if k in failed else "" for k in keys}

            events = []
            _, rows, stats, _ = process((i, data[i-2]), send, events)
            self.assertEqual(calls[1:], [failed])
            self.assertEqual(stats["exhausted"], len(failed))
            for key in failed:
                self.assertEqual(rows[key], [None, None, "NEEDS_REVIEW", "MODEL_RETRY_EXHAUSTED"])
            if i == 127:
                self.assertEqual([e["reason"] for e in events],
                                 ["quote_not_found"] * 11 + ["blank_quote"] * 11)

    def test_review_states_and_trace(self):
        from cxr_failure_review import review
        item = (2, "No pneumonia. Clear.")

        def send(text, keys):
            return dict.fromkeys(keys, "") | {"edema": "possible| ", "mass": "absent|Clear"}

        events = []
        _, fields, _, _ = process(item, send, events)
        result = review([item], {"2": fields}, {"2": events})
        states = result["states"]["2"]
        self.assertEqual(states["pneumonia"], "RULE_NEGATIVE")
        self.assertEqual(states["edema"], "INFERENCE_FAILED")
        self.assertEqual(states["mass"], "CANDIDATE_NEGATIVE")
        self.assertEqual(states["nodule"], "NO_CURRENT_EVIDENCE")
        failure, = result["failures"]
        self.assertEqual(failure["attempts"], events)
        self.assertIsNone(fields["edema"][0])
