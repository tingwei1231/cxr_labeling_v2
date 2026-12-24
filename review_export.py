"""Read-only review snapshots for local synthetic jobs."""
from collections import Counter, defaultdict
from pathlib import Path
from uuid import uuid4

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from core import canonical, digest
from storage import RESULT_SCHEMA

MAX_ROWS = 1_048_576


def append(sheet, values, header=False):
    if sheet.export_rows >= MAX_ROWS:
        raise ValueError("EXCEL_ROW_LIMIT")
    cells = []
    for value in values:
        if isinstance(value, list):
            value = canonical(value)
        if isinstance(value, str) and len(value) > 32767:
            raise ValueError("EXCEL_CELL_LIMIT")
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"
        if isinstance(value, float) and sheet.title == "覆核統計":
            cell.number_format = "0.00%"
        if header:
            cell.fill = PatternFill("solid", fgColor="144B60")
            cell.font = Font(color="FFFFFF", bold=True)
        cells.append(cell)
    sheet.append(cells)
    sheet.export_rows += 1


def tab(book, name, headers):
    sheet = book.create_sheet(name)
    sheet.export_rows = 0
    sheet.freeze_panes = "B2"
    for i, title in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(i)].width = 38 if title in (
            "report_id", "job_id", "rationale", "created", "值", "evidence") else 23
    append(sheet, headers, True)
    return sheet


def metrics(stats):
    def rate(n, d):
        return n / d if d else None
    return dict(stats, completion=rate(stats["reviewed"], stats["eligible"]),
                correction=rate(stats["changed"], stats["comparable"]))


def build(store, job_id, finding=None, book=None):
    if book is not None and not finding:
        raise ValueError("EXCEL_REQUIRES_FINDING_FILTER")
    snapshot, events = store.review_snapshot(job_id, finding)
    job, _, stamp = snapshot
    metadata = dict(job_id=job_id, job_fingerprint=digest(job["manifest"]), snapshot_at=stamp,
                    job_status=job["status"], incomplete=job["status"] != "COMPLETED", finding=finding)
    latest = {(e["report_id"], e["finding_id"]): e for e in events}
    if book is not None:
        info = tab(book, "快照", ["項目", "值"])
        totals = tab(book, "覆核統計", ["病徵", "總欄位", "應覆核", "已覆核", "待覆核", "完成率",
                                     "可比較", "修正", "修正率", "新增判定"])
        distribution = tab(book, "標籤分布", ["病徵", "標籤", "原始", "覆核後"])
        original = tab(book, "原始標註", RESULT_SCHEMA.names)
        keys = ["report_id", "finding_id"]
        final = tab(book, "覆核後結果", keys + ["原始標籤", "候選", "有效標籤", "狀態", "覆核版本"])
        changes = tab(book, "差異", keys + ["比較基準", "覆核標籤", "類型", "覆核版本"])
        pending = tab(book, "待覆核", keys + ["判定狀態", "原因", "候選"])
        fields = keys + ["version", "action", "previous_label", "label", "reviewer", "rationale",
                         "created", "package_hash"]
        history = tab(book, "覆核歷程", fields)
        for event in events:
            append(history, [event[k] for k in fields])
    stats = defaultdict(Counter)
    labels = defaultdict(Counter)
    for row in store.results(job_id, snapshot):
        key = row["finding_id"]
        if finding and key != finding:
            continue
        pair = (row["report_id"], key)
        event = latest.pop(pair, None)
        eligible = row["decision_status"] in ("NEEDS_REVIEW", "UNRESOLVED")
        current = event["label"] if event else row["label"]
        base = row["label"] or row["candidate_label"]
        counts = stats[key]
        counts["total"] += 1
        counts["eligible"] += int(eligible)
        counts["reviewed"] += int(bool(event))
        counts["pending"] += int(eligible and not event)
        counts["comparable"] += int(bool(event and base))
        counts["changed"] += int(bool(event and base and base != current))
        counts["added"] += int(bool(event and not base))
        labels[key, row["label"] or "未判定"]["before"] += 1
        labels[key, current or "未判定"]["after"] += 1
        if book is not None:
            append(original, [row[k] for k in RESULT_SCHEMA.names])
            append(final, [*pair, row["label"], row["candidate_label"], current,
                           "REVIEWED" if event else row["decision_status"], event["version"] if event else None])
            if event and base != current:
                append(changes, [*pair, base, current, "修正" if base else "新增判定", event["version"]])
            if eligible and not event:
                append(pending, [*pair, row["decision_status"], row["reason_code"], row["candidate_label"]])
    if latest:
        raise ValueError("UNMATCHED_REVIEW")
    summary = {k: metrics(v) for k, v in sorted(stats.items())}
    if book is not None:
        if not summary:
            raise ValueError("NO_MATCHING_RESULTS")
        for key, value in metadata.items():
            append(info, [key, value])
        append(info, ["完成率", "已覆核欄位 / 原始待審及未決欄位"])
        append(info, ["修正率", "最新判定不同於原始標籤或候選的欄位 / 有比較基準的已覆核欄位。分母為零時留空。"])
        append(info, ["有效標籤", "優先採用最新覆核，否則保留原始標籤。未覆核候選不自動採用，衍生欄位未重算。"])
        for key, v in summary.items():
            append(totals, [key, *[v[k] for k in ("total", "eligible", "reviewed", "pending",
                          "completion", "comparable", "changed", "correction", "added")]])
        for pair, values in sorted(labels.items()):
            append(distribution, [*pair, values["before"], values["after"]])
    return dict(metadata=metadata, summary=summary)


def export_review(store, job_id, finding, target):
    target = Path(target)
    temporary = target.with_name(f".{uuid4().hex}.xlsx")
    book = Workbook(write_only=True)
    try:
        report = build(store, job_id, finding, book)
        book.save(temporary)
        temporary.replace(target)
        return report
    finally:
        for sheet in book:
            if not sheet.closed:
                sheet.close()
        book.close()
        temporary.unlink(missing_ok=True)
