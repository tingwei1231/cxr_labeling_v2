"""Offline comparison of report-level review policies on identical frozen candidates."""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from openpyxl import Workbook

from core import sections
import gb10_history
import gb10_stress
from gb10_stress_report import score
from storage import hash_file
from validation_report import sheet

POLICIES = ("baseline", "history", "extended")
CLINICAL = re.compile(r"(?im)^[ \t]*clinical[ \t]+history[ \t]*:")


def source(text, start, end, extended=False):
    if start is None:
        return None
    for name, a, b in sections(text):
        if a <= start < end <= b:
            if extended and CLINICAL.search(text, a, end):
                return "clinical history"
            return name
    raise ValueError("INVALID_SPAN")


def flag(text, start, end, policy):
    if policy == "baseline":
        return False
    return source(text, start, end, policy == "extended") in ("history", "clinical history")


def evaluate(rows, batch):
    _, _, routes, details = score(rows, batch=batch)
    fields = defaultdict(list)
    evidence = []
    for i, group, _, name, label, predicted, a, b, start, end, status, text in details:
        flags = {p: flag(text, start, end, p) for p in POLICIES}
        fields[i].append(flags)
        evidence.append([i, group, name, label, predicted, status, source(text, start, end, True),
                         start, end, text[start:end] if start is not None else None,
                         flags["history"], flags["extended"], text])
    totals, reports = summarize(routes, fields, POLICIES)
    return totals, reports, evidence


def summarize(routes, fields, policies):
    reports = []
    for i, group, _, _, _, missing, full, *_ in routes:
        for policy in policies:
            hit = any(f[policy] for f in fields[i])
            review = missing or hit
            reports.append(dict(index=i, group=group, policy=policy, full=full, missing=missing,
                                hit=hit, added=hit and not missing, review=review,
                                correct_review=review and full, passed=full and not review,
                                missed=not full and not review))
    totals = []
    for group in list(dict.fromkeys(r["group"] for r in reports)) + ["all"]:
        for policy in policies:
            subset = [r for r in reports if r["policy"] == policy and group in ("all", r["group"])]
            counts = {k: sum(r[k] for r in subset) for k in subset[0] if k not in ("index", "group", "policy")}
            totals.append(dict(group=group, policy=policy, reports=len(subset), **counts))
    return totals, reports


def load(root, previous):
    cfg = root / "settings.json"
    raw = root / "predictions.jsonl"
    timing = root / "timing.json"
    paths = [cfg, raw, timing]
    if previous:
        summary = root / "summary.json"
        hashes = json.loads(summary.read_text())["sha256"]
        if any(hash_file(p) != hashes[p.name] for p in paths):
            raise ValueError("SOURCE_MISMATCH")
        paths.append(summary)
    expected = gb10_stress.settings() if previous else gb10_history.config()
    if json.loads(cfg.read_text()) != expected:
        raise ValueError("SETTINGS_MISMATCH")
    batch = gb10_stress.checked_batch() if previous else gb10_history.batch()
    result = evaluate(map(json.loads, raw.read_text().splitlines()), batch)
    return result, {p.name: hash_file(p) for p in paths}


def export(root, previous):
    batches = []
    for title, folder, old in (("回測", previous, True), ("新增", root, False)):
        result, hashes = load(folder, old)
        batches.append((title, folder, result, hashes))
    return write_report(root, batches, ["History", "含擴充"])


def write_report(root, batches, columns):
    book = Workbook()
    book.remove(book.active)
    summary = {}
    for title, folder, (totals, reports, evidence), hashes in batches:
        summary[title] = dict(source=folder.name, totals=totals, sha256=hashes)
        sheet(book, title+"比較", ["組別", "策略", "份數", "原全對", "原缺欄", "命中", "新增覆核",
                                  "總覆核", "全對送審", "全對放行", "錯誤放行"],
              [18]*11, [list(r.values()) for r in totals])
        sheet(book, title+"分流", ["索引", "組別", "策略", "原全對", "原缺欄", "命中", "新增覆核",
                                  "總覆核", "全對送審", "全對放行", "錯誤放行"],
              [18]*11, [list(r.values()) for r in reports])
        sheet(book, title+"證據", ["索引", "組別", "目標", "預期", "預測", "狀態", "段落含擴充",
                                  "起", "迄", "引用文字", *columns, "合成原文"],
              [18]*9+[65]+[22]*len(columns)+[95], evidence)
    path = root / "comparison.xlsx"
    with path.open("xb") as out:
        book.save(out)
    summary["workbook_sha256"] = hash_file(path)
    with (root / "summary.json").open("x") as out:
        json.dump(summary, out, ensure_ascii=False, indent=2)
    return summary


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
