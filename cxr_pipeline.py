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


def revise(record, edits, note):
    """Return a new audit record. Missing predictions require a complete review."""
    if record["status"] != "pending" or not isinstance(edits, dict) or not note.strip():
        raise ValueError("Expected pending review and rationale")
    final = {**(record["output"] or {}), **edits}
    if not valid(final) or "missing_report" in record["reasons"]:
        raise ValueError("Incomplete review")
    return dict(record, status="reviewed", final=final,
                revisions=[*record["revisions"], dict(edits=edits.copy(), note=note)])


def export(records, metadata, base):
    dest = Path(mkdtemp(prefix="pipeline-", dir=base))
    (dest / "audit.json").write_text(json.dumps(dict(metadata=metadata, records=records),
                                                indent=2, ensure_ascii=False))
    book = Workbook()
    book.remove(book.active)
    rows = [[i, "\n".join(r["reasons"]), *[(r["output"] or {}).get(k) for k in KEYS], None]
            for i, r in enumerate(records, 1) if r["status"] == "pending"]
    ws = sheet(book, "待覆核", ["批次序號", "覆核原因", *KEYS, "確認理由"],
               [14, 44, *[22]*len(KEYS), 48], rows)
    for i, row in enumerate(rows, 2):
        ws.row_dimensions[i].height = max(44, 22 * len(row[1].splitlines()))
    sheet(book, "說明", ["項目", "內容"], [20, 85], [
        ["模式", ", ".join(metadata["simulate"]) or "原始預測，候選規則未套用"],
        ["填寫", "依批次序號對照本批報告。確認或修改各欄為 0 或 1，填寫確認理由。未完成者留空理由。"],
        ["範圍", "僅限本機開發集。序號從 1 起算，不是原始 Excel 列號。"]])
    book.create_sheet("批次").append([hash_file(dest / "audit.json")])
    book["批次"].sheet_state = "hidden"
    book.save(dest / "queue.xlsx")
    print(dest, dict(Counter(r["status"] for r in records)))


def ingest(directory):
    data = json.loads((directory / "audit.json").read_text())
    records = data["records"]
    book = load_workbook(directory / "queue.xlsx", read_only=True)
    if book["批次"]["A1"].value != hash_file(directory / "audit.json"):
        raise ValueError("Review batch mismatch")
    rows = iter(book["待覆核"].values)
    if next(rows) != ("批次序號", "覆核原因", *KEYS, "確認理由"):
        raise ValueError("Unexpected columns")
    pending = {i for i, r in enumerate(records, 1) if r["status"] == "pending"}
    for i, reasons, *values, note in rows:
        if type(i) is not int or i not in pending or reasons != "\n".join(records[i-1]["reasons"]):
            raise ValueError("Review row mismatch")
        pending.remove(i)
        if note is not None:
            if not isinstance(note, str) or note.startswith("="):
                raise ValueError("Expected plain text rationale")
            submitted = dict(zip(KEYS, values, strict=True))
            if not valid(submitted):
                raise ValueError("Expected complete binary review")
            before = records[i-1]["output"] or {}
            changes = {k: v for k, v in submitted.items() if before.get(k) != v}
            records[i-1] = revise(records[i-1], changes, note)
    book.close()
    if pending:
        raise ValueError("Missing review rows")
    export(records, data["metadata"], directory)


def run(simulate):
    texts = inputs()
    payload = (SOURCE / "predictions.json").read_bytes()
    if (hashlib.sha256(json.dumps(texts).encode()).hexdigest() != TEXTS
            or hashlib.sha256(payload).hexdigest() != FROZEN):
        raise ValueError("Unrecognized development snapshot")
    raw = json.loads(payload)["binary"]
    records = [process(t, r, simulate) for t, r in zip(texts, raw, strict=True)]
    versions = {p: hash_file(Path(__file__).with_name(p)) for p in
                ("cxr_pipeline.py", "cxr_normal.py", "cxr_enhance.py", "cxr_trial.py", "cxr_backtest.py")}
    export(records, dict(simulate=sorted(set(simulate)), texts=TEXTS, predictions=FROZEN,
                         versions=versions), BASE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--simulate", action="append", choices=RULES.values(), default=[])
    group.add_argument("--ingest", type=Path)
    args = parser.parse_args()
    if args.ingest:
        ingest(args.ingest)
    else:
        run(args.simulate)
