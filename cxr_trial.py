"""Standalone synthetic CXR contract trial. Never publishes a package or reads patient data."""
import json
from collections import Counter
import re
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

from core import result, sections
from inference import NoRedirect

NORMAL = "no_abnormalities"
TERMS = {name: name.replace("_", " ") for name in
         json.loads(Path(__file__).with_name("configs").joinpath("cxr-draft.json").read_text())["findings"]
         if name not in ("other", NORMAL)}
TERMS.update(effusion="pleural effusion", edema="pulmonary edema", hernia="hiatal hernia")
FORMS = {
    "{} is present": "POSITIVE", "persistent {}": "POSITIVE", "improving {}": "POSITIVE",
    "no {}": "NEGATIVE", "{} has resolved": "NEGATIVE",
    "possible {}": "UNCERTAIN", "{} cannot be excluded": "UNCERTAIN",
}
NORMAL_TEXT = "normal chest radiograph"
INDEX = {form.format(term): (name, label) for name, term in TERMS.items()
         for form, label in FORMS.items()}


INDEX.update({
    "unremarkable heart size and position": ("cardiomegaly", "NEGATIVE"),
    "left pneumothorax with visible pleural line": ("pneumothorax", "POSITIVE"),
    "hiatal hernia with retrocardiac air-fluid level": ("hernia", "POSITIVE"),
    "emphysema with flattened diaphragm": ("emphysema", "POSITIVE"),
    "emphysematous change of both lungs": ("emphysema", "POSITIVE"),
    "pulmonary edema is not excluded": ("edema", "UNCERTAIN"),
    "normal chest": (NORMAL, "POSITIVE"),
    "enlarged heart size": ("cardiomegaly", "POSITIVE"),
    "normal heart size and configuration": ("cardiomegaly", "NEGATIVE"),
    "heart size is within normal limit": ("cardiomegaly", "NEGATIVE"),
    "no enlargement of heart size": ("cardiomegaly", "NEGATIVE"),
    "no active infiltration": ("infiltration", "NEGATIVE"),
    "small apical pneumothorax on right side": ("pneumothorax", "POSITIVE"),
    "moderate amount of right pleural effusion with meniscus sign": ("effusion", "POSITIVE"),
})
INDEX.update({"no evidence of " + term: (key, "NEGATIVE") for key, term in TERMS.items()})
DEVICES = {"ekg leads in place", "ett in place", "cvp in place", "ng tube in place",
           "tip of ett about 4 cm above carina", "endotracheal tube and ng tube insertion",
           "port-a catheter via left subclavian vein", "right chest tube in place"}


def statements(text):
    # A decimal point stays in its original statement.
    for match in re.finditer(r".+?(?=\.(?!\d)|[;\n]|$)", text):
        raw = match[0]
        phrase = raw.lstrip(".; ").strip()
        if phrase:
            yield phrase, match.start() + raw.index(phrase)


LEXICON = json.loads(Path(__file__).with_name("configs").joinpath("cxr-trial-terms.json").read_text())
VOCAB = [(key, kind, term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.I))
         for key, categories in LEXICON.items() for kind, words in categories.items() for term in words]
DIRECT = {term.lower(): key for key, kind, term, _ in VOCAB if kind in ("用詞", "縮寫")}
PATTERN = re.compile(
    r"(?:(?P<cue>no evidence of|no|resolved|possible|suspect|questionable|suspicious|persistent|improving|increased)\s+)?"
    r"(?:(?:minimal|slight|small|mild|moderate|mild to moderate|left|right|bilateral|apical|multiple) )*"
    r"(?:a \d+(?:\.\d+)? cm (?=mass\b|nodule\b))?"
    r"(?P<term>" + "|".join(sorted(map(re.escape, DIRECT), key=len, reverse=True)) + r")"
    r"(?: (?:over|in|at) (?:both lungs|[rl][uml]l|lingula|(?:left|right|bilateral) "
    r"(?:lower lungs?|upper lungs?|lateral chest wall|perihilar region)))?")
CUE_LABEL = {"no": "NEGATIVE", "no evidence of": "NEGATIVE", "resolved": "NEGATIVE",
             "possible": "UNCERTAIN", "suspect": "UNCERTAIN",
             "questionable": "UNCERTAIN", "suspicious": "UNCERTAIN"}


def explicit(text):
    if text in (NORMAL_TEXT, "normal cxr"):
        return NORMAL, "POSITIVE"
    if text in INDEX:
        return INDEX[text]
    match = PATTERN.fullmatch(text)
    if match:
        return DIRECT[match["term"]], CUE_LABEL.get(match["cue"], "POSITIVE")


def parse_statement(text):
    text = re.sub(r"^\[\d+\]\s+", "", text)
    if text == "cardiomegaly with pulmonary edema":
        return [("cardiomegaly", "POSITIVE"), ("edema", "POSITIVE")]
    single = explicit(text)
    if single:
        return [single]
    # Only distribute negation across fully recognized lists.
    text = text.removeprefix("portable ap s/p cabg unremarkable heart size and position ")
    if not text.startswith("no "):
        return []
    parts = re.split(r",\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+|\s+(?=no )", text)
    if len(parts) < 2:
        return []
    keys = {}
    for part in parts:
        match = PATTERN.fullmatch(part)
        if not match or match["cue"] not in (None, "no", "no evidence of"):
            return []
        key = DIRECT[match["term"]]
        if key not in TERMS:
            return []
        keys[key] = "NEGATIVE"
    return list(keys.items())


def derive_normal(decisions, normal_spans, ambiguous):
    positive = [s for k in TERMS if decisions[k]["label"] == "POSITIVE" for s in decisions[k]["evidence"]]
    conflict = any(decisions[k]["label"] == "UNCERTAIN" or
                   decisions[k]["decision_status"] == "NEEDS_REVIEW" for k in TERMS)
    if normal_spans and (positive or conflict or ambiguous):
        return result(reason="NORMAL_CONFLICT", source="DERIVED", review=True, evidence=normal_spans + positive)
    if positive:
        return result("NEGATIVE", "EXPLICIT_ABNORMALITY", source="DERIVED", evidence=positive)
    if normal_spans:
        return result("POSITIVE", "EXPLICIT_NORMAL", source="DERIVED", evidence=normal_spans)
    return result(reason="NO_GLOBAL_STATEMENT", source="DERIVED")


def trial(report):
    hits = {key: [] for key in TERMS}
    unclear = {key: [] for key in TERMS}
    normal_spans = []
    ambiguous = False
    layout = re.sub(r"(?i)(?<=[.;])[ \t](?=[ \t]*(?:findings|impression|history|comparison)\s*:)",
                    "\n", report)
    for section, a, b in sections(layout):
        for raw, offset in statements(report[a:b]):
            text = raw.lower()
            if section == "history" or text in DEVICES:
                continue
            start = a + offset
            span = dict(section=section, start=start, end=start + len(raw), source="cxr-trial-v5")
            matches = parse_statement(text) if section != "comparison" else []
            if matches:
                for key, label in matches:
                    if key == NORMAL:
                        normal_spans.append(span)
                    else:
                        hits[key].append((label, span))
            else:
                ambiguous = True
                for key in {k for k, _, _, pattern in VOCAB if k != NORMAL and pattern.search(raw)}:
                    unclear[key].append(span)
    decisions = {}
    for key, entries in hits.items():
        spans = [span for _, span in entries]
        if len({v for v, _ in entries}) > 1 or (entries and unclear[key]):
            decision = result(reason="CONFLICT" if not unclear[key] else "CHECK_CONTEXT",
                              review=True, evidence=spans + unclear[key])
        elif entries:
            decision = result(entries[0][0], "EXPLICIT", evidence=spans)
        else:
            decision = result(reason="CHECK_CONTEXT" if unclear[key] else "NO_CURRENT_EVIDENCE",
                              evidence=unclear[key])
        decisions[key] = decision
    decisions[NORMAL] = derive_normal(decisions, normal_spans, ambiguous)
    return decisions


CUES = {"present": "POSITIVE", "absent": "NEGATIVE", "possible": "UNCERTAIN",
        "normal_exam": "POSITIVE", "unknown": None}


def check_candidate(candidate, key, report):
    expected = trial(report)[key]
    if not isinstance(candidate, dict) or set(candidate) != {"quote", "finding_id", "cue"}:
        return False
    cue = candidate["cue"]
    if not isinstance(cue, str) or (key == NORMAL) != (cue == "normal_exam"):
        return False
    return (candidate["finding_id"] == key and expected["label"] is not None
            and CUES.get(cue) == expected["label"] and len(expected["evidence"]) == 1
            and any(candidate["quote"] == report[s["start"]:s["end"]] for s in expected["evidence"]))


CASES = [
    ("Findings: Possible pneumonia.", ("pneumonia",)),
    ("Findings: No pleural effusion.", ("effusion",)),
    ("Findings: Improving consolidation.", ("consolidation",)),
    ("Findings: Normal chest radiograph.", (NORMAL,)),
    ("Findings: Persistent atelectasis. No pneumothorax. Possible pulmonary edema.",
     ("atelectasis", "pneumothorax", "edema")),
    ("Findings: No consolidation. Impression: Possible nodule. Pleural effusion is present.",
     ("consolidation", "nodule", "effusion")),
]


def request_batch(report, keys):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    schema = dict(type="object", additionalProperties=False,
                  properties=dict(quote=dict(type="string"), finding_id=dict(type="string", enum=list(keys)),
                                  cue=dict(type="string", enum=list(CUES))),
                  required=["quote", "finding_id", "cue"])
    batch = dict(type="object", additionalProperties=False, required=["findings"],
                 properties=dict(findings=dict(type="array", items=schema,
                                               minItems=len(keys), maxItems=len(keys))))
    prompt = ("Return one entry per target ID. Do not repeat IDs. "
              "Use only the statement about that ID. "
              "Extract the exact statement without header or final period. Identify its wording. "
              "cue=possible for hedged statements, cue=absent for negation or resolution, "
              "cue=present for definite findings including improving or persistent findings, "
              "cue=normal_exam for explicit overall normality. Otherwise use unknown.")
    body = dict(model="gemma-4-26b-a4b-it", temperature=0, max_tokens=512,
                chat_template_kwargs={"enable_thinking": False},
                response_format=dict(type="json_schema", json_schema=dict(name="trial", schema=batch)),
                messages=[dict(role="system", content=prompt),
                          dict(role="user", content=json.dumps(dict(targets=list(keys), report=report)))])
    req = Request("http://127.0.0.1:8000/v1/chat/completions", json.dumps(body).encode(),
                  {"Content-Type": "application/json"})
    with opener.open(req, timeout=60) as response:
        candidate = json.loads(json.load(response)["choices"][0]["message"]["content"])
    return candidate["findings"]


def probe(send=request_batch):
    """Exercise built-in synthetic reports only. Reject partial batches."""
    stats = Counter()
    for report, keys in CASES:
        stats["reports"] += 1
        stats["targets"] += len(keys)
        for attempt in range(2):
            stats["requests"] += 1
            stats["retries"] += attempt
            try:
                entries = send(report, keys)
                if not isinstance(entries, list) or len(entries) != len(keys):
                    raise ValueError("count")
                by_id = {e["finding_id"]: e for e in entries}
                if set(by_id) != set(keys):
                    raise ValueError("ids")
                if not all(check_candidate(by_id[k], k, report) for k in keys):
                    raise ValueError("evidence_or_cue")
            except (ValueError, TypeError, KeyError, IndexError, OSError) as exc:
                reason = str(exc) if str(exc) in ("count", "ids", "evidence_or_cue") else type(exc).__name__
                stats["failed_" + reason] += 1
                continue
            stats["verified"] += len(keys)
            break
        else:
            stats["review"] += len(keys)
    return stats


def coverage():
    from openpyxl import load_workbook
    from contextlib import closing
    stats = Counter()
    with closing(load_workbook(Path(__file__).parent / "data/fake/fake_reports.xlsx", read_only=True)) as book:
        rows = iter(book["reports"].values)
        col = next(rows).index("REPORT")
        for row in rows:
            text = row[col]
            decisions = trial(text)
            stats["reports"] += 1
            stats.update(d["decision_status"] for d in decisions.values())
            stats.update(d["source"] for d in decisions.values() if d["label"])
            n = sum(bool(d["label"]) for d in decisions.values())
            stats["any"] += n > 0
            stats["complete"] += n == len(decisions)
    return stats


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--coverage", action="store_true")
    args = parser.parse_args()
    checks = coverage() if args.coverage else probe()
    print(json.dumps(checks, indent=2))
    raise SystemExit(int(bool(checks["review"])))
