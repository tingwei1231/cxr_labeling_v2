"""Generate a new, local physician review workbook using only synthetic reports."""
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from cxr_benchmark import ROOT, reports
from cxr_trial import DEVICES, LEXICON, VOCAB, parse_statement, statements, trial


def sheet(book, name, headers, widths, editable=0):
    ws = book.create_sheet(name)
    ws.append(headers)
    ws.freeze_panes = "C2"
    ws.sheet_view.showGridLines = False
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    if editable:
        choices = DataValidation(type="list", formula1='"接受,改名,改歸類,限條件,排除,新增,待討論"',
                                 showErrorMessage=True)
        ws.add_data_validation(choices)
        col = get_column_letter(editable)
        choices.add(f"{col}2:{col}10000")
    return ws


def generate(path):
    data = reports()
    book = Workbook()
    book.remove(book.active)
    info = sheet(book, "閱讀說明", ["CXR 詞彙審核 v3", "填寫方式與範圍"], [27, 100])
    for row in [
        ("目的", f"以 {len(data)} 份合成報告檢查 15 項病徵與整體正常描述的詞彙涵蓋。全部待醫師確認。"),
        ("一｜詞彙審核", "請在黃色欄選擇意見，必要時填修訂詞、正確病徵及適用條件。未出現的詞仍可審核。"),
        ("二｜原文索引", "按詞號篩選所有出現該詞的合成報告。來源列對應 fake_reports.xlsx 的 reports 工作表。"),
        ("三｜漏詞檢查", "逐句查看未被完整句型處理的內容，包含沒有候選詞或僅局部命中的句子。裝置白名單句另標。"),
        ("計數", "同一報告可出現多詞。報告數按來源列去重。規則定案數按該列該病徵計，可能由其他句子決定。"),
        ("注意", "命中含否定、病史及不確定敘述。間接描述、疑似錯字、縮寫線索不自動視為同義詞。"),
        ("新增建議", "可在詞彙審核表末端空行補詞。請另存審核版，記錄審核人和日期。意見不會自動發布到規則引擎。"),
        ("審核人／日期", "")]:
        info.append(row)
    review = sheet(book, "詞彙審核", ["詞號","病徵 ID","英文詞彙","來源類型","報告數","規則定案數","合成原文首例",
                                        "審核意見","建議詞或病徵","適用條件／排除情境"],
                   [12,24,34,16,12,15,70,16,29,42], 8)
    index = sheet(book, "原文索引", ["詞號","病徵 ID","詞彙","來源列","報告層級判定","合成報告全文"],
                  [12,24,32,12,24,105])
    missing = sheet(book, "漏詞檢查", ["首例列號","候選病徵","待檢查片段","報告數","審核意見","建議詞彙／病徵","補充說明"],
                    [14,32,80,12,16,32,42], 5)
    decisions = [trial(text) for text in data]
    for i, (key, kind, word, pattern) in enumerate(VOCAB, 1):
        tag = f"T{i:03d}"
        matches = [j for j, text in enumerate(data) if pattern.search(text)]
        resolved = 0
        for j in matches:
            d = decisions[j][key]
            resolved += int(bool(d["label"]))
            index.append([tag,key,word,j+2,d["label"] or d["decision_status"],data[j]])
        review.append([tag,key,word,kind,len(matches),resolved,data[matches[0]] if matches else "本批未出現"])
    for _ in range(20):
        review.append([""] * 10)
    unmatched = defaultdict(set)
    for j, text in enumerate(data, 2):
        for raw, _ in statements(text):
            if not parse_statement(raw.lower()):
                unmatched[raw].add(j)
    for raw, ids in sorted(unmatched.items(), key=lambda item: -len(item[1])):
        hits = sorted({key for key, _, _, pat in VOCAB if pat.search(raw)})
        kind = "裝置句" if raw.lower() in DEVICES else ", ".join(hits) or "未命中"
        missing.append([min(ids),kind,raw,len(ids)])
    for ws in book:
        if ws != info:
            ws.auto_filter.ref = ws.dimensions
        editable = {review:8, missing:5}.get(ws, 99)
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.print_title_rows = "1:1"
        for i, row in enumerate(ws.rows, 1):
            ws.row_dimensions[i].height = 31 if i == 1 else 65
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
                c.alignment = Alignment(vertical="center", wrap_text=True)
                c.font = Font(name="Calibri", size=11, bold=i == 1, color="FFFFFF" if i == 1 else "193549")
                color = "174E63" if i == 1 else "FFF2BF" if c.column >= editable else "EAF4F6" if i%2 == 0 else "FFFFFF"
                c.fill = PatternFill("solid", fgColor=color)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        book.save(output)
    print(path, len(LEXICON), len(VOCAB), index.max_row-1, len(unmatched))


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "work/cxr-review/CXR-v3.xlsx")
    generate(parser.parse_args().output)
