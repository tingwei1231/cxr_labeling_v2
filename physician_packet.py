"""Single local physician workbook. Never put the internal key in the export."""
import json
from pathlib import Path
from tempfile import mkdtemp
from textwrap import wrap

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink

from borderline_blind import put, style, save
from cxr_scope_impact import load
from cxr_semantic_review import signals
from storage import hash_file

ROOT = Path(__file__).resolve().parent / "work/cxr-real-gmsmrqbv"
BLIND = ROOT/"borderline-blind-i7v74ns5"
QUESTIONS = ROOT.parent/"physician/review-r0bhga4z/questions.xlsx"
FILE = "CXR-Physician-Review.xlsx"
INDEX = "填寫導覽"
BL = "Cardiomegaly - Blind"
SCOPE = "Exam Scope"
SEM = ("Atelectasis - Cases","Pleural Thickening - Cases","Combined - Cases")
BINARY = ["1","0","Needs Review"]
FINDING = ["Positive","Negative","Uncertain","Not Mentioned","Needs Review"]
TOPICS = [
    ("No Abnormalities", [26,45,49,58,66,76,81,90,94,77],
     "若其他 15 項均為 0，Other、Surgery、Device、Old Fracture 或 Degenerative Change 如何影響 No Abnormalities？請對照第 49 列。第 58、81 列涉及 Clavicle、Scapula，是否排除於 CXR 分類？"),
    ("Pleural Thickening",[73,77],
     "Apical Pleural Changes 何時可標 Pleural Thickening？請說明側別、Bilateral、Mild 及是否明寫 Thickening 的影響，並確認第 77 列的 No Abnormalities。"),
    ("Cardiomegaly",[28,61],
     "請在逐例盲判完成後，說明第 28 列 Borderline Cardiomegaly 與第 61 列 Not Enlarged 的 Cardiomegaly 判定及理由。若有例外，請列出所需資訊。"),
    ("Atelectasis",[3],
     "單有 Lung Shrinkage 是否足以標 Atelectasis？若同時有 Pneumothorax 或 Consolidation，還需要哪些描述？"),
    ("Pleural Effusion",[4,17,20,33],
     "Costophrenic Angle Blunting 或 Obliteration 能否單獨作為 Pleural Effusion 的依據？請說明適用條件與例外。"),
    ("Nipple Shadow",[36,48],
     "Nodular Density 被描述為 Nipple Shadow 時，何時排除 Nodule？若另有獨立 Nodule，如何分別判定？"),
    ("Coding",[],
     "0 是否同時代表 Not Mentioned 與 Negative？遇到 Uncertain 時，應如何編碼或轉送覆核？"),
    ("Uncertainty",[75],
     "請分別說明 suspect、c/w、r/o、unlikely、cannot be excluded、activity undetermined、may、maybe、possibly 的判定原則。第 75 列 suspect pneumonia 應如何標註？"),
    ("History vs Current",[],
     "h/o、history of 或 completed treatment 何時納入當次判定？對 Tuberculosis 等同時有當次描述的情形，如何區分病灶存在與 Activity？"),
    ("Mass and Nodule",[8],
     "只有 Mass 描述時，是否另標 Nodule？若 Report 的名稱與大小判準不一致，以何者為準？請說明例外。"),
]


SUMMARY = {
    "No Abnormalities": "Other、Surgery、Device、Old Fracture 與檢查部位",
    "Pleural Thickening": "Apical Pleural Changes、側別與程度",
    "Cardiomegaly": "Borderline Cardiomegaly 與 Not Enlarged 的通則及例外",
    "Atelectasis": "Lung Shrinkage 與 Atelectasis 的判定界線",
    "Pleural Effusion": "Costophrenic Angle Blunting 或 Obliteration",
    "Nipple Shadow": "區分 Nipple Shadow 與獨立 Nodule",
    "Coding": "Negative、Not Mentioned 與 Uncertain 的編碼",
    "Uncertainty": "suspect、r/o、cannot be excluded、may 等用語",
    "History vs Current": "History、Completed Treatment 與當次 Activity",
    "Mass and Nodule": "Mass 與 Nodule 的命名及大小判準",
}


def link(cell, target):
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{target}'!A1", display=str(cell.value))
    cell.font = Font(name="Microsoft JhengHei",color="096BA0",bold=True,underline="single",size=11)


def topic(text):
    found = signals(text)
    at = bool(found & {"lung","direct_at","other_shrink"})
    pt = bool(found & {"apical","direct_pt"})
    if not at and not pt:
        raise ValueError("UNCLASSIFIED")
    return SEM[2 if at and pt else 0 if at else 1]


def checked(path):
    if hash_file(path) != json.loads((path.parent/"summary.json").read_text())["sha256"][path.name]:
        raise ValueError("SOURCE_DRIFT")
    return list(load_workbook(path).active.values)[1:]


def sources():
    blank = BLIND/"physician/Cardiomegaly-Blind-Review.xlsx"
    manifest = json.loads((BLIND/"internal/manifest.json").read_text())
    if (hash_file(blank) != manifest["workbook"] or hash_file(BLIND/"internal/key.json")!=manifest["key"]
            or hash_file(QUESTIONS)!="b68c8719ab2916e22da91a71334233962d9b5458debf4939b12685225acc0cff"):
        raise ValueError("SOURCE_DRIFT")
    routing = ROOT/"scope-routing-iftj0w6i"
    answers = dict(load(routing)[0])
    scope = routing/"physician-review.xlsx"
    semantic = ROOT/"semantic-review-fjdaafw2/review.xlsx"
    cases = checked(semantic)
    if ([(s[0],s[-1]) for s in checked(scope)]!=[(i,t["report"]) for i,t in answers.items()]
            or len(set(s[0] for s in cases))!=51 or len(cases)!=51):
        raise ValueError("CASE_DRIFT")
    q = list(load_workbook(QUESTIONS).active.values)[1:]
    return (list(load_workbook(blank).active.values)[1:], answers, cases, q,
            {p.name:hash_file(p) for p in (blank,scope,semantic,QUESTIONS)})


def make(blind, answers, cases, questions):
    book = Workbook()
    index = book.active
    index.title = INDEX
    index.append(["CXR   /   醫師填寫導覽","工作表（點選前往）","填寫內容","必填格數"])
    style(index,[26,35,76,14])
    index.freeze_panes = "A4"
    for i,msg in enumerate((
        "請先完成 Cardiomegaly - Blind，再依序判讀其他頁。黃色必填，淺綠色選填。請保留 Case、View、Report 與列序。",
        "限院內另存一份 .xlsx 回傳。請勿填入病患識別資訊。每頁左上角可返回導覽。編號僅供當頁核對。"),2):
        index.merge_cells(start_row=i,start_column=1,end_row=i,end_column=4)
        put(index,i,1,msg)
        index.row_dimensions[i].height=36
    specs = {}
    def page(name,headers,widths,info,guide):
        s=book.create_sheet(name)
        s.append(["← 返回導覽",guide])
        s.merge_cells(start_row=1,start_column=2,end_row=1,end_column=len(headers))
        s.append(headers)
        style(s,widths)
        s.print_title_rows="1:2"
        s.row_dimensions[1].height=66
        s["A1"].alignment=Alignment(horizontal="center",vertical="center",wrap_text=True)
        s.row_dimensions[2].height=34
        s["B1"].alignment=Alignment(wrap_text=True,vertical="center")
        s["A1"].fill=PatternFill("solid",fgColor="D7EEF3")
        link(s["A1"],INDEX)
        for c in s[2]:
            c.font=Font(name="Microsoft JhengHei",bold=True,color="FFFFFF")
            c.fill=PatternFill("solid",fgColor="116C71")
            c.alignment=Alignment(vertical="center",wrap_text=True)
        s.freeze_panes="B3"
        s.sheet_view.zoomScale=80
        s.sheet_properties.tabColor="117C79" if len(specs)<5 else "4C6291"
        specs[name]=dict(info=info,fields={})
        return s

    def field(s,coord,options=None,required=True):
        cell=s[coord]
        put(s,cell.row,cell.column,None,True)
        if not required:
            cell.fill=PatternFill("solid",fgColor="DCF2E8")
        specs[s.title]["fields"][coord]=dict(options=options,required=required)
        if options:
            formula='"'+','.join(options)+'"'
            dv=next((d for d in s.data_validations.dataValidation if d.formula1==formula),None)
            if dv is None:
                dv=DataValidation(type="list",formula1=formula,allow_blank=True,showErrorMessage=True)
                dv.error="請使用下拉選單中的選項。"
                s.add_data_validation(dv)
            dv.add(coord)

    def report(s,i,values):
        for j,v in enumerate(values,1):
            put(s,i,j,v)
        lines=sum(max(1,len(wrap(t,55))) for t in values[-1].splitlines())
        s.row_dimensions[i].height=min(405,max(80,19*(lines+1)))
        if lines>20:
            s.cell(i,len(values)).font=Font(name="Microsoft JhengHei",size=max(8,min(10,270//lines)))

    s=page(BL,["Case","View","Report","Cardiomegaly","判讀依據或需補資訊"],[17,19,82,20,32],
           "01　先獨立判讀 24 份，請勿先看後續案例或通則。",
           "只依 View 和 Report 判讀 Cardiomegaly。1 = Positive，0 = Negative，無法確定請選 Needs Review。請勿參照其他頁。")
    for i,(case,view,text,*_) in enumerate(blind,3):
        report(s,i,(case,view,text))
        field(s,f"D{i}",BINARY)
        field(s,f"E{i}",required=False)
    s=page(SCOPE,["reports 列號","View","Report","Exam Scope","需再覆核","備註"],[17,19,78,16,18,23],
           "02　100 份。判定主要檢查部位，以及 CXR 分類前是否需再覆核。",
           "A = Chest　B = Chest with Additional Views　C = Other Site　D = Multiple Sites　E = Insufficient Information。請依 View 和 Report 獨立判斷。")
    for i,(line,t) in enumerate(answers.items(),3):
        report(s,i,(line,t["view"],t["report"]))
        field(s,f"D{i}",list("ABCDE"))
        field(s,f"E{i}",["Yes","No","Unable to Determine"])
        field(s,f"F{i}",required=False)
    for name in SEM:
        rows=[r for r in cases if topic(r[-1])==name]
        s=page(name,["來源列","Report","Atelectasis","Pleural Thickening","No Abnormalities","備註"],
               [17,80,19,20,20,23],f"03　{len(rows)} 份。每份各判讀 3 欄，跨主題案例只列一次。",
               "請分別判讀三欄。可選 Positive、Negative、Uncertain、Not Mentioned 或 Needs Review。工作表名稱僅供分類。")
        for i,(line,*rest) in enumerate(rows,3):
            report(s,i,(line,rest[-1]))
            for col in "CDE":
                field(s,f"{col}{i}",FINDING)
            field(s,f"F{i}",required=False)
    for (name,lines,prompt),old in zip(TOPICS,questions,strict=True):
        s=page(name,["項目 / 列號","關鍵詞 / View","問題與原始 Report","醫師回覆"],[18,26,75,44],
               "04　"+SUMMARY[name],
               "請在黃色欄位填寫原則與例外。下方 reports 列號對應 Exam Scope，原文供參考，不必重複逐列填答。")
        i=3
        if name=="Cardiomegaly":
            put(s,i,1,"通則")
            put(s,i,2,"Borderline Cardiomegaly")
            put(s,i,3,"若 Report 僅以 Borderline Cardiomegaly 描述心臟大小，一般應如何標註 Cardiomegaly？")
            field(s,"D3",BINARY)
            s.row_dimensions[i].height=70
            i+=1
        put(s,i,1,"判讀界線")
        put(s,i,2,name)
        put(s,i,3,prompt)
        field(s,f"D{i}")
        s.row_dimensions[i].height=130
        for previous in old[5:7]:
            if previous:
                i+=1
                put(s,i,1,"既有回覆")
                put(s,i,3,previous)
                s.row_dimensions[i].height=80
        for line in lines:
            i+=1
            report(s,i,(line,answers[line]["view"],answers[line]["report"]))
    for i,(name,spec) in enumerate(specs.items(),4):
        for j,v in enumerate((f"{i-3:02}",name,spec["info"],sum(d["required"] for d in spec["fields"].values())),1):
            put(index,i,j,v)
        index.row_dimensions[i].height=40
        link(index.cell(i,2),name)
    return book,specs


def generate():
    blind,answers,cases,questions,hashes=sources()
    book,specs=make(blind,answers,cases,questions)
    out=Path(mkdtemp(prefix="physician-packet-",dir=ROOT))
    (out/"internal").mkdir(mode=0o700)
    (out/"physician").mkdir(mode=0o700)
    path=out/"physician"/FILE
    book.save(path)
    check=load_workbook(path)
    if check.sheetnames!=book.sheetnames or any(list(s.values)!=list(check[s.title].values) for s in book):
        raise ValueError("ROUNDTRIP_DRIFT")
    save(out/"internal"/"manifest.json",dict(workbook=hash_file(path),sources=hashes,specs=specs))
    print(path)


if __name__=="__main__":
    generate()
