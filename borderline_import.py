"""Hospital-only blinded response import. Incomplete forms never unlock comparisons."""
from collections import Counter
from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from borderline_blind import QUOTA, normalized_hash, save, style
from storage import hash_file

REVIEW = "Needs Review"
GROUPS = {"paired": 3, **QUOTA}
OPTIONS = (1, 0, REVIEW)


def decision(cell):
    v = cell.value
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if type(v) in (int, float) and v in (0, 1):
        return int(v)
    if isinstance(v, str) and v.strip() in ("0", "1", REVIEW):
        return REVIEW if v.strip() == REVIEW else int(v.strip())
    raise ValueError("INVALID_DECISION " + cell.coordinate)


def note(cell):
    if cell.value is not None and not isinstance(cell.value, str):
        raise ValueError("INVALID_NOTE " + cell.coordinate)
    return cell.value


def read_form(template, filled, key):
    if filled.sheetnames != template.sheetnames:
        raise ValueError("SHEET_DRIFT")
    n = len(key)
    for actual, expected in zip(filled, template, strict=True):
        if actual.sheet_state != "visible":
            raise ValueError("HIDDEN_SHEET")
        for row in actual.iter_rows():
            for cell in row:
                if cell.data_type in ("f","e"):
                    raise ValueError("FORMULA_OR_ERROR " + cell.coordinate)
                if cell.value is not None and (cell.row > expected.max_row or cell.column > expected.max_column):
                    raise ValueError("EXTRA_CONTENT " + cell.coordinate)
        for row in expected:
            for cell in row:
                editable = (actual.title == "Blind Review" and 2 <= cell.row <= n+1 and cell.column in (4,5)
                            or actual.title == "Instructions" and cell.coordinate in ("B6","B8"))
                if not editable and actual[cell.coordinate].value != cell.value:
                    raise ValueError("CONTENT_DRIFT " + cell.coordinate)
    ws, guide = filled.worksheets
    cases = {}
    for i in range(2,n+2):
        case = ws.cell(i,1).value
        if (case not in key or case in cases or
                normalized_hash(ws.cell(i,3).value) != key[case]["digest"]):
            raise ValueError("CASE_DRIFT")
        cases[case] = dict(answer=decision(ws.cell(i,4)), note=note(ws.cell(i,5)))
    return dict(cases=cases, general=decision(guide["B6"]), exceptions=note(guide["B8"]))


def compare(value, baseline):
    if baseline is None:
        return "N/A"
    if REVIEW in (value, baseline):
        return REVIEW
    return "Match" if value == baseline else "Different"


def analyze(form, key):
    missing = [k for k,v in form["cases"].items() if v["answer"] is None]
    if form["general"] is None:
        missing.append("Instructions!B6")
    if missing:
        return dict(status="INCOMPLETE", missing=missing)
    rows = []
    for case, response in form["cases"].items():
        meta = key[case]
        value = response["answer"]
        r = dict(case=case, group=meta["group"], **response)
        for field in ("original","prediction","general"):
            baseline = form["general"] if field=="general" else meta.get(field)
            r[field] = baseline
            r[field+"_comparison"] = compare(value,baseline)
        rows.append(r)
    groups = {}
    for group in ("all", *GROUPS):
        subset = [r for r in rows if group=="all" or r["group"]==group]
        groups[group] = {str(v):sum(r["answer"]==v for r in subset) for v in OPTIONS}
    agreement = {}
    for field in ("original","prediction","general"):
        counts = Counter(r[field+"_comparison"] for r in rows)
        denominator = counts["Match"]+counts["Different"]
        agreement[field] = dict(counts=counts, binary_n=denominator,
                                rate=counts["Match"]/denominator if denominator else None)
    return dict(status="COMPLETE", rows=rows, groups=groups, agreement=agreement,
                general=form["general"], exceptions=form["exceptions"])


def table(book, title, headers, widths, rows):
    ws = book.create_sheet(title)
    ws.append(headers)
    style(ws,widths)
    ws.freeze_panes = "B2"
    for i,row in enumerate(rows,2):
        ws.row_dimensions[i].height = 54
        for j,value in enumerate(row,1):
            c = ws.cell(i,j,value)
            if isinstance(value,str):
                c.data_type = "s"
            color = ("FFE2CD" if value=="Different" else "FFF1BF" if value==REVIEW
                     else "E8F3F6" if i%2==0 else "F5F8FA")
            c.fill = PatternFill("solid",fgColor=color)
            c.font = Font(name="Microsoft JhengHei",size=11,color="153B51")
            c.alignment = Alignment(vertical="center",wrap_text=True)
    return ws


def export(result, path):
    book = Workbook()
    book.remove(book.active)
    table(book,"Distribution",["Group","1","0",REVIEW],[25,18,18,22],
          [[group, *[values[str(v)] for v in OPTIONS]] for group,values in result["groups"].items()])
    rows = []
    for field, data in result["agreement"].items():
        rows.append([field, *[data["counts"][k] for k in ("Match","Different",REVIEW,"N/A")],
                     data["binary_n"], data["rate"] if data["rate"] is not None else "N/A"])
    sheet = table(book,"Agreement",["Reference","Match","Different",REVIEW,"N/A","Binary N","Agreement"],
                  [22,15,15,20,12,14,18],rows)
    for cell in sheet["G"][1:]:
        cell.number_format = "0.0%"
    fields = ("case","group","answer","original","original_comparison","prediction",
              "prediction_comparison","general_comparison","note")
    table(book,"Case Comparison",["Case","Group","Cardiomegaly","Original","vs Original","Prediction",
                                 "vs Prediction","vs General","醫師說明"],
          [11,13,18,13,17,14,18,17,44],[[r[k] for k in fields] for r in result["rows"]])
    table(book,"Interpretation",["項目","內容"],[27,86],[
        ["General",result["general"]],["例外條件",result["exceptions"]],
        ["Binary N","只計雙方均為 0 或 1。Needs Review 與 N/A 分列，均不進入一致率分母。"],
        ["Original / Prediction","僅 paired 有原始標註及模型預測。其餘案例無對照，不推估模型準確率。"],
        ["General","逐例與通則不同可代表例外，請核對醫師說明。"]])
    book.save(path)
    check = load_workbook(path)
    if (check["Case Comparison"].max_row != len(result["rows"])+1 or
            any(c.data_type=="f" for ws in check for row in ws for c in row)):
        raise ValueError("OUTPUT_DRIFT")


def run(folder, response):
    private = folder/"internal"
    template = folder/"physician"/"Cardiomegaly-Blind-Review.xlsx"
    manifest = json.loads((private/"manifest.json").read_text())
    mapping = private/"key.json"
    if hash_file(template)!=manifest["workbook"] or hash_file(mapping)!=manifest["key"]:
        raise ValueError("SOURCE_DRIFT")
    key = json.loads(mapping.read_text())
    if (Counter(r["group"] for r in key.values()) != GROUPS or manifest["groups"] != GROUPS
            or any((k in r) != (r["group"]=="paired") for r in key.values()
                   for k in ("original","prediction"))):
        raise ValueError("KEY_DRIFT")
    data = response.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    form = read_form(load_workbook(template),load_workbook(BytesIO(data)),key)
    result = analyze(form,key)
    if result["status"]=="INCOMPLETE":
        return result
    out = Path(mkdtemp(prefix="response-",dir=private))
    (out/"response.xlsx").write_bytes(data)
    save(out/"analysis.json",result)
    export(result,out/"comparison.xlsx")
    save(out/"manifest.json",dict(batch=hash_file(private/"manifest.json"),response=digest,
        analysis=hash_file(out/"analysis.json"),comparison=hash_file(out/"comparison.xlsx")))
    return dict(status="COMPLETE",folder=str(out))


if __name__ == "__main__":
    outcome = run(*map(Path,sys.argv[1:]))
    print(json.dumps(outcome))
    sys.exit(0 if outcome["status"]=="COMPLETE" else 2)
