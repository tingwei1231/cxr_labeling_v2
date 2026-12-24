"""Local development replay and review. No inference or production writes."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook

from cxr_backtest import BASE, explicit, inputs
from cxr_enhance import ANGLE, NIPPLE, SOURCE, proposals
from cxr_induction import DISEASES, KEYS, NORMAL, sheet
from cxr_normal import ARMS, cues
from storage import hash_file

# Paired development snapshot, in original shard order.
TEXTS = "744821ae4cb15887326071818edc5b3e949f8ab1ff25f1286c0f5fa6dcbd9d95"
FROZEN = "77a4f6e211b2692e94a7da1f8e2436ce668167194d40f631e97eb55325688d4a"
RULES = {"effusion": "angle-v1", "nodule": "nipple-v1", NORMAL: "normal-v1"}
LANGUAGE = {
    "uncertain": r"\b(?:possible|possibly|maybe|suspect(?:ed)?|cannot (?:be )?exclude[d]?|r/o|unlikely|may|borderline|undetermined)\b",
    "history": r"\b(?:h/o|history of|previous(?:ly)?|prior|resolved|completed treatment)\b",
}


def valid(row):
    return (isinstance(row, dict) and set(row) == set(KEYS)
            and all(type(v) is int and v in (0, 1) for v in row.values()))


def process(text, raw, simulate=()):
    enabled = set(simulate)
    if enabled - set(RULES.values()):
        raise ValueError("Unknown rule version")
    reasons, events = [], []
    usable = valid(raw)
    result = raw.copy() if usable else None
    if not usable:
        reasons.append("missing_prediction" if raw is None or (
            isinstance(raw, dict) and set(raw) == set(KEYS) and all(
                v is None for v in raw.values())) else "invalid_prediction")
    if not isinstance(text, str) or not text.strip():
        reasons.append("missing_report")
        result = None
    else:
        for name, pattern in LANGUAGE.items():
            if re.search(pattern, text, re.I):
                reasons.append(name)
        if usable:
            for key, value in explicit(text).items():
                if value is not None and value != raw[key]:
                    reasons.append("explicit_conflict:" + key)
        candidates = proposals(text)
        flags = sorted(cues(text) & ARMS["combined"])
        if flags:
            candidates[NORMAL] = 0
        for key, value in candidates.items():
            rule = RULES[key]
            reasons.append("candidate:" + rule)
            if usable and raw[key] != value:
                reasons.append("model_conflict:" + key)
            applied = result is not None and rule in enabled
            events.append(dict(rule=rule, key=key, proposed=value, applied=applied,
                               evidence=flags if key == NORMAL else [
                                   list(match.span()) for match in
                                   (ANGLE if key == "effusion" else NIPPLE).finditer(" ".join(text.casefold().split()))
                               ]))
            if applied:
                result[key] = value
    for stage, row in (("model", raw if usable else None), ("output", result)):
        if row and row[NORMAL] and any(row[k] for k in DISEASES):
            reasons.append("inconsistent:" + stage)
    return dict(raw=raw, output=result, events=events, reasons=reasons,
                status="pending" if reasons else "unflagged", revisions=[])
