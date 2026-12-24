import unittest
from collections import Counter

from cxr_benchmark import TERMS, candidates, rejection_reason


class Rejections(unittest.TestCase):
    def test_reasons(self):
        for value, reason in [(None, "invalid_type"), ("bad", "missing_separator"),
                              ("other|x", "invalid_cue"), ("present| ", "blank_quote"),
                              ("absent|z", "quote_not_found"), ("possible|y", "ambiguous_quote"),
                              ("", None), ("present|x", None)]:
            self.assertEqual(rejection_reason("x y y", {"k": value}, "k"), reason)
        self.assertEqual(rejection_reason("x", {}, "k"), "missing_key")

    def test_retry_trace(self):
        rows = {k: dict(decision_status="UNRESOLVED") for k in TERMS}
        a, b = list(rows)[:2]
        replies = iter([{k: "" for k in list(rows)[2:]}, {a: "present|unique", b: "absent|bad"}])
        events, stats = [], Counter()
        candidates("unique", rows, stats, lambda *_: next(replies), rejected=events)
        self.assertEqual([e["reason"] for e in events], ["missing_key"]*2 + ["quote_not_found"])
        self.assertEqual(events[-1], dict(attempt=2, finding=b, reason="quote_not_found"))
        self.assertEqual(rows[b]["reason_code"], "MODEL_RETRY_EXHAUSTED")
        self.assertEqual(stats["quoted"], 1)
        self.assertEqual(stats["exhausted"], 1)

    # Synthetic replies reproduce the recorded reasons. Raw replies were not saved.
    def check_retry(self, findings, first, second, reasons):
        rows = {k: dict(decision_status="UNRESOLVED" if k in findings else "RESOLVED")
                for k in TERMS}
        calls, events, stats = [], [], Counter()
        replies = iter((first, second))

        def send(text, pending):
            calls.append(set(pending))
            value = next(replies)
            return dict.fromkeys(pending, value)

        candidates("No tuberculosis.", rows, stats, send, rejected=events)
        self.assertEqual(calls, [findings, findings])
        self.assertEqual(stats["retries"], 1)
        self.assertCountEqual(events, [
            dict(attempt=i, finding=k, reason=reason)
            for i, reason in enumerate(reasons, 1) for k in findings
        ])
        exhausted = len(reasons) == 2
        self.assertEqual(stats["exhausted"], len(findings) if exhausted else 0)
        self.assertEqual(stats["quoted"], 0 if exhausted else len(findings))
        for k in findings:
            row = rows[k]
            self.assertEqual(row["decision_status"], "NEEDS_REVIEW")
            if exhausted:
                self.assertEqual(row["reason_code"], "MODEL_RETRY_EXHAUSTED")
                self.assertIsNone(row.get("candidate_label"))
                self.assertIsNone(row.get("candidate_span"))
            else:
                self.assertEqual(row["reason_code"], "MODEL_SEMANTIC_REVIEW")
                self.assertEqual(row["candidate_label"], "NEGATIVE")
                self.assertEqual(row["candidate_span"], [0, 15])

    def test_row_4_invalid_cue_recovers_or_exhausts(self):
        bad = "negative|No tuberculosis"
        self.check_retry({"tuberculosis"}, bad, "absent|No tuberculosis", ["invalid_cue"])
        self.check_retry({"tuberculosis"}, bad, bad, ["invalid_cue", "invalid_cue"])

    def test_row_9_nonverbatim_quote_exhausts(self):
        self.check_retry({"pneumonia"}, "absent|No pneumonia", "absent|no tuberculosis",
                         ["quote_not_found", "quote_not_found"])

    def test_row_127_blank_retry_exhausts_all_eleven(self):
        findings = {"atelectasis", "consolidation", "edema", "emphysema", "fibrosis",
                    "infiltration", "mass", "nodule", "pneumonia", "pneumothorax", "tuberculosis"}
        self.check_retry(findings, "present|unmatched", "present|  ",
                         ["quote_not_found", "blank_quote"])

    def test_feedback_only_on_validation_retry(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                rows = {k: dict(decision_status="UNRESOLVED") for k in TERMS}
                calls = []

                def send(text, keys, **kwargs):
                    calls.append((set(keys), kwargs))
                    if len(calls) == 1:
                        return dict(dict.fromkeys(keys, ""), pneumonia="present|invented",
                                    tuberculosis="bad|unique")
                    return {"pneumonia": "present|unique", "tuberculosis": "absent| "}

                stats = Counter()
                candidates("unique", rows, stats, send, retry_feedback=enabled)
                reasons = {"pneumonia": "quote_not_found", "tuberculosis": "invalid_cue"}
                self.assertEqual(calls, [(set(TERMS), {}),
                                         (set(reasons), {"feedback": reasons} if enabled else {})])
                self.assertEqual(stats["quoted"], 1)
                self.assertEqual(stats["exhausted"], 1)

    def test_transport_retry_has_no_feedback(self):
        rows = {k: dict(decision_status="UNRESOLVED") for k in TERMS}
        stats = Counter()

        def send(text, keys):
            if stats["requests"] == 1:
                raise OSError()
            return dict.fromkeys(keys, "")

        candidates("unique", rows, stats, send, retry_feedback=True)
        self.assertEqual(stats["empty"], len(TERMS))
        self.assertEqual(stats["OSError"], 1)

    def test_feedback_request_payload(self):
        import json
        from io import BytesIO
        from unittest.mock import patch
        from cxr_benchmark import local

        with patch("cxr_benchmark.build_opener") as opener:
            request = opener.return_value.open
            request.side_effect = lambda *a, **kw: BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')
            local("unique", ["mass"])
            local("unique", ["mass"], feedback={"mass": "blank_quote"})
            a, b = [json.loads(call.args[0].data) for call in request.call_args_list]
            prompt = a["messages"][0]["content"]
            retry = b["messages"][0]["content"]
            self.assertTrue(retry.startswith(prompt))
            self.assertIn('"mass": "blank_quote"', retry)
            b["messages"][0]["content"] = prompt
            self.assertEqual(a, b)

    def test_temporal_only_changes_feedback_prompt(self):
        import json
        from io import BytesIO
        from unittest.mock import patch
        from cxr_benchmark import local

        with patch("cxr_benchmark.build_opener") as opener:
            request = opener.return_value.open
            request.side_effect = lambda *a, **kw: BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')
            for feedback in (None, {"mass": "invalid_cue"}):
                for temporal in (False, True):
                    local("unique", ["mass"], feedback=feedback, temporal=temporal)
            a, c, retry_b, retry_c = [json.loads(call.args[0].data) for call in request.call_args_list]
            self.assertEqual(a, c)
            prompt = retry_c["messages"][0]["content"]
            self.assertTrue(prompt.startswith(retry_b["messages"][0]["content"]))
            self.assertIn("completed treatment", prompt)
            self.assertIn('Return ""', prompt)
            retry_c["messages"][0] = retry_b["messages"][0]
            self.assertEqual(retry_b, retry_c)


class HistoryChecks(unittest.TestCase):
    def check_case(self, text, key, first, retry):
        rows = {k: dict(decision_status="UNRESOLVED" if k == key else "RESOLVED")
                for k in TERMS}
        calls, events, stats = [], [], Counter()
        replies = iter([first, retry])

        def send(report, pending, **kwargs):
            calls.append(kwargs)
            return {key: next(replies)}

        candidates(text, rows, stats, send, rejected=events, check_history=True)
        self.assertEqual(calls, [{}, {"feedback": {key: events[0]["reason"]}}])
        self.assertEqual(rows[key]["decision_status"], "NEEDS_REVIEW")
        self.assertEqual(stats["empty"], 0)
        return rows[key], [e["reason"] for e in events]

    def test_history_to_empty_stays_in_review(self):
        for index, text, quote, key in [
            (4, "h/o pulmonary TB, completed treatment.", "pulmonary TB", "tuberculosis"),
            (156, "History of pneumonia last month.", "History of pneumonia last month.", "pneumonia"),
            (363, "Tube in place. History of pneumonia last month.", "pneumonia last month", "pneumonia"),
            (410, "h/o pulmonary TB, completed treatment. Normal chest.", "completed treatment", "tuberculosis"),
        ]:
            with self.subTest(row=index):
                row, reasons = self.check_case(text, key, "absent|" + quote, "")
                self.assertEqual(reasons, ["historical_quote", "empty_after_history"])
                self.assertEqual(row["reason_code"], "MODEL_RETRY_EXHAUSTED")
                self.assertIsNone(row.get("candidate_label"))

    def test_row_294_recover_current_evidence(self):
        current = "pulmonary tb with cavitation at right perihilar region."
        text = "h/o pulmonary tb, completed treatment. " + current
        row, reasons = self.check_case(text, "tuberculosis", "absent|h/o pulmonary tb",
                                       "present|" + current)
        self.assertEqual(reasons, ["historical_quote"])
        self.assertEqual(row["candidate_span"], [text.index(current), len(text)])
        self.assertEqual(row["reason_code"], "MODEL_SEMANTIC_REVIEW")

    def test_second_attempt_history_also_blocked(self):
        for first in ("bad|TB", "absent|TB"):
            row, reasons = self.check_case("H/O TB.", "tuberculosis", first, "absent|TB")
            self.assertEqual(reasons[-1], "historical_quote")
            self.assertEqual(row["reason_code"], "MODEL_RETRY_EXHAUSTED")


class HistoryRecovery(unittest.TestCase):
    def test_row_482_unpunctuated_transition(self):
        from cxr_benchmark import historical_quote
        text = "h/o pulmonary TB Heart size cannot be evaluated on AP view   No active lung lesion"
        self.assertTrue(historical_quote(text, "No active lung lesion"))
        self.assertFalse(historical_quote(text, "No active lung lesion", scoped=True))
        self.assertTrue(historical_quote(text, "pulmonary TB", scoped=True))
        self.assertTrue(historical_quote(text, text, scoped=True))

    def test_row_294_targeted_third_request(self):
        from cxr_concurrency import history_metrics
        current = "pulmonary tb with cavitation at right perihilar region."
        text = "h/o pulmonary tb, completed treatment. History of pneumonia. " + current
        history = "absent|h/o pulmonary tb"
        for final, error in [("present|" + current, None), ("", "empty_after_history"),
                             (history, "historical_quote"), ("present|missing", "quote_not_found"),
                             (None, "OSError")]:
            with self.subTest(final=final):
                active = {"tuberculosis", "pneumonia", "mass"}
                rows = {k: dict(decision_status="UNRESOLVED" if k in active else "RESOLVED")
                        for k in TERMS}
                calls, events, stats = [], [], Counter()

                def send(report, keys, **kwargs):
                    calls.append((keys, kwargs))
                    if len(calls) < 3:
                        return dict(tuberculosis="bad|tb" if len(calls) == 1 else history,
                                    pneumonia="absent|History of pneumonia", mass="bad|mass")
                    if final is None:
                        raise OSError()
                    return {"tuberculosis": final}

                candidates(text, rows, stats, send, recovery=True, rejected=events)
                self.assertEqual((len(calls), stats["requests"], stats["retries"]), (3, 3, 2))
                self.assertEqual(calls[2], (["tuberculosis"], {"feedback": {"tuberculosis": "historical_quote"}}))
                self.assertEqual([e["reason"] for e in events if e["attempt"] == 3],
                                 [error] if error else [])
                self.assertEqual(stats["exhausted"], 2 + bool(error))
                self.assertEqual(stats["empty"], 0)
                self.assertTrue(all(rows[k]["decision_status"] == "NEEDS_REVIEW" for k in active))
                if not error:
                    self.assertEqual(rows["tuberculosis"]["candidate_span"], [text.index(current), len(text)])
                fields = {k: [r.get(f) for f in ("candidate_label", "candidate_span", "decision_status", "reason_code")]
                          for k, r in rows.items()}
                metrics = history_metrics({"294": fields}, {294: events}, True)
                self.assertEqual(metrics["third_requests"], 1)
                self.assertEqual(metrics["third_quoted"], int(not error))
                self.assertEqual(metrics["history_exhausted"], 1 + bool(error))
                self.assertEqual(metrics["format_exhausted"], 1)
