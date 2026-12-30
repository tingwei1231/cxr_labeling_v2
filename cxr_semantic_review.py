"""Offline development-only phrase inventory and paired review simulation."""
from collections import Counter, defaultdict
import heapq
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation

from core import sections
from cxr_induction import DISEASES, NORMAL
from cxr_scope_impact import analyze, load
from cxr_scope_patterns import BREAK, development
from cxr_scope_routing import frozen_rows
from dataset_audit import normalized_hash
from storage import hash_file
from validation_report import sheet

AT = "atelectasis"
PT = "pleural_thickening"
SHRINK = re.compile(r"\b(?:shrinkage|shrunken|shrinking)\b")
LUNG = re.compile(r"\b(?:lungs?|pulmonary|lobes?|[rl][uml]l)\b")
APICAL = re.compile(r"\b(?:bi[- ]?)?apical pleural changes?\b")
DIRECT_AT = re.compile(r"\b(?:atelectasis|atelectases|atelectatic)\b")
DIRECT_PT = re.compile(r"\b(?:pleural thicken(?:ing|ings|ed)|thickened pleura|thickening of (?:the )?pleura)\b")
MILD = re.compile(r"\b(?:mild|slight|minimal|subtle)\b")
BOTH = re.compile(r"\b(?:bilateral|both|bi[- ]?apical)\b")
GUARD = re.compile(r"\b(?:no|not|without|absent|negative for|denies|possible|possibly|suspect\w*|"
                   r"cannot exclude|may|might|history of|previous\w*|prior|resolved|r/o)\b")
LABELS = dict(lung="肺部詞與縮小詞同句", other_shrink="縮小詞未伴肺部詞", direct_at="明寫肺不張詞",
              lung_direct="肺部縮小且全文另有肺不張詞", lung_guard="肺部縮小有保留語境",
              lung_review="肺部縮小覆核候選", apical="肺尖胸膜變化", mild="同句有輕微詞",
              both="同句有雙側詞", direct_pt="明寫胸膜增厚詞", apical_direct="肺尖變化且全文另有增厚詞",
              apical_guard="肺尖變化有保留語境", apical_review="肺尖變化覆核候選")


def signals(report):
    text = unicodedata.normalize("NFKC", BREAK.sub("\n", report)).casefold()
    text = re.sub(r"(?m)^[ \t]*clinical[ \t]+history[ \t]*:", "history:", text)
    normalized = " ".join(text.split())
    flags = set()
    if DIRECT_AT.search(normalized):
        flags.add("direct_at")
    if DIRECT_PT.search(normalized):
        flags.add("direct_pt")
    if not (SHRINK.search(normalized) or APICAL.search(normalized)):
        return flags
    for section, start, end in sections(text):
        for sentence in re.split(r"[.;!?。；]", text[start:end]):
            clause = " ".join(sentence.split())
            guarded = section in ("history","comparison") or GUARD.search(clause)
            if SHRINK.search(clause):
                if not LUNG.search(clause):
                    flags.add("other_shrink")
                else:
                    flags.add("lung")
                    if guarded:
                        flags.add("lung_guard")
                    elif "direct_at" not in flags:
                        flags.add("lung_review")
            if APICAL.search(clause):
                flags.add("apical")
                if MILD.search(clause):
                    flags.add("mild")
                if BOTH.search(clause):
                    flags.add("both")
                if guarded:
                    flags.add("apical_guard")
                elif "direct_pt" not in flags:
                    flags.add("apical_review")
    if {"lung","direct_at"} <= flags:
        flags.add("lung_direct")
    if {"apical","direct_pt"} <= flags:
        flags.add("apical_direct")
    return flags


def inventory(root, known, routes):
    totals, outside = Counter(), Counter()
    distinct = defaultdict(set)
    samples = defaultdict(list)
    n = excluded = hits = new_hits = 0
    overlap = Counter()
    for (meta, text), route in zip(development(root), routes, strict=True):
        if route["source_key"] != meta["source_key"] or route["projection"] != meta["projection"]:
            raise ValueError("ROUTING_MISMATCH")
        n += 1
        fingerprint = normalized_hash(text)
        excluded += fingerprint in known
        flags = signals(text)
        if flags & {"lung_review","apical_review"}:
            overlap[route["route"]] += 1
            hits += 1
            new_hits += fingerprint not in known
        for key in sorted(flags):
            totals[key] += 1
            if fingerprint in known:
                continue
            outside[key] += 1
            if fingerprint in distinct[key]:
                continue
            distinct[key].add(fingerprint)
            heap = samples[key]
            heapq.heappush(heap, (-int(fingerprint,16), int(meta["source_key"]), text))
            if len(heap) > 5:
                heapq.heappop(heap)
    counts = {k:dict(all=totals[k], outside=outside[k], unique=len(distinct[k])) for k in LABELS}
    selected = {}
    for key in LABELS:
        for _, line, text in samples[key]:
            selected[line] = text
    return dict(reports=n, scope_overlap=overlap, reference_overlap=excluded, counts=counts, union=dict(
        all=hits, outside=new_hits, unique=len(distinct["lung_review"] | distinct["apical_review"]))), selected


def compare(decisions, flags):
    result = {}
    for strategy in ("combined", "lung_review", "apical_review", "both_rules"):
        new, remaining = [], []
        for d, cues in zip(decisions, flags, strict=True):
            if d["pending"]["combined"]:
                continue
            trigger = (bool(cues & {"lung_review","apical_review"}) if strategy == "both_rules"
                       else strategy != "combined" and strategy in cues)
            (new if trigger else remaining).append(d)
        errors = Counter(v for d in remaining for v in d["errors"].values())
        result[strategy] = dict(review=len(decisions)-len(remaining), added=[d["line"] for d in new],
                                added_exact=sum(not d["errors"] for d in new), remaining=len(remaining),
                                wrong_reports=sum(bool(d["errors"]) for d in remaining),
                                FP=errors["FP"], FN=errors["FN"])
    return result


def contrasts(answers, flags):
    results = []
    for cue, key in (("lung_review",AT), ("apical_review",PT)):
        group = [(i,ref[key]) for (i,ref),f in zip(answers,flags,strict=True) if cue in f]
        results.append(dict(cue=cue, key=key, reports=len(group),
                            force_positive_fp=[i for i,y in group if not y],
                            force_negative_fn=[i for i,y in group if y]))
    no_target = [(i,ref[NORMAL]) for i,ref in answers if not any(ref[k] for k in DISEASES)]
    results.append(dict(cue="no_disease", key=NORMAL, reports=len(no_target),
                        force_positive_fp=[i for i,y in no_target if not y],
                        force_negative_fn=[i for i,y in no_target if y]))
    return results


def replay(impact, routing):
    root = impact.parent
    if routing.parent.resolve() != root.resolve():
        raise ValueError("SPLIT_MISMATCH")
    answers, records, scopes, sources = load(routing)
    previous = json.loads((impact/"summary.json").read_text())
    replayed = analyze(answers, records, scopes)[0]
    if (previous["sources"] != sources or previous["workbook"] != hash_file(impact/"impact.xlsx")
            or any(previous[k] != v for k,v in replayed.items())):
        raise ValueError("IMPACT_DRIFT")
    flags = [signals(r["report"]) for _,r in answers]
    policies = compare(replayed["decisions"],flags)
    if any(policies["combined"][k] != replayed["policies"]["combined"][k]
           for k in ("review", "remaining", "wrong_reports", "FP", "FN")):
        raise ValueError("BASELINE_DRIFT")
    return answers, records, sources, replayed, flags, policies


def run(impact, routing):
    root = impact.parent
    answers, records, sources, replayed, flags, policies = replay(impact, routing)
    routes = frozen_rows(routing, "routing.parquet", json.loads((routing/"summary.json").read_text()))
    stats, sample = inventory(root, {normalized_hash(r["report"]) for _,r in answers}, routes)
    spec = json.loads((root/"split.json").read_text())
    if stats["reference_overlap"] != spec["reference_matches"]:
        raise ValueError("REFERENCE_DRIFT")
    contrasts_data = contrasts(answers, flags)
    out = Path(mkdtemp(prefix="semantic-review-",dir=root))
    summary = dict(impact_hash=hash_file(impact/"summary.json"), sources=sources, policies=policies,
                   contrasts=contrasts_data, inventory=stats, sample=len(sample))
    export(out, summary, answers, records, replayed["decisions"], flags, sample)
    return out


def export(out, summary, answers, records, decisions, flags, sample):
    book = Workbook()
    book.remove(book.active)
    stats = summary["inventory"]
    policies = summary["policies"]
    names = {"combined":"原部位整合", "lung_review":"增加肺部縮小", "apical_review":"增加肺尖變化",
             "both_rules":"增加兩項"}
    sheet(book,"送審比較",["策略","送審","新增原表列","新增中全對","未送審","有差異未審","未審 FP","未審 FN"],
          [27]+[17]*7,[[names[k],r["review"],str(r["added"]),r["added_exact"],r["remaining"],
                        r["wrong_reports"],r["FP"],r["FN"]] for k,r in policies.items()])
    sheet(book,"開發集頻率",["句型","全部命中","扣除醫師同文","扣除後不同文本"],[48,18,22,22],
          [[LABELS[k],*r.values()] for k,r in stats["counts"].items()] +
          [["兩項送審候選聯集",*stats["union"].values()]])
    sheet(book,"部位重疊",["部位分流","任一語意候選命中"],[32,26],
          [[name,stats["scope_overlap"][key]] for key,name in
           (("priority","優先覆核"),("review","保留覆核"),("candidate","一般候選"),("insufficient","資訊不足"))])
    sheet(book,"強制改標反例",["分組條件","目標","份數","全判陽性造成 FP 列","全判陰性造成 FN 列"],
          [36,26,12,35,60],[[LABELS.get(r["cue"],"醫師十五病徵皆陰性"),r["key"],r["reports"],
                            str(r["force_positive_fp"]),str(r["force_negative_fn"])] for r in summary["contrasts"]])
    rows = []
    for (i,ref),rec,d,f in zip(answers,records,decisions,flags,strict=True):
        if not f:
            continue
        rows.append([i,"、".join(LABELS[k] for k in sorted(f)),d["pending"]["combined"],
                     *[v for k in (AT,PT,NORMAL) for v in (ref[k],rec["raw"][k])],
                     "、".join(k for k in DISEASES if ref[k])])
    sheet(book,"醫師對照",["原表列","線索","原送審","肺不張醫師","肺不張模型","胸膜增厚醫師","胸膜增厚模型",
                           "無異常醫師","無異常模型","原陽性病徵"],[13,65,14]+[18]*6+[65],rows)
    sheet(book,"限制",["項目","說明"],[24,100],[
        ["範圍","醫師 100 份是提出規則的同批開發資料。分流僅新增送審，不計為改正。"],
        ["計數","各組可重疊。句型及明詞皆指詞彙出現，不代表疾病陽性。未標註資料不能估計準確率。"],
        ["部位重疊","只比較部位分流，不含開發集尚未執行的疾病預測及其覆核。不能換算實際新增人工量。"],
        ["保留語境","歷史、比較段或同句否定、不確定、過去等線索。跨句與複雜語意可能漏判。"],
        ["強制改標","反例為條件內全部強制改成相同值時的總錯誤，並非新增錯誤。十五病徵分組只作標註一致性分析。"],
        ["醫師待確認","縮小與肺不張如何區分？肺尖胸膜變化的判定是否受側別、程度或明詞影響？無異常是否獨立判斷？"]])
    book.save(out/"impact.xlsx")
    review = Workbook()
    review.remove(review.active)
    sheet(review,"開發集抽查",["來源列","肺不張","胸膜增厚","無異常","備註","開發集原文（限院內）"],
          [13,16,16,16,36,115],[[i,None,None,None,None,t] for i,t in sorted(sample.items())])
    page = review.worksheets[0]
    for i in range(2,len(sample)+2):
        page.row_dimensions[i].height = 115
    rule = DataValidation(type="list",formula1='"陽性,陰性,不確定,未提及,待確認"',allow_blank=True)
    rule.showErrorMessage = True
    page.add_data_validation(rule)
    if sample:
        rule.add(f"B2:D{len(sample)+1}")
    sheet(review,"線索",["來源列","候選線索（可重疊）"],[16,105],
          [[i,"、".join(LABELS[k] for k in sorted(signals(t)))] for i,t in sorted(sample.items())])
    sheet(review,"說明",["項目","限制"],[18,90],[
        ["抽樣","已排除醫師同文，每種線索以正規化摘要取最多五份不同文本，跨組去除重複列。"],
        ["使用","先判讀再核對線索。只限院內另存，不回寫任何來源。此樣本不能估計整體效能。"]])
    review.save(out/"review.xlsx")
    summary["sha256"] = {name:hash_file(out/name) for name in ("impact.xlsx","review.xlsx")}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))


if __name__ == "__main__":
    print(run(Path(sys.argv[1]), Path(sys.argv[2])))
