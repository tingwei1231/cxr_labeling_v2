"""Hospital-only physician workbook. Keep the key outside the distribution folder."""
from collections import Counter
import json
from multiprocessing import get_context
from pathlib import Path
from secrets import SystemRandom
import sys
from tempfile import mkdtemp
from textwrap import wrap

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

import borderline_contrast as bc
from borderline_contrast import ba, hash_file, normalized_hash, projection
from cxr_review_sample import save

QUOTA = {"joint":9, "AP":6, "PA":6}
OPTIONS = '"1,0,Needs Review"'


def select_pair(answers):
    eligible = [(i,r) for i,r in answers if ba.form(r["report"]) == ba.EXACT]
    (target,) = [r for _,r in eligible if r[bc.KEY] == 0]
    pairs = [(i,r) for i,r in eligible if projection(r["view"]) == projection(target["view"])
             and bc.profile(r) == bc.profile(target)]
    if len(pairs) != 3:
        raise ValueError("PAIR_DRIFT")
    return pairs


def sample(row):
    result = bc.inspect(row)
    if result is None or not result[1]:
        return None
    meta, text = row
    group = projection(meta["view"])
    if {"view_AP","located_consolidation","explicit_effusion"} <= result[2]:
        group = "joint"
    return result[0], group, meta["source_key"], meta["view"], text


def choose(root, answers, records, expected):
    known = {normalized_hash(r["report"]) for _,r in answers}
    raw = {i:rec["raw"] for (i,_),rec in zip(answers,records,strict=True)}
    chosen = [(r["view"],r["report"],dict(group="paired",line=i,
               original=r[bc.KEY],prediction=raw[i][bc.KEY])) for i,r in select_pair(answers)]
    pools = {g:{} for g in QUOTA}
    count = joint = 0
    with get_context("spawn").Pool(8) as pool:
        for item in pool.imap(sample, ba.ua.development(root), chunksize=256):
            if item is None or item[0] in known:
                continue
            digest, group, key, view, text = item
            count += 1
            joint += group == "joint"
            pools[group].setdefault(digest, (view,text,dict(group=group,source_key=key)))
    if (count,joint,len(pools["joint"])) != (expected["reports"],expected["joint"],expected["unique_joint"]):
        raise ValueError("INVENTORY_DRIFT")
    rng = SystemRandom()
    used = set(known)
    for group,n in QUOTA.items():
        for digest in rng.sample(sorted(pools[group].keys()-used),n):
            chosen.append(pools[group][digest])
            used.add(digest)
    if len({normalized_hash(t) for _,t,_ in chosen}) != len(chosen):
        raise ValueError("DUPLICATE")
    rng.shuffle(chosen)
    return chosen


def style(sheet, widths):
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 85
    for j,width in enumerate(widths,1):
        sheet.column_dimensions[get_column_letter(j)].width = width
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = "1:1"
    sheet.row_dimensions[1].height = 32
    for cell in sheet[1]:
        cell.font = Font(name="Microsoft JhengHei",bold=True,color="FFFFFF",size=11)
        cell.fill = PatternFill("solid",fgColor="154563")
        cell.alignment = Alignment(vertical="center",horizontal="center")


def put(ws, i, j, value, edit=False):
    c = ws.cell(i,j,value)
    if isinstance(value,str):
        c.data_type = "s"
    c.fill = PatternFill("solid",fgColor="FFF1BF" if edit else ("E9F3F6" if i%2==0 else "F7FAFC"))
    c.font = Font(name="Microsoft JhengHei",size=11,color="153B51")
    c.alignment = Alignment(vertical="center",wrap_text=True)


def choices(ws, cells):
    dv = DataValidation(type="list",formula1=OPTIONS,allow_blank=True,showErrorMessage=True)
    dv.errorTitle = "請使用下拉選單"
    dv.error = "請選 1、0 或 Needs Review。"
    ws.add_data_validation(dv)
    dv.add(cells)


def workbook(rows, path):
    book = Workbook()
    ws = book.active
    ws.title = "Blind Review"
    ws.append(["Case","View","Report","Cardiomegaly","判讀依據或需補充的資訊"])
    style(ws,[11,21,84,21,36])
    ws.freeze_panes = "B2"
    for i,(view,text,_) in enumerate(rows,2):
        for j,val in enumerate((f"B{i-1:03}",view,text,None,None),1):
            put(ws,i,j,val,j>=4)
        lines = sum(max(1,len(wrap(s,54))) for s in text.splitlines())
        if lines > 20:
            ws.cell(i,3).font = Font(name="Microsoft JhengHei",size=max(8, min(10, 270//lines)),color="153B51")
        ws.row_dimensions[i].height = min(405,max(88,20*(lines+1)))
    choices(ws,f"D2:D{len(rows)+1}")
    guide = book.create_sheet("Instructions")
    guide.append(["步驟","操作說明"])
    style(guide,[27,92])
    notes = [
        ("01  獨立判讀","請先完成 Blind Review 的每一列，再填下方通則。僅依所列 View 和 Report 判讀 Cardiomegaly。"),
        ("02  黃色欄位","1 = Positive，0 = Negative，Needs Review = 無法確定。空白表示尚未填答。請簡述判讀依據，尤其是 Needs Review 或例外情況。"),
        ("03  院內另存","限院內使用。請另存副本，保留 Case、View、Report 原文與順序。請勿填入病患識別資訊。"),
        ("04  完成逐例後填答","若 Report 僅以 Borderline Cardiomegaly 描述心臟大小，一般應如何標註 Cardiomegaly？"),
        ("一般標註",None),("例外條件","哪些情況會改變上述標註？如需額外資訊，請註明。"),("說明",None)]
    for i,(name,note) in enumerate(notes,2):
        put(guide,i,1,name)
        put(guide,i,2,note,note is None)
        guide.row_dimensions[i].height = 90 if i==8 else 55
    choices(guide,"B6")
    book.save(path)


def verify(path, rows):
    book = load_workbook(path)
    if book.sheetnames != ["Blind Review","Instructions"] or book.defined_names:
        raise ValueError("EXTRA_CONTENT")
    for sheet in book:
        rules = sheet.data_validations.dataValidation
        if (sheet.sheet_state != "visible" or len(rules)!=1 or rules[0].formula1 != OPTIONS
                or any(c.data_type=="f" or c.comment or c.hyperlink for row in sheet for c in row)):
            raise ValueError("WORKBOOK_DRIFT")
    ws = book.worksheets[0]
    expected = [(f"B{i:03}",v,t,None,None) for i,(v,t,_) in enumerate(rows,1)]
    if (list(ws.values)[1:] != expected or book.worksheets[1]["B6"].value is not None
            or book.worksheets[1]["B8"].value is not None):
        raise ValueError("CONTENT_DRIFT")


def run(routing, prior, contrast):
    root = routing.parent
    if any(p.resolve().parent != root.resolve() for p in (prior,contrast)):
        raise ValueError("SPLIT_DRIFT")
    source = contrast/"summary.json"
    previous = json.loads(source.read_text())
    audit = json.loads((prior/"summary.json").read_text())
    answers, records, _, sources = ba.load(routing)
    if (previous["source"] != hash_file(prior/"summary.json") or sources != audit["sources"]
            or previous["script"] != hash_file(Path(bc.__file__))
            or audit["script"] != hash_file(Path(ba.__file__))
            or bc.paired(answers,records) != previous["contrasts"]):
        raise ValueError("CONTRAST_DRIFT")
    rows = choose(root,answers,records,previous["development"]["outside_reference"])
    out = Path(mkdtemp(prefix="borderline-blind-",dir=root))
    (out/"internal").mkdir(mode=0o700)
    (out/"physician").mkdir(mode=0o700)
    path = out/"physician"/"Cardiomegaly-Blind-Review.xlsx"
    workbook(rows,path)
    verify(path,rows)
    key = {f"B{i:03}":dict(meta,digest=normalized_hash(t)) for i,(_,t,meta) in enumerate(rows,1)}
    save(out/"internal"/"key.json",key)
    save(out/"internal"/"manifest.json",dict(source=hash_file(source),workbook=hash_file(path),
         key=hash_file(out/"internal"/"key.json"),groups=Counter(r["group"] for r in key.values())))
    return path


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
