import unittest

from cxr_trial import NORMAL, TERMS, check_candidate, trial


class TrialTest(unittest.TestCase):
    def test_extended_phrases(self):
        for phrase, key, label in [
            ("[2] linear atelectasis over RUL", "atelectasis", "POSITIVE"),
            ("Patchy infiltrates in bilateral lower lungs", "infiltration", "POSITIVE"),
            ("A 1.8 cm nodule in RUL", "nodule", "POSITIVE"),
            ("Suspicious mass at left lower lung", "mass", "UNCERTAIN"),
            ("Questionable small nodule", "nodule", "UNCERTAIN"),
            ("Pulmonary edema is not excluded", "edema", "UNCERTAIN"),
            ("Unremarkable heart size and position", "cardiomegaly", "NEGATIVE"),
            ("Left pneumothorax with visible pleural line", "pneumothorax", "POSITIVE"),
            ("Hiatal hernia with retrocardiac air-fluid level", "hernia", "POSITIVE"),
            ("Emphysema with flattened diaphragm", "emphysema", "POSITIVE"),
        ]:
            report = "Findings: " + phrase + "."
            row = trial(report)[key]
            self.assertEqual(row["label"], label)
            span, = row["evidence"]
            self.assertEqual(report[span["start"]:span["end"]], phrase)
            self.assertIsNone(trial("History: " + phrase)[key]["label"])
        rows = trial("Cardiomegaly with pulmonary edema. No pulmonary edema.")
        self.assertEqual(rows["cardiomegaly"]["label"], "POSITIVE")
        self.assertEqual(rows["edema"]["decision_status"], "NEEDS_REVIEW")
        self.assertIsNone(trial("Clear lungs.")[NORMAL]["label"])
        self.assertIsNone(trial("No mass or suspicious nodule.")["mass"]["label"])

    def test_negative_lists(self):
        for phrase in ("No pulmonary edema no consolidation",
                       "No evidence of pulmonary edema or consolidation",
                       "No pulmonary edema, pleural effusion, and consolidation",
                       "portable ap s/p cabg unremarkable heart size and position no pulmonary edema no consolidation"):
            report = "Findings: " + phrase + "."
            rows = trial(report)
            for key in ("edema", "consolidation"):
                self.assertEqual(rows[key]["label"], "NEGATIVE")
                span, = rows[key]["evidence"]
                self.assertEqual(report[span["start"]:span["end"]], phrase)
            self.assertIsNone(rows[NORMAL]["label"])
            rows = trial(report + " Pulmonary edema is present.")
            self.assertEqual(rows["edema"]["decision_status"], "NEEDS_REVIEW")
            self.assertEqual(rows["consolidation"]["label"], "NEGATIVE")

    def test_negative_scope(self):
        for phrase in ("History: No pulmonary edema or consolidation",
                       "Comparison: No pulmonary edema or consolidation",
                       "No pulmonary edema and possible consolidation",
                       "No pulmonary edema, consolidation is present",
                       "No pulmonary edema or unknown phrase"):
            self.assertIsNone(trial(phrase)["edema"]["label"])

    def test_terms_and_evidence(self):
        self.assertEqual(len(TERMS), 15)
        for key, term in TERMS.items():
            for phrase, label in [(f"{term} is present", "POSITIVE"), (f"No {term}", "NEGATIVE"),
                                  (f"Possible {term}", "UNCERTAIN"), (f"Improving {term}", "POSITIVE"),
                                  (f"{term} has resolved", "NEGATIVE"), (f"Persistent {term}", "POSITIVE"),
                                  (f"{term} cannot be excluded", "UNCERTAIN")]:
                report = "History: 病史.\nFindings:  " + phrase + "."
                rows = trial(report)
                self.assertEqual(len(rows), 16)
                self.assertEqual(rows[key]["label"], label)
                span, = rows[key]["evidence"]
                self.assertEqual(report[span["start"]:span["end"]], phrase)
                self.assertEqual(rows[NORMAL]["label"], "NEGATIVE" if label == "POSITIVE" else None)

    def test_abstain(self):
        for report in ["History: Pneumonia is present.", "Findings: No significant change.",
                       "Findings: Possible pneumonia. No pneumonia.", "Findings: No mass."]:
            self.assertIsNone(trial(report)["pneumonia"]["label"])
        self.assertEqual(trial("Findings: No pneumonia. Pneumonia is present.")["pneumonia"]["decision_status"],
                         "NEEDS_REVIEW")

    def test_normal(self):
        report = "Impression: Normal chest radiograph."
        self.assertEqual(trial(report)[NORMAL]["label"], "POSITIVE")
        self.assertEqual(trial(report + " Possible pneumonia.")[NORMAL]["decision_status"], "NEEDS_REVIEW")

    def test_candidate(self):
        report = "Findings: Possible pneumonia."
        candidate = dict(quote="Possible pneumonia", finding_id="pneumonia", cue="possible")
        self.assertTrue(check_candidate(candidate, "pneumonia", report))
        for change in [dict(quote="pneumonia"), dict(cue="present"), dict(finding_id="mass"), dict(cue="unknown")]:
            self.assertFalse(check_candidate(candidate | change, "pneumonia", report))

    def test_inline_header(self):
        report = "Findings: No consolidation. Impression: Possible nodule. Pleural effusion is present."
        row = trial(report)["nodule"]
        self.assertEqual(row["label"], "UNCERTAIN")
        span, = row["evidence"]
        self.assertEqual(span["section"], "impression")
        self.assertEqual(report[span["start"]:span["end"]], "Possible nodule")

    def test_batches(self):
        from cxr_trial import probe
        from unittest.mock import Mock
        for reply in [[], [{"finding_id": "mass"}] * 3, None]:
            stats = probe(Mock(return_value=reply))
            self.assertEqual((stats["requests"], stats["retries"], stats["review"]), (12, 6, 10))

    def test_independent_conflicts(self):
        text = "ETT in place. No PTX. Possible nodule. No nodule. Some unfamiliar description."
        rows = trial(text)
        self.assertEqual(rows["pneumothorax"]["label"], "NEGATIVE")
        self.assertEqual(rows["nodule"]["decision_status"], "NEEDS_REVIEW")
        self.assertEqual(rows["mass"]["decision_status"], "UNRESOLVED")
        self.assertIsNone(rows[NORMAL]["label"])
        for key, term in TERMS.items():
            control = trial(f"Findings: No {term}.")
            for other, phrase in TERMS.items():
                if other == key:
                    continue
                change = trial(f"Findings: No {term}. Possible {phrase}. No {phrase}.")
                self.assertEqual(change[key], control[key])

    def test_vocabulary(self):
        from cxr_trial import LEXICON
        self.assertEqual(set(LEXICON), set(TERMS) | {NORMAL})
        rows = trial("Small left pleural effusion. No PTX. Possible TB. COPD. No pneumothrax.")
        self.assertEqual(rows["effusion"]["label"], "POSITIVE")
        self.assertEqual(rows["tuberculosis"]["label"], "UNCERTAIN")
        self.assertIsNone(rows["emphysema"]["label"])
        self.assertEqual(rows["pneumothorax"]["decision_status"], "NEEDS_REVIEW")
        self.assertEqual(rows[NORMAL]["label"], "NEGATIVE")
        self.assertIsNone(trial("History: TB.")["tuberculosis"]["label"])
        self.assertIsNone(trial("No effusion or PTX.")["pneumothorax"]["label"])

    def test_retry_only_invalid_targets(self):
        from cxr_benchmark import candidates
        from collections import Counter
        calls = []
        text = "No PTX. Questionable nodular opacity."
        rows = trial(text)

        def send(report, keys):
            calls.append(list(keys))
            return {k: ("possible|Questionable nodular opacity" if len(calls) == 2 else "possible|missing")
                    if k == "nodule" else "" for k in keys}

        counts = Counter()
        candidates(text, rows, counts, send)
        self.assertNotIn(NORMAL, calls[0])
        self.assertNotIn("pneumothorax", calls[0])
        self.assertEqual(calls[1], ["nodule"])
        self.assertEqual(rows["nodule"]["candidate_label"], "UNCERTAIN")
        self.assertIsNone(rows["nodule"]["label"])
        self.assertEqual(counts["retries"], 1)
