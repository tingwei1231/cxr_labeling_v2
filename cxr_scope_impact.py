"""Paired offline routing impact on the frozen physician development snapshot."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

from openpyxl import Workbook, load_workbook

from cxr_backtest import BASE, inputs, score
from cxr_induction import DISEASES, KEYS, NORMAL, verified
from cxr_pipeline import FROZEN, SOURCE, TEXTS, process, valid
from cxr_scope_routing import ROUTES, WHY, route
from storage import hash_file
from validation_report import sheet

AUDIT = BASE / "pipeline-x561_mlq/audit.json"
POLICIES = {"baseline": "既有流程", "sites": "加 C、D 部位", "priority": "加優先覆核",
            "combined": "加全部部位覆核"}
METRICS = ("TP", "FP", "TN", "FN")


def load(folder):
    audit = json.loads(AUDIT.read_text())
    texts = inputs()
    payload = (SOURCE / "predictions.json").read_bytes()
    meta = audit["metadata"]
    if (hashlib.sha256(json.dumps(texts).encode()).hexdigest() != TEXTS or meta["texts"] != TEXTS
            or hashlib.sha256(payload).hexdigest() != FROZEN or meta["predictions"] != FROZEN
            or meta["simulate"] != []):
        raise ValueError("FROZEN_INPUT_MISMATCH")
    raw = json.loads(payload)["binary"]
    records = [process(t, r) for t, r in zip(texts, raw, strict=True)]
    if records != audit["records"] or not all(valid(r) for r in raw):
        raise ValueError("AUDIT_REPLAY_MISMATCH")
    summary = json.loads((folder/"summary.json").read_text())
    for name in ("summary.xlsx", "physician-review.xlsx", "routing.parquet"):
        if hash_file(folder/name) != summary["sha256"][name]:
            raise ValueError("SCOPE_EXPORT_DRIFT")
    answers, fingerprint = verified()
    split = folder.parent/"split.json"
    if (json.loads(split.read_text())["reference_hash"] != fingerprint or
            texts != [r["report"] for _,r in answers] or [i for i,_ in answers] != list(range(2,102))):
        raise ValueError("REFERENCE_ORDER_MISMATCH")
    scopes = [dict(line=i, **route(r["view"],r["report"])) for i,r in answers]
    if scopes != summary["physician"]:
        raise ValueError("ROUTE_REPLAY_MISMATCH")
    sources = dict(audit=hash_file(AUDIT), predictions=FROZEN, texts=TEXTS,
                   physician=fingerprint, scope=hash_file(folder/"summary.json"), split=hash_file(split))
    return answers, records, scopes, sources


def analyze(answers, records, scopes):
    decisions, details = [], []
    for (i, ref), rec, scope in zip(answers, records, scopes, strict=True):
        if (i != scope["line"] or rec["status"] not in ("pending", "unflagged")
                or not valid(rec["raw"]) or rec["raw"] != rec["output"]
                or not valid({k:ref[k] for k in KEYS})):
            raise ValueError("UNPAIRED_OR_NONBINARY")
        base = rec["status"] == "pending"
        flagged = scope["route"] in ("priority", "review")
        if scope["route"] not in ROUTES or (scope["code"] in ("C","D") and scope["route"] != "priority"):
            raise ValueError("INVALID_SCOPE")
        pending = dict(baseline=base, sites=base or scope["code"] in ("C","D"),
                       priority=base or scope["route"] == "priority", combined=base or flagged)
        errors = {}
        for key in KEYS:
            y, pred = ref[key], rec["raw"][key]
            if y != pred:
                errors[key] = "FP" if pred else "FN"
                details.append([i,key,y,pred,errors[key],base,pending["combined"]])
        decisions.append(dict(line=i, code=scope["code"], route=scope["route"], reason=scope["reason"],
                              scope_review=flagged, pending=pending, errors=errors,
                              normal_ref=ref[NORMAL], normal_pred=rec["raw"][NORMAL],
                              positive_diseases=sum(ref[k] for k in DISEASES)))
    if len({d["line"] for d in decisions}) != len(decisions):
        raise ValueError("DUPLICATE_LINE")
    totals, per_key = {}, []
    for policy in POLICIES:
        pending = [d for d in decisions if d["pending"][policy]]
        added = [d for d in pending if not d["pending"]["baseline"]]
        remaining = [n for n,d in enumerate(decisions) if not d["pending"][policy]]
        metrics, _ = score([answers[n] for n in remaining], [records[n]["raw"] for n in remaining])
        totals[policy] = dict(review=len(pending), added=[d["line"] for d in added],
                            added_exact=sum(not d["errors"] for d in added), remaining=len(remaining),
                            wrong_reports=sum(bool(decisions[n]["errors"]) for n in remaining),
                            FP=metrics["ALL"]["FP"], FN=metrics["ALL"]["FN"],
                            disease_FP=sum(metrics[k]["FP"] for k in DISEASES),
                            disease_FN=sum(metrics[k]["FN"] for k in DISEASES),
                            normal_FP=metrics[NORMAL]["FP"], normal_FN=metrics[NORMAL]["FN"])
        for key in KEYS:
            per_key.append([POLICIES[policy],key,len(remaining),*[metrics[key][k] for k in METRICS]])
    overall, _ = score(answers,[r["raw"] for r in records])
    return dict(raw={k:overall["ALL"][k] for k in METRICS}, policies=totals,
                decisions=decisions), per_key, details


def export(folder):
    answers, records, scopes, sources = load(folder)
    data, per_key, details = analyze(answers, records, scopes)
    book = Workbook()
    book.remove(book.active)
    rows = []
    for key, r in data["policies"].items():
        rows.append([POLICIES[key],r["review"],len(r["added"]),r["added_exact"],r["remaining"],
                     r["wrong_reports"],r["FP"],r["FN"],r["disease_FP"],r["disease_FN"],
                     r["normal_FP"],r["normal_FN"]])
    sheet(book,"分流比較",["策略","送審份","新增份","新增中全對","未送審份","未送審有錯份",
                         "未送審 FP","未送審 FN","病徵 FP","病徵 FN","無異常 FP","無異常 FN"],
          [22]+[17]*11,rows)
    for title, only in (("部位覆核",True),("全部對照",False)):
        rows = []
        for d,rec in zip(data["decisions"],records):
            if only and not d["scope_review"]:
                continue
            rows.append([d["line"],d["code"],ROUTES[d["route"]],WHY[d["reason"]],
                         d["pending"]["baseline"],d["pending"]["combined"],
                         d["pending"]["combined"] and not d["pending"]["baseline"],
                         d["normal_ref"],d["normal_pred"],d["positive_diseases"],
                         "、".join(k+" "+v for k,v in d["errors"].items()) or "全對",
                         "、".join(rec["reasons"])])
        sheet(book,title,["原表列","部位類別","部位分流","部位依據","原送審","合併送審","新增送審",
                          "無異常醫師","無異常模型","醫師陽性病徵數","全部差異","原覆核原因"],
              [12,14,18,42,13,13,13,16,16,19,50,65],rows)
    sheet(book,"逐欄",["策略","欄位","未送審份",*METRICS],[24,30,15,12,12,12,12],per_key)
    sheet(book,"原始差異",["原表列","欄位","醫師","模型","差異","原送審","合併送審"],
          [14,30,12,12,12,14,14],details)
    sheet(book,"限制",["項目","說明"],[22,100],[
        ["樣本","醫師 100 份開發集。原表列為 reports 的 Excel 列號。對照凍結 binary，沒有套用補正。"],
        ["全批原始欄位",str(data["raw"])],
        ["基準","原流程有任一覆核原因即送審。其餘三種策略各與原流程取聯集，不會取消原送審。"],
        ["分母","每份十五項病徵及無異常共十六欄。分流比較只計未送審部分。送審不算答對。"],
        ["適用性","疾病標註一致不代表投照適用。疾病標註有差異也不能證明是部位造成。未跳過任何欄位。"]])
    root = Path(mkdtemp(prefix="scope-impact-",dir=folder.parent))
    path = root/"impact.xlsx"
    book.save(path)
    check = load_workbook(path,read_only=True)
    try:
        if list(check["原始差異"].values)[1:] != list(map(tuple,details)) or check["全部對照"].max_row != 101:
            raise ValueError("EXPORT_MISMATCH")
    finally:
        check.close()
    data.update(sources=sources, workbook=hash_file(path))
    (root/"summary.json").write_text(json.dumps(data,indent=2))
    return root


if __name__ == "__main__":
    print(export(Path(sys.argv[1])))
