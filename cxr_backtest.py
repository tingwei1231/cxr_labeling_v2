"""Local development-set backtest. Freeze predictions before opening physician references."""
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import mkdtemp

import pyarrow.parquet as pq
from openpyxl import Workbook

from cxr_induction import KEYS, ROOT, sheet, verified
from cxr_trial import trial
from evaluation import ratio
from storage import development_datasets, development_manifest, hash_file

BASE = ROOT / "work/physician"


def inputs():
    with closing(sqlite3.connect((BASE/"state.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        row, = development_datasets(db)
    manifest = development_manifest(row[1])
    texts = []
    for part in manifest["shards"]:
        path = BASE / part["path"]
        if hash_file(path) != part["hash"]:
            raise ValueError("Input mismatch")
        texts.extend(pq.read_table(path, columns=["text"])["text"].to_pylist())
    if len(texts) != 100:
        raise ValueError("Expected 100 inputs")
    return texts


def model(texts, container, sudo):
    cmd = (["sudo", "-n"] if sudo else []) + ["docker"]
    info = subprocess.check_output(cmd+["inspect","-f","{{.HostConfig.NetworkMode}} {{.Image}}",container],
                                   text=True).strip()
    if not info.startswith("none sha256:db59febc6c47"):
        raise ValueError("Unexpected model container")
    client = (ROOT/"cxr_binary_client.py").read_text()
    proc = subprocess.run(cmd+["exec","-i",container,"python3","-c",client],
                          input=json.dumps(dict(keys=KEYS,texts=texts)),text=True,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=1800)
    return json.loads(proc.stdout)


def explicit(text):
    return {k:{"POSITIVE":1,"NEGATIVE":0}.get(v["label"]) if v["decision_status"]=="RESOLVED" else None
            for k,v in trial(text).items()}


def freeze(texts, raw=None):
    predictions = {"explicit_only":[explicit(t) for t in texts]}
    if raw is not None:
        if len(raw)!=len(texts):
            raise ValueError("Incomplete prediction batch")
        for r in raw:
            if r is not None and (not isinstance(r,dict) or set(r)!=set(KEYS)
                                  or any(type(v) is not int or v not in (0,1) for v in r.values())):
                raise ValueError("Invalid prediction")
        predictions["binary"] = [r if r is not None else dict.fromkeys(KEYS) for r in raw]
        predictions["with_explicit"] = [
            {k:rule[k] if rule[k] is not None else pred[k] for k in KEYS}
            for pred,rule in zip(predictions["binary"],predictions["explicit_only"])]
    return predictions


def score(answers, predictions):
    if len(answers)!=len(predictions):
        raise ValueError("Length mismatch")
    counts = {k:Counter() for k in (*KEYS,"ALL")}
    review = []
    for (line,row),pred in zip(answers,predictions):
        for k in KEYS:
            y,p = row[k],pred[k]
            if y not in (0,1) or p not in (0,1,None):
                raise ValueError("Nonbinary value")
            outcome = ("missing_pos" if y else "missing_neg") if p is None else (
                ("TP" if y else "FP") if p else ("FN" if y else "TN"))
            for name in (k,"ALL"):
                counts[name][outcome]+=1
            if p != y:
                review.append([line,k,y,p,outcome])
    metrics = {}
    for k,c in counts.items():
        tp,fp,fn = c["TP"],c["FP"],c["FN"]
        positives = tp+fn+c["missing_pos"]
        missing = c["missing_pos"]+c["missing_neg"]
        metrics[k] = dict(n=sum(c.values()),TP=tp,FP=fp,TN=c["TN"],FN=fn,
                          missing_pos=c["missing_pos"],missing_neg=c["missing_neg"],
                          missing_rate=ratio(missing,sum(c.values())),precision=ratio(tp,tp+fp),
                          recall=ratio(tp,positives),f1=ratio(2*tp,tp+fp+positives))
    return metrics,review


def run(container=None,sudo=False):
    os.umask(0o077)
    texts = inputs()
    raw = model(texts,container,sudo) if container else None
    if container and (not raw or not any(raw)):
        raise RuntimeError("No usable model responses")
    predictions = freeze(texts,raw)
    dest = Path(mkdtemp(prefix="binary-" if container else "explicit-",dir=BASE))
    frozen = dest/"predictions.json"
    frozen.write_text(json.dumps(predictions))
    answers,fingerprint = verified()
    if texts != [r["report"] for _,r in answers]:
        raise ValueError("Input order mismatch")
    wb = Workbook()
    wb.remove(wb.active)
    summary = {}
    for name,preds in json.loads(frozen.read_text()).items():
        metrics,review = score(answers,preds)
        summary[name] = metrics
        headers = list(metrics["ALL"])
        sheet(wb,name,["finding"]+headers,[25]+[17]*len(headers),
              [[k]+list(v.values()) for k,v in metrics.items()])
        sheet(wb,name+"-review",["醫師檔列號","病徵","醫師碼","預測","差異"],[18,25,13,13,20],review)
        print(name,metrics["ALL"])
    (dest/"metrics.json").write_text(json.dumps(dict(source=fingerprint,arms=summary),indent=2))
    wb.save(dest/"evaluation.xlsx")
    print(dest)


if __name__ == "__main__":
    if sys.argv[1:]==["--rules"]:
        run()
    elif len(sys.argv)==3 and sys.argv[2] in ("docker","sudo"):
        run(sys.argv[1],sys.argv[2]=="sudo")
    else:
        sys.exit("Use --rules or run_cxr_backtest.sh")
