"""Apply the seven user decisions only to the exact P1.13 synthetic run."""
from collections import Counter
import json
from tempfile import mkdtemp
from pathlib import Path

from openpyxl import Workbook

from cxr_evidence import load_candidates
from cxr_induction import sheet

RUN = "retry-dh-4qg1jA8z"
DECISIONS = {
    (97, "cardiomegaly"): "POSITIVE",
    **{(i, "mass"): "POSITIVE" for i in (169, 464, 477)},
    **{(i, "pneumonia"): "UNCERTAIN" for i in (9, 16, 243)},
}


def adjudicate(items, analysis):
    if analysis["source"] != RUN:
        raise ValueError("Different synthetic run")
    original = {(r["excel_row"], r["finding"]): r for r in items}
    rows = analysis["candidates"]
    if len(original) != 357 or len(rows) != len(original):
        raise ValueError("Unexpected candidate count")
    out = []
    for r in rows:
        key = r["excel_row"], r["finding"]
        before = original.pop(key, None)
        if not before or any(r[k] != value for k, value in before.items()):
            raise ValueError("Candidate changed")
        result = dict(r, final_code=None, final_status=r["decision_status"], adjudication=None)
        if key in DECISIONS:
            error = DECISIONS[key] == "POSITIVE"
            if (r["label"] != DECISIONS[key] or r["reference_code"] != 0 or
                    r["comparison"] != ("方向分歧" if error else "編碼待確認")):
                raise ValueError("Decision basis changed")
            result.update(final_code=0, final_status="USER_ADJUDICATED",
                          adjudication="模型錯誤" if error else "依醫師編碼採 0")
        out.append(result)
    if sum(r["final_code"] == 0 for r in out) != 7:
        raise ValueError("Missing adjudication")
    return out


def run():
    root, _, items = load_candidates(RUN)
    source = root / "transfer-1d39qs88/analysis.json"
    rows = adjudicate(items, json.loads(source.read_text()))
    dest = Path(mkdtemp(prefix="adjudicated-", dir=root))
    output = dict(source=RUN, basis="user_decision_from_physician_patterns", candidates=rows)
    (dest/"decisions.json").write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n")
    wb = Workbook()
    wb.remove(wb.active)
    for title, subset in [("已裁決", [r for r in rows if r["adjudication"]]), ("完整候選", rows)]:
        sheet(wb,title,["合成列號","病徵","原模型標籤","裁決碼","使用者裁決","最終狀態","參考條件"],
              [14,25,20,12,26,27,40],[[r["excel_row"],r["finding"],r["label"],r["final_code"],
              r["adjudication"],r["final_status"],"、".join(r["report_rules"])] for r in subset])
    wb.save(dest/"decisions.xlsx")
    print(dest, Counter(r["adjudication"] for r in rows))


if __name__ == "__main__":
    run()
