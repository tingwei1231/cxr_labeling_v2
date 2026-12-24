"""P1.15: offline, exploratory overlays on frozen binary development predictions."""
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

from openpyxl import Workbook

from cxr_backtest import BASE, KEYS, inputs, score
from cxr_induction import DISEASES, NORMAL, norm, sheet, verified
from storage import hash_file

SOURCE = BASE / "binary-ioux69tv"
ANGLE = re.compile(r"obliteration of (?:left|right|bilateral) (?:lateral )?costophrenic angles?")
NIPPLE = re.compile(r"nodular density at (?:both|left|right) lower chest (?:maybe|possibly) due to nipple(?:\(s\)|s| shadows?| changes?)?")
NODULE = re.compile(r"\b(?:nodular|nodules?|mass|masses)\b")


def proposals(text):
    """Require a complete, unqualified statement. Never infer overall normality."""
    parts = [norm(s) for s in re.split(r"[;\n\r]|\.(?!\d)", text) if s.strip()]
    t = norm(text)
    flags = {}
    if (any(ANGLE.fullmatch(s) for s in parts)
            and not re.search(r"\b(?:effuss?ions?|history of|h/o|prior|previous|resolved|without)\b", t)
            and len(re.findall(r"\b(?:costophrenic|cp) angles?\b", t)) == 1):
        flags["effusion"] = 1
    if (any(NIPPLE.fullmatch(s) for s in parts) and len(NODULE.findall(t)) == 1
            and not re.search(r"\b(?:history of|h/o|prior|previous|resolved)\b", t)):
        flags["nodule"] = 0
    return flags


def overlay(texts, raw):
    if len(texts) != len(raw) or any(not isinstance(row, dict) or set(row) != set(KEYS)
            or any(type(v) is not int or v not in (0, 1) for v in row.values()) for row in raw):
        raise ValueError("Expected complete frozen binary predictions")
    flags = [proposals(t) for t in texts]
    stages = {"binary": raw}
    for name, selected in [("angle", {"effusion"}), ("angle_nipple", {"effusion", "nodule"})]:
        stages[name] = [dict(row, **{k:v for k,v in change.items() if k in selected})
                        for row, change in zip(raw, flags)]
    return stages, flags


def context(text):
    t = norm(text)
    patterns = {
        "整體肺部描述": "no definite active lung lesion",
        "術後": r"\bs/p\b", "舊骨折": "old fracture",
        "骨折否定語句": r"\bno [^.;]{0,40}fracture",
        "主動脈或退化描述": "aorta|degenerative", "肺尖胸膜變化": "apical pleural change",
        "體積縮小用語": "shrinkage", "氣胸": "pneumothorax", "實變": "consolidation",
        "肺不張明詞": "atelectasis", "邊界型心臟擴大": "borderline cardiomegaly",
        "非擴大描述": "not enlarged",
    }
    return [label for label, pattern in patterns.items() if re.search(pattern,t)]


def run():
    answers, fingerprint = verified()
    prior = json.loads((SOURCE/"metrics.json").read_text())
    frozen = SOURCE/"predictions.json"
    digest = hash_file(frozen)
    raw = json.loads(frozen.read_text())["binary"]
    if len(answers) != 100 or prior["source"] != fingerprint:
        raise ValueError("Reference mismatch")
    texts = inputs()
    if texts != [r["report"] for _, r in answers]:
        raise ValueError("Report order mismatch")
    stages, flags = overlay(texts, raw)
    metrics = {name:score(answers,preds)[0] for name,preds in stages.items()}
    if metrics["binary"] != prior["arms"]["binary"] or hash_file(frozen) != digest:
        raise ValueError("Baseline mismatch")
    changes, remaining, normal = [], [], []
    for (line,r), before, after, applied in zip(answers, raw, stages["angle_nipple"], flags):
        for k in applied:
            state = "原已一致" if before[k]==after[k] else "修正" if after[k]==r[k] else "新增錯誤"
            changes.append([line,k,r[k],before[k],after[k],state])
        for k in KEYS:
            if after[k]!=r[k]:
                remaining.append([line,k,r[k],after[k],"FP" if after[k] else "FN","、".join(context(r["report"]))])
        if not any(r[k] for k in DISEASES) or before[NORMAL]!=r[NORMAL]:
            normal.append([line,r[NORMAL],before[NORMAL],"有值" if r["other"] is not None else "空白",
                           "、".join(k for k in DISEASES if after[k]),"、".join(context(r["report"]))])
    dest = Path(mkdtemp(prefix="enhance-",dir=BASE))
    output = dict(source=SOURCE.name,source_sha256=fingerprint,prediction_sha256=digest,metrics=metrics,
                  changes=changes,remaining=remaining,normal=normal)
    (dest/"analysis.json").write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n")
    book = Workbook()
    book.remove(book.active)
    sheet(book,"回測比較",["階段","病徵","TP","FP","TN","FN","Precision","Recall","F1"],
          [20,24,10,10,10,10,15,15,15],
          [[name,k,*[v[m] for m in ("TP","FP","TN","FN","precision","recall","f1")]]
           for k in ("ALL",*KEYS) for name,results in metrics.items() for v in [results[k]]])
    sheet(book,"條件命中",["醫師檔列號","病徵","原標註","原預測","模擬值","變化"],[16,24,13,13,13,18],changes)
    sheet(book,"剩餘分歧",["醫師檔列號","病徵","原標註","模擬值","類別","全文詞形線索"],[16,24,13,13,12,62],remaining)
    sheet(book,"無異常對照",["醫師檔列號","原標註","原預測","Other","模擬仍陽性的病徵","全文詞形線索"],
          [16,12,12,14,28,58],normal)
    sheet(book,"醫師待確認",["主題","對照列號","請協助確認","醫師意見"],[22,29,74,45],[
        ["無異常","26、45、49、58、66 對照 76、81、90、94","非目標發現、術後及舊骨折如何影響無異常？第 58、81 列都有骨折否定用語，判定差異依據為何？",None],
        ["胸膜與無異常","73、77","肺尖胸膜變化在何種情形標為胸膜增厚？第 77 列是否仍可同時標整體正常？",None],
        ["肺不張","3","原標註有氣胸與實變。單有 shrinkage 是否足以另列肺不張，或需更明確的描述？",None],
        ["心臟大小","28、61","borderline 與 not enlarged 各有一筆偏離本批多數。是否有例外條件？",None],
        ["候選規則","4、17、20、33 及 36、48","肋膈角消失能否作為積液依據？僅有乳頭影解釋的結節樣描述是否排除？請指出例外。",None]])
    book.save(dest/"review.xlsx")
    print(dest,Counter(x[-1] for x in changes),Counter(x[1] for x in remaining))
    for name,results in metrics.items():
        print(name,results["ALL"])


if __name__ == "__main__":
    run()
