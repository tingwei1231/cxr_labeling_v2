"""Local, descriptive analysis of verified physician references. No worker writes."""
import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from tempfile import mkdtemp

import pyarrow.parquet as pq
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from storage import development_manifest
from physician import LABEL_MAP, SCHEMA, hash_file, read_cases

NORMAL = "no_abnormalities"
KEYS = tuple(k for k in json.loads(SCHEMA.read_text())["findings"] if k != "other")
DISEASES = tuple(k for k in KEYS if k != NORMAL)
ROOT = Path(__file__).resolve().parent


def verified():
    source, = (ROOT / "data/physician").glob("CXR*.xlsx")
    base = ROOT / "work/physician"
    fingerprint = hash_file(source)
    gold, = (base / "references").glob(f"*/{fingerprint}/gold.csv")
    cases = read_cases(source, KEYS)
    with closing(load_workbook(source, read_only=True)) as book:
        sheet = iter(book["reports"].values)
        col = [str(x).strip().lower() for x in next(sheet)].index("idcode")
        lines = {str(row[col]).strip(): n for n,row in enumerate(sheet,2) if row[col] is not None}
    records = {}
    with closing(sqlite3.connect((base / "state.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        manifest = development_manifest(db.execute("SELECT manifest FROM datasets WHERE id=?",
                                         (gold.parents[1].name,)).fetchone()[0])
    for shard in manifest["shards"]:
        file = base / shard["path"]
        if hash_file(file) != shard["hash"]:
            raise ValueError("Input hash mismatch")
        for rec in pq.read_table(file).to_pylist():
            key = rec["source_key"]
            if key in records or cases[key]["report"] != rec["text"]:
                raise ValueError("Source text/key mismatch")
            records[key] = rec["report_id"]
    if records.keys() != cases.keys() or len(set(records.values())) != len(cases) or lines.keys() != cases.keys():
        raise ValueError("Reference index mismatch")
    with gold.open() as handle:
        actual = Counter((r["report_id"], r["finding_id"], r["label"]) for r in csv.DictReader(handle))
    expected = Counter((records[k], f, LABEL_MAP[r[f]]) for k,r in cases.items() for f in KEYS)
    if actual != expected or hash_file(source) != fingerprint:
        raise ValueError("Gold or source changed")
    return [(lines[k], r) for k,r in cases.items()], fingerprint


def norm(text):
    return " ".join(text.casefold().split())


def features(text):
    t = norm(text)
    def has(pattern):
        return bool(re.search(r"\b(?:" + pattern + r")\b", t))
    terms = {
        "atelectasis": "atelectasis", "cardiomegaly": "cardiomegaly",
        "consolidation": "consolidation", "edema": "edema", "effusion": "pleural effusions?",
        "emphysema": "emphysema|emphysematous", "fibrosis": "fibrosis|fibrotic", "hernia": "hernia",
        "infiltration": "infiltrations?", "mass": "mass|masses", "nodule": "nodules?|nodular",
        "pleural_thickening": "pleural thickening", "pneumonia": "pneumonia|pneumonic",
        "pneumothorax": "pneumothorax", "tuberculosis": "tb|tuberculosis",
        NORMAL: "no definite active lung lesion",
    }
    basic = {k:has(p) for k,p in terms.items()}
    extra = dict(angle=has(r"obliteration of [^.;]{0,55}costophrenic angles?"),
                 nipple=has("nipple"), borderline=has("borderline cardiomegaly"),
                 normal=has("(?:normal|unremarkable) heart size"), not_large=has("not enlarged"),
                 apical=has("apical pleural changes?"), suspect=has("suspect"))
    return basic, extra


def analyze(cases):
    groups = defaultdict(set)
    counts = {k:Counter() for k in KEYS}
    examples = defaultdict(list)
    misses = []
    markers = Counter()
    for line, row in cases:
        t = norm(row["report"])
        groups[t].add(tuple(row[k] for k in KEYS))
        b,x = features(t)
        combined = dict(b, effusion=b["effusion"] or x["angle"],
                        nodule=b["nodule"] and not x["nipple"])
        for k in KEYS:
            y = row[k]
            counts[k][y] += 1
            if combined[k]:
                counts[k]["hit"] += 1
                counts[k]["hit1"] += int(y == 1)
            if (combined[k] and y != 1) or (not combined[k] and y == 1):
                misses.append([line,k,int(combined[k]),y])
        def add(k, name, hit):
            if hit:
                examples[k,name].append((line,t,row[k]))
        for k in DISEASES:
            add(k,"目標詞命中（含詞形）", b[k])
        add("effusion","肋膈角消失，未寫 pleural effusion", x["angle"] and not b["effusion"])
        add("cardiomegaly","cardiomegaly，不含 borderline", b["cardiomegaly"] and not x["borderline"])
        add("cardiomegaly","borderline cardiomegaly",x["borderline"])
        add("cardiomegaly","not enlarged",x["not_large"])
        add("cardiomegaly","normal 或 unremarkable heart size",x["normal"])
        add("nodule","結節詞，未見 nipple",b["nodule"] and not x["nipple"])
        add("nodule","結節詞與 nipple 共現",b["nodule"] and x["nipple"])
        add("mass","有結節詞，無 mass 詞",b["nodule"] and not b["mass"])
        add("pneumonia","浸潤或實變詞，無肺炎詞",(b["infiltration"] or b["consolidation"]) and not b["pneumonia"])
        add("pneumonia","suspect 與肺炎詞共現",x["suspect"] and b["pneumonia"])
        add("pleural_thickening","apical pleural change(s)", x["apical"])
        add(NORMAL,"no definite active lung lesion",b[NORMAL])
        zero = all(row[k]==0 for k in DISEASES)
        add(NORMAL,"另 15 項全 0",zero)
        add(NORMAL,"另 15 項全 0 且 Other 有值",zero and row["other"] is not None)
        add(NORMAL,"另 15 項全 0 且 Other 空白",zero and row["other"] is None)
        add(NORMAL,"至少一項病徵為 1",any(row[k]==1 for k in DISEASES))
        for marker in ("c/w","r/o","possible","unlikely","cannot be excluded","activity undetermined",
                       "suggestive","suspect","history of","h/o","completed treatment","tb","tuberculosis"):
            markers[marker] += int(bool(re.search(r"\b"+marker+r"\b",t)))
    rules = []
    for (k,name), events in examples.items():
        labels = Counter(y for _,_,y in events)
        distinct = len({t for _,t,_ in events})
        state = "有分歧" if len(labels)>1 else ("少例" if distinct<5 else "本批一致")
        refs = ", ".join(str(i) for i,_,y in events if labels[y]*2<=len(events) or distinct<5)
        rules.append([k,name,len(events),distinct,labels[1],labels[0],labels[-1],state,refs])
    return dict(reports=len(cases), raw_unique=len({r["report"] for _,r in cases}), unique=len(groups),
                conflicts=sum(len(g)>1 for g in groups.values()), counts=counts, rules=rules,
                exceptions=sorted(misses), markers=markers)


def sheet(book, name, headers, widths, rows):
    ws = book.create_sheet(name)
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for j,width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(j)].width = width
    for row in ws:
        first = row[0].row == 1
        ws.row_dimensions[row[0].row].height = 30 if first else (82 if name=="醫師待確認" else 44)
        for cell in row:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.font = Font(name="Microsoft JhengHei", bold=first, color="FFFFFF" if first else "183342")
            cell.fill = PatternFill("solid", fgColor="155464" if first else
                                    ("E9F3F5" if cell.row%2==0 else "FFFFFF"))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def export(a, fingerprint, dest):
    # The questions refer to specific source rows. Never reuse them for another workbook.
    if not fingerprint.startswith("deafb465e32a") or a["reports"] != 100:
        raise ValueError("Review prompts require the verified 100-report source")
    book = Workbook()
    book.remove(book.active)
    questions = [
        ["01 編碼", "1,600 欄中 1 有 172 筆、0 有 1,428 筆，沒有 -1。", "0 是否合併未提及與明確陰性？未來遇到不確定用語時，是否允許獨立編碼？", "全批"],
        ["02 心臟大小", "borderline cardiomegaly 有 16/17 筆為 1，第 28 列為 0。not enlarged 有 43/44 筆為 0，第 61 列為 1。", "兩筆是否維持原標註？若維持，有何上下文或例外條件？", "28、61"],
        ["03 胸膜增厚", "兩份肺尖胸膜變化的標註不同。雙側為 1，輕微右側為 0。", "是否以部位、雙側、嚴重度或明寫 thickening 來區分？", "73、77"],
        ["04 無異常", "其他 15 項全 0、Other 空白共 6 份，只有第 49 列的無異常為 0。Other 有值的另 6 份均為 0。", "第 49 列是否因術後或舊骨折等描述而排除無異常？非目標異常或器材如何影響此欄？", "49，對照 76、77、81、90、94"],
        ["05 不確定語氣", "suspect pneumonia 唯一一例為 1。未見 c/w、r/o、unlikely、cannot be excluded、activity undetermined。", "哪些詞可視為陽性？哪些應保留不確定或待審？請分別說明，不用重標其他病例。", "75；其餘缺例"],
        ["06 病史與當前", "未見明確 h/o、history of 或 completed treatment；結核病無陽性。", "純既往或已治療病史是否計入？若同時有當前病灶，如何區分病灶存在與活動性？", "缺例"],
        ["07 腫塊與結節", "有結節詞而無 mass 的 14 份，mass 均為 0。唯一 mass 陽性同時有結節詞。", "只有 mass 描述時，是否另標 nodule？若原文名稱與大小判準不一致，以何者為準？", "8；反向缺例"],
        ["08 乳頭影", "結節詞未伴 nipple 為 13/13 陽性；與 nipple 共現的兩份均為 0。", "排除條件是否限於同一病灶被判為乳頭影？若同時另有獨立結節如何處理？", "36、48"],
    ]
    ws=sheet(book,"醫師待確認",["議題","既有答案的觀察","請確認的判定界線","原始 reports 列號","醫師意見"],[21,49,54,27,48],
             [r+[None] for r in questions])
    for cell in ws["E"][1:]:
        cell.fill=PatternFill("solid",fgColor="FFF2CA")
    sheet(book,"判讀說明",["項目","說明"],[25,105],[
        ["範圍","限本機既有醫師版 Excel 的 reports 工作表。原始列號只對應該檔，與 512 份合成報告沒有逐列對應。"],
        ["來源核對",f"來源指紋前綴 {fingerprint[:12]}。比對原始欄位、輸入文字、鍵值及 gold.csv，100 份 × 16 欄。Other 僅用來分層。"],
        ["重複檢查",f"原文完全不同 {a['raw_unique']} 份。忽略大小寫及連續空白後 {a['unique']} 組。答案分歧 {a['conflicts']} 組。所有報告保留。"],
        ["條件統計","各列條件可重疊。1、0、-1 為原始編碼。至少 5 組不同文字且標註一致列為本批一致，純為閱讀分層。少例不外推。"],
        ["逆向比對","以報告內詞形命中為指標，非正式標籤。積液加入肋膈角消失，結節另排除與 nipple 共現；無異常僅以 no definite active lung lesion 試算。未命中不等於陰性。"],
        ["限制","同批資料找條件並核對，沒有獨立驗證。零陽性欄無法推導陽性門檻。問題僅供確認，不回寫答案。"]])
    sheet(book,"條件統計",["病徵","報告層級條件","份數","去重組","1","0","-1","狀態","少數或少例列號"],
          [24,46,10,10,8,8,8,14,32],sorted(a["rules"]))
    dist=[]
    for k,c in a["counts"].items():
        dist.append([k,c[1],c[0],c[-1],c["hit"],c["hit1"],c["hit"]-c["hit1"],c[1]-c["hit1"]])
    sheet(book,"16 欄分布",["病徵","1","0","-1","條件命中","命中且為 1","命中但非 1","未命中卻為 1"],[26,10,10,10,16,18,18,19],dist)
    sheet(book,"詞形反例",["原始列號","病徵","條件命中 1 或 0","醫師答案"],[16,28,24,16],a["exceptions"])
    sheet(book,"特殊用語",["字面用語","出現報告數"],[35,22],list(a["markers"].items()))
    book.save(dest/"physician-questions.xlsx")
    (dest/"evidence.json").write_text(json.dumps(dict(a,source_sha256=fingerprint),indent=2,ensure_ascii=False)+"\n")


if __name__ == "__main__":
    cases, fingerprint = verified()
    result = analyze(cases)
    dest = Path(mkdtemp(prefix="induction-",dir=ROOT/"work/physician"))
    export(result, fingerprint, dest)
    print(dest)
