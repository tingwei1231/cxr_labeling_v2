"""Offline validation readiness workbook shared by the UI and local export."""
from datetime import datetime, timezone
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from validation_preflight import FIELDS, ROOT, inspect_readiness, inventory


def readiness_rows(blockers):
    labels = {**FIELDS, "approval": "核准紀錄", "authority": "獨立授權驗證", "runner": "專用執行入口"}
    if "record" in blockers:
        labels["record"] = "佐證清單"
    rows = []
    for key, title in labels.items():
        if key in blockers:
            state = "阻塞"
        elif key == "freeze":
            state = "快照已核對"
        elif key in ("development", "holdout"):
            state = "登記版本相符"
        elif key == "duplicate_audit":
            state = "查重紀錄相符"
        elif key == "approval":
            state = "核准範圍相符"
        else:
            state = "雜湊格式相符"
        rows.append({"檢查項目": title, "狀態": state, "阻塞原因": blockers.get(key, "—")})
    return rows


def sheet(book, name, headers, widths, rows):
    page = book.create_sheet(name)
    page.freeze_panes = "A2"
    page.sheet_view.showGridLines = False
    for col, width in enumerate(widths, 1):
        page.column_dimensions[get_column_letter(col)].width = width
    for index, values in enumerate([headers, *rows], 1):
        page.append(values)
        page.row_dimensions[index].height = 32
        for cell in page[index]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            blocked = cell.value in ("阻塞", "BLOCKED", "DRIFT", "INVALID")
            cell.font = Font(name="Microsoft JhengHei", bold=index == 1 or blocked,
                             color="FFFFFF" if index == 1 else "A13222" if blocked else "17354A")
            cell.fill = PatternFill("solid", fgColor="145868" if index == 1 else
                                    "FFF0EA" if blocked else "EFF6F8" if index % 2 == 0 else "FFFFFF")
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    page.auto_filter.ref = page.dimensions
    page.sheet_properties.pageSetUpPr.fitToPage = True
    page.page_setup.orientation = "landscape"
    page.page_setup.fitToWidth = 1
    page.page_setup.fitToHeight = 0
    page.print_title_rows = "1:1"


def workbook_bytes(result, report, comparison=None):
    book = Workbook()
    book.remove(book.active)
    job, identity, check = comparison or (None, None, {"status": "未比對"})
    blockers = result["blockers"]
    sheet(book, "驗證總覽", ["項目", "本次檢查結果"], [28, 92], [
        ["正式驗證", result["status"]],
        ["阻塞項數", len(blockers)],
        ["報表產生時間（UTC）", datetime.now(timezone.utc).isoformat(timespec="seconds")],
        ["核准範圍 SHA-256", result["scope_sha256"] or "佐證未齊"],
        ["正式快照 SHA-256", result["freeze_id"] or "尚未核對"],
        ["開發任務", job if re.fullmatch("[0-9a-f]{32}", job or "") else "—"],
        ["比對快照 SHA-256", identity or "未選擇"],
        ["環境比對", check["status"]],
        ["適用範圍", "僅盤點本機佐證。候選版本及開發任務比對結果均不能授權正式驗證。"],
        ["限制", "未重讀報告分片、核實病患及時間隔離內容或檢查伺服器實際權重。"],
    ])
    rows = readiness_rows(blockers)
    sheet(book, "準備度", list(rows[0]), [30, 24, 68], [list(row.values()) for row in rows])
    sheet(book, "技術佐證候選", ["項目", "候選 SHA-256"], [30, 85],
          [[FIELDS[key], value] for key, values in report["candidates"].items()
           for value in values or ["無可核對候選"]])
    details = check.get("changes") or [check.get("reason") or
                                        ("未選擇任務或快照" if not comparison else "無差異")]
    sheet(book, "環境比對", ["比對狀態", "差異欄位或說明"], [24, 85],
          [[check["status"], detail] for detail in details])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


if __name__ == "__main__":
    result = inspect_readiness(ROOT)
    content = workbook_bytes(result, inventory(ROOT, result["datasets"]))
    folder = ROOT / "validation-reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / datetime.now(timezone.utc).strftime("readiness-%Y%m%dT%H%M%S%fZ.xlsx")
    with path.open("xb") as stream:
        stream.write(content)
    print(path)
