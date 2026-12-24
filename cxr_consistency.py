"""Offline review priorities for synthetic H candidates. Never changes a decision."""
import json
import re
import sys
from collections import Counter

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from cxr_evidence import label_variants, load_candidates, matches


def signal(key, quote):
    text = " ".join(quote.lower().strip().rstrip(".").split())
    if key == "cardiomegaly" and re.fullmatch(
        r"(?:unremarkable|normal) heart size(?: and (?:position|configuration))?"
        r"|heart size is within normal limits?|(?:the )?heart seems not enlar?ged"
        r"|no enlargement of heart size", text
    ):
        return "normal_heart"
    if re.fullmatch(r"clear lungs|both lung fields are clear|no (?:obvious )?active lung lesion(?: is seen)?", text):
        return "general_normal"
    if matches(r"unlikely|possible|cannot be excluded|is not excluded|r/o|suspect|"
               r"suspicious for|suggestive of|activity undetermined", text):
        return "uncertain_wording"
    return "not_assessed"


def prioritize(data, items):
    variants = label_variants(data, items)
    groups = {(i, g["finding"]): f"V{n:02}" for n, g in enumerate(variants, 1)
              for indices in g["rows_by_label"].values() for i in indices}
    reviewed = []
    for item in items:
        i, key = item["excel_row"], item["finding"]
        group = groups.get((i, key), "")
        cue = signal(key, data[i-2][item["start"]:item["end"]])
        reasons = []
        if item["category"] == "possible_mismatch":
            reasons.append("病徵交叉引用")
        if item["cue_check"] == "cue_conflict" or (cue == "normal_heart" and item["label"] != "NEGATIVE"):
            reasons.append("方向衝突")
        if cue == "uncertain_wording" and item["label"] != "UNCERTAIN":
            reasons.append("不確定用語與標籤分歧")
        priority = "P0" if reasons else "P1"
        if group:
            reasons.append("同引文標籤分歧")
        if cue == "general_normal" or item["category"] == "unclassified":
            reasons.append("缺少目標病徵明確用語")
        if not reasons:
            priority = "P2"
        reviewed.append(dict(item, priority=priority, signal=cue, group=group, flags=reasons))
    return sorted(reviewed, key=lambda r: (r["priority"], r["group"] or "Z", r["excel_row"], r["finding"]))


def workbook(path, rows):
    book = Workbook()
    sheet = book.active
    sheet.title = "優先覆核"
    sheet.append(["優先", "原始列號", "病徵", "模型標籤", "覆核原因", "比對組", "關聯分類",
                  "語句線索", "引文起點", "終點不含", "醫師意見", "備註"])
    colors = {"P0": "FCE1D7", "P1": "FFF1C8"}
    for r in rows:
        if r["priority"] == "P2":
            continue
        sheet.append([r["priority"], r["excel_row"], r["finding"], r["label"], "、".join(r["flags"]),
                      r["group"], r["category"], r["signal"], r["start"], r["end"], None, None])
        sheet.cell(sheet.max_row, 1).fill = PatternFill("solid", fgColor=colors[r["priority"]])
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="17465A")
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center")
    for col, width in zip("ABCDEFGHIJKL", (9, 13, 23, 16, 51, 11, 23, 24, 13, 13, 21, 40)):
        sheet.column_dimensions[col].width = width
    sheet.freeze_panes = "D2"
    sheet.auto_filter.ref = sheet.dimensions
    validation = DataValidation(type="list", formula1='"同意,病徵不符,方向待修正,證據不足,需討論"', allow_blank=True)
    sheet.add_data_validation(validation)
    validation.add(f"K2:K{max(2,sheet.max_row)}")
    guide = book.create_sheet("使用說明")
    guide.column_dimensions["A"].width = 115
    for line in ["合成資料覆核，請依原始列號查閱 data/fake/fake_reports.xlsx 的 reports 工作表及 REPORT 全文。",
                 "引文起點從 0 起算，終點不含。比對組相同表示同病徵、引文忽略大小寫及句尾句點後相同。",
                 "P0 優先檢查交叉引用、方向及不確定用語。P1 比對同組上下文或核對泛稱正常的引文。",
                 "排序僅供討論，未列入的候選仍待審。請填寫醫師意見及備註，另存副本，不會自動回寫。"]:
        guide.append([line])
    book.save(path)


def run(run_id):
    root, data, items = load_candidates(run_id)
    rows = prioritize(data, items)
    summary = dict(source=run_id, count=len(rows), priorities=Counter(r["priority"] for r in rows),
                   signals=Counter(r["signal"] for r in rows),
                   flags=Counter(flag for r in rows for flag in r["flags"]))
    dest = root / "consistency-j"
    version = 1
    while dest.exists():
        version += 1
        dest = root / f"consistency-j-{version}"
    dest.mkdir()
    print(dest)
    path = dest / "priority.xlsx"
    workbook(path, rows)
    (dest / "review.json").write_text(json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=2)+"\n")
    print(summary)
    print([(r["excel_row"],r["finding"],r["flags"]) for r in rows if r["priority"]=="P0"])


if __name__ == "__main__":
    run(sys.argv[1])
