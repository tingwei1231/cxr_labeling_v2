"""Local-only development review queue. Does not open holdout shards."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sys

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation
import pyarrow.parquet as pq

from cxr_exam_scope import assess
from storage import Store, hash_file
from validation_report import sheet

REASONS = {"OTHER_SITE_CUE": "疑似其他部位檢查", "MULTI_SITE": "胸部與其他部位並列",
           "MIX_UNRESOLVED": "Mix，部位待確認", "UNKNOWN_VIEW": "投照類型不明"}
SITES = dict(shoulder="肩部", clavicle="鎖骨", scapula="肩胛骨", upper_limb="上肢", spine="脊椎",
             ribs="肋骨或胸骨", abdomen="腹部或骨盆", other="其他部位")


def queue(root, summary):
    role = summary["roles"]["development"]
    path = root / "inputs/scope.parquet"
    if hash_file(path) != role["metadata_hash"]:
        raise ValueError("METADATA_DRIFT")
    store = Store(root)
    with closing(store.connect()) as db:
        manifest = json.loads(db.execute("SELECT manifest FROM datasets WHERE id=?",
                                         (role["dataset_id"],)).fetchone()[0])
    if manifest["role"] != "development" or manifest["accepted"] != role["count"]:
        raise ValueError("WRONG_ROLE_OR_COUNT")
    keys = {}
    for chunk in pq.ParquetFile(path).iter_batches(batch_size=8192):
        for item in chunk.to_pylist():
            if item["review"]:
                keys[item["source_key"]] = item
    result = []
    for shard in manifest["shards"]:
        source = store.checked_path(shard)
        if not source.resolve().is_relative_to((root / "inputs").resolve()):
            raise ValueError("WRONG_SHARD")
        for chunk in pq.ParquetFile(source).iter_batches(columns=["source_key", "text"]):
            for row in chunk.to_pylist():
                key = row["source_key"]
                item = keys.pop(key, None)
                if item is None:
                    continue
                text = row["text"]
                if dict(source_key=key, view=item["view"], **assess(item["view"], text)) != item:
                    raise ValueError("SCOPE_DRIFT")
                reason = item["reason"]
                result.append((list(REASONS).index(reason), int(key), item["view"], REASONS[reason],
                               "、".join(SITES[s] for s in item["sites"].split("|") if s), text))
    expected = sum(n for counts in role["scope"].values() for k, n in counts.items() if k != "NO_FLAG")
    if keys or len(result) != expected:
        raise ValueError("QUEUE_COUNT")
    return sorted(result)


def export(root):
    summary = json.loads((root / "split.json").read_text())
    rows = queue(root, summary)
    return write_queue(root / "development-review.xlsx", rows, REASONS.values(),
                       "僅開發集。所有 Mix 列入，其他投照若有非胸部部位線索亦列入。")


def write_queue(target, rows, reasons, description):
    book = Workbook()
    page = book.active
    page.title = "開發集覆核"
    page.freeze_panes = "D2"
    page.append(["原 Excel 列", "View", "送審原因", "部位線索", "人工判定", "備註", "原始報告（限院內）"])
    for cell, width in zip(page[1], (15, 23, 27, 23, 24, 30, 100)):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="165867")
        page.column_dimensions[cell.column_letter].width = width
    wrap = Alignment(wrap_text=True, vertical="top")
    for line, (_, i, view, reason, sites, text) in enumerate(rows, 2):
        page.append([i, view, reason, sites, None, None, text])
        for col in (2, 7):
            page.cell(line, col).data_type = "s"
        page.cell(line, 7).alignment = wrap
        page.row_dimensions[line].height = 84
    page.auto_filter.ref = page.dimensions
    choice = DataValidation(type="list", formula1='"胸部為主,多部位含胸部,其他部位為主,資訊不足"', allow_blank=True)
    choice.showErrorMessage = True
    page.add_data_validation(choice)
    if rows:
        choice.add(f"E2:E{len(rows)+1}")
    counts = Counter(r[3] for r in rows)
    sheet(book, "說明", ["項目", "開發集檢查部位覆核"], [30, 94], [
        ["範圍", description],
        ["用途", "檢查部位與病徵分開判斷。看見肺部或描述肺部不代表專門胸片。"],
        ["操作", "依檢查名稱及投照方式確認主部位，無法確定時選資訊不足。必要時由院內人員查驗原始影像。"],
        ["保存", "限院內使用。請將人工結果另存新檔，未自動回寫標籤、排除病例或啟用預留集。"],
        ["總計", len(rows)], *[[name, counts[name]] for name in reasons]])
    book.active = 1
    with target.open("xb") as out:
        book.save(out)
    check = load_workbook(target, read_only=True)
    try:
        if check.worksheets[0].max_row != len(rows)+1:
            raise ValueError("EXPORT_COUNT")
        for actual, expected in zip(check.worksheets[0].iter_rows(min_row=2, values_only=True), rows, strict=True):
            if actual[0] != expected[1] or actual[6] != expected[-1]:
                raise ValueError("EXPORT_DRIFT")
    finally:
        check.close()
    return len(rows)


if __name__ == "__main__":
    print(export(Path(sys.argv[1])))
