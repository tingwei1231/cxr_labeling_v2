"""Synthetic H arm: targeted masked recovery, then read-only cue checks."""
from collections import Counter

from cxr_cue_pilot import TARGETS, cue_check
from cxr_mask_pilot import Case, PAST, history_span, masked, validate_quote
from cxr_trial import CUES

LABEL_CUES = {CUES[k]: k for k in ("present", "absent", "possible")}


def integrate(text, rows, stats, send, events, audit):
    flagged = {e["finding"] for e in events if e["reason"] == "historical_quote"}
    for key in sorted(flagged):
        row = rows[key]
        if row["reason_code"] != "MODEL_RETRY_EXHAUSTED":
            continue
        entry = audit.setdefault(key, {})
        if key not in PAST or len(list(PAST[key].finditer(text))) != 1:
            entry["mask"] = "no_unique_mask"
            continue
        case = Case("full", key, text)
        view = masked(case)
        entry["mask_span"] = list(history_span(case))
        stats["requests"] += 1
        stats["retries"] += 1
        try:
            reply = send(view, [key], feedback={key: "historical_quote"})
            if not isinstance(reply, dict):
                raise ValueError("invalid response")
        except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            reason = type(exc).__name__
            stats[reason] += 1
            result = dict(outcome=reason)
        else:
            result = validate_quote(case, view, reply)
        entry["mask"] = result["outcome"]
        for field in ("diagnostic", "normalization"):
            if field in result:
                entry[field] = result[field]
        if result["outcome"] != "quoted":
            reason = "empty_after_history" if result["outcome"] == "empty" else result["outcome"]
            events.append(dict(attempt=3, finding=key, reason=reason))
            continue
        stats["exhausted"] -= 1
        stats["quoted"] += 1
        row.update(candidate_label=CUES[result["cue"]], candidate_span=result["span"],
                   decision_status="NEEDS_REVIEW", reason_code="MODEL_SEMANTIC_REVIEW")

    for key, row in rows.items():
        if not row.get("candidate_label"):
            continue
        span = row["candidate_span"]
        cue = LABEL_CUES[row["candidate_label"]]
        check = cue_check(key, text, span, cue) if key in TARGETS else "unsupported"
        audit.setdefault(key, {}).update(check=check, span=span, cue=cue)
        if check == "cue_conflict":
            row.update(decision_status="NEEDS_REVIEW", reason_code="MODEL_CUE_CONFLICT")


def audit_counts(audits):
    entries = [item for report in audits.values() for item in report.values()]
    return dict(mask=Counter(e["mask"] for e in entries if "mask" in e),
                checks=Counter(e["check"] for e in entries if "check" in e),
                normalized=sum("normalization" in e and e["mask"] == "quoted" for e in entries))
