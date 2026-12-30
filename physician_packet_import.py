"""Validate the whole physician workbook before releasing any paired results."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from openpyxl import load_workbook

import borderline_import as bi
from physician_packet import BL, BLIND, FILE, SCOPE, SEM, TOPICS, hash_file, save


def parse(template, book, specs):
    if book.sheetnames != template.sheetnames or set(specs)!=set(template.sheetnames[1:]):
        raise ValueError("SHEET_DRIFT")
    missing, result = [], {}
    for ws in book:
        original = template[ws.title]
        fields = specs.get(ws.title,{}).get("fields",{})
        if ws.sheet_state!="visible":
            raise ValueError("HIDDEN_SHEET")
        for row in ws.iter_rows():
            for c in row:
                if c.data_type in ("f","e"):
                    raise ValueError("FORMULA_OR_ERROR "+ws.title+"!"+c.coordinate)
                if c.value is not None and (c.row>original.max_row or c.column>original.max_column):
                    raise ValueError("EXTRA_CONTENT "+ws.title)
        for row in original:
            for c in row:
                if c.coordinate not in fields and ws[c.coordinate].value!=c.value:
                    raise ValueError("CONTENT_DRIFT "+ws.title+"!"+c.coordinate)
        if not fields:
            continue
        result[ws.title]={}
        for coord,field in fields.items():
            cell = ws[coord]
            options = field["options"]
            value = cell.value
            label = ws.title+"!"+coord
            if value is None or isinstance(value,str) and not value.strip():
                if field["required"]:
                    missing.append(label)
                value=None
            elif options == ["1","0",bi.REVIEW]:
                value=bi.decision(cell)
            elif not isinstance(value,str) or options and value not in options:
                raise ValueError("INVALID_RESPONSE "+label)
            result[ws.title][coord]=value
    return result,missing


def convert(book, values):
    cases={}
    for i in range(3,book[BL].max_row+1):
        cases[book[BL].cell(i,1).value]=dict(answer=values[BL][f"D{i}"],note=values[BL][f"E{i}"])
    general=values["Cardiomegaly"]
    form=dict(cases=cases,general=general["D3"],exceptions=general["D4"])
    tasks={}
    for name in (SCOPE,*SEM):
        cols = ("scope","review","note") if name==SCOPE else ("atelectasis","pleural_thickening","no_abnormalities","note")
        letters = "DEF" if name==SCOPE else "CDEF"
        tasks[name]=[dict(source_row=book[name].cell(i,1).value,
                          **{key:values[name][f"{col}{i}"] for key,col in zip(cols,letters,strict=True)})
                     for i in range(3,book[name].max_row+1)]
    questions={name:values[name]["D4" if name=="Cardiomegaly" else "D3"] for name,_,_ in TOPICS}
    return form,dict(tasks=tasks,questions=questions)


def run(folder, response):
    private=folder/"internal"
    path=folder/"physician"/FILE
    manifest=json.loads((private/"manifest.json").read_text())
    if hash_file(path)!=manifest["workbook"]:
        raise ValueError("TEMPLATE_DRIFT")
    data=response.read_bytes()
    book=load_workbook(BytesIO(data))
    parsed,missing=parse(load_workbook(path),book,manifest["specs"])
    if missing:
        return dict(status="INCOMPLETE",missing=missing)
    form,details=convert(book,parsed)
    template=BLIND/"physician"/"Cardiomegaly-Blind-Review.xlsx"
    key=BLIND/"internal/key.json"
    old=json.loads((BLIND/"internal/manifest.json").read_text())
    if (hash_file(key)!=old["key"] or hash_file(template)!=old["workbook"]
            or old["workbook"]!=manifest["sources"][template.name]):
        raise ValueError("BLIND_SOURCE_DRIFT")
    original=list(load_workbook(template).active.values)[1:]
    if [r[:3] for r in original]!=[r[:3] for r in list(book[BL].values)[2:]]:
        raise ValueError("BLIND_CASE_DRIFT")
    analysis=bi.analyze(form,json.loads(key.read_text()))
    out=Path(mkdtemp(prefix="response-",dir=private))
    (out/"response.xlsx").write_bytes(data)
    save(out/"analysis.json",dict(cardiomegaly=analysis,**details))
    bi.export(analysis,out/"Cardiomegaly-Comparison.xlsx")
    save(out/"manifest.json",dict(batch=hash_file(private/"manifest.json"),
        response=hashlib.sha256(data).hexdigest(),analysis=hash_file(out/"analysis.json"),
        comparison=hash_file(out/"Cardiomegaly-Comparison.xlsx")))
    return dict(status="COMPLETE",folder=str(out))


if __name__=="__main__":
    result=run(*map(Path,sys.argv[1:]))
    print(json.dumps(result,ensure_ascii=False))
    sys.exit(0 if result["status"]=="COMPLETE" else 2)
