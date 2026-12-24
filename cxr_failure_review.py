"""Synthetic benchmark review only. Preserve all original candidate decisions."""
from collections import Counter

from cxr_trial import trial


def review(items, rows, traces):
    states, failures = {}, []
    for index, text in items:
        fields = rows[str(index)]
        rules = trial(text)
        if fields.keys() != rules.keys():
            raise ValueError("Incomplete finding set")
        states[str(index)] = current = {}
        for key, (candidate, _, status, reason) in fields.items():
            if reason == "MODEL_RETRY_EXHAUSTED":
                state = "INFERENCE_FAILED"
                events = [e for e in traces.get(str(index), []) if e["finding"] == key]
                failures.append(dict(excel_row=index, finding=key, status="pending",
                                     attempts=events, reason=reason))
            elif status == "RESOLVED":
                if reason != rules[key]["reason_code"] or not rules[key]["label"]:
                    raise ValueError("Rule version mismatch")
                state = "RULE_" + rules[key]["label"]
            elif status == "NEEDS_REVIEW":
                state = "CANDIDATE_" + candidate if candidate else "REVIEW"
            elif status == "UNRESOLVED" and reason == "NO_CURRENT_EVIDENCE":
                state = "NO_CURRENT_EVIDENCE"
            else:
                state = "UNRESOLVED"
            current[key] = state
    counts = Counter(state for row in states.values() for state in row.values())
    return dict(counts=counts, states=states, failures=failures)
