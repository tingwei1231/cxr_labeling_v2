"""Read-only uncertainty context inventory on the frozen development split."""
from collections import Counter, defaultdict
import json
from multiprocessing import get_context
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

import review_floor
from cxr_evidence_review import HEADER, MENTION
from cxr_pipeline import LANGUAGE
from cxr_scope_patterns import BREAK
from review_floor import classify, development, hash_file, report, save, source_files

CUE = re.compile(LANGUAGE["uncertain"], re.I)
HISTORY = re.compile(LANGUAGE["history"], re.I)
NEG = re.compile(r"\b(?:no|not|without|absent|negative for|neither|denies)\b", re.I)
SPLIT = re.compile(r"\.(?!\d)|[;!?。；\r\n]")
TEMPLATES = {
    "cardiomegaly_word": re.compile(r"\bcardiomegaly\b", re.I),
    "heart_size_word": re.compile(r"\bheart size\b", re.I),
    "silhouette_word": re.compile(r"\bcardiac silhouette\b", re.I),
    "nipple": re.compile(r"\bnipples?\b", re.I),
    "due_to": re.compile(r"\b(?:may\s+be|maybe|possibly)\s+due\s+to\b", re.I),
    "may_represent": re.compile(r"\bmay\s+(?:represent|reflect|suggest|indicate)\b", re.I),
    "follow_up": re.compile(r"\b(?:follow[ -]?up|recommend\w*|correlat\w*)\b", re.I),
    "nodular": re.compile(r"\bnodular\b", re.I),
    "heart_size": re.compile(r"\b(?:heart size|cardiac silhouette|cardiomegaly)\b", re.I),
}


def contexts(text):
    # Preserve original word boundaries for the frozen trigger, even around Excel escapes.
    matches = list(CUE.finditer(text))
    clean = BREAK.sub(lambda m: "\n"*len(m[0]), text)
    headers = list(HEADER.finditer(clean.lower()))
    cuts = [m.start() for m in SPLIT.finditer(clean)]
    for hit in matches:
        section, start, end = "unknown", 0, len(text)
        for header in headers:
            if header.end() <= hit.start():
                section, start = header[1], header.end()
            elif header.start() > hit.start():
                end = header.start()
                break
        for cut in cuts:
            if cut < hit.start():
                start = max(start, cut+1)
            else:
                end = min(end, cut)
                break
        sentence = clean[start:end].lower()
        features = {k for k,p in TEMPLATES.items() if p.search(sentence)}
        if MENTION.search(sentence):
            features.add("direct_term")
        if HISTORY.search(sentence):
            features.add("history_marker")
        if NEG.search(clean[start:hit.start()]):
            features.add("negative_before")
        if NEG.search(clean[hit.end():end]):
            features.add("negative_after")
        if section in ("findings", "impression") and "direct_term" in features:
            features.add("current_section_term")
        yield hit[0].lower(), section, features


def inspect_row(row):
    _, _, _, combo = classify(row)
    if "uncertain" not in combo:
        return combo, None
    return combo, list(contexts(row[1]))


def add(stats, hits):
    terms = {term for term, _, _ in hits}
    sections = {section for _,section,_ in hits}
    features = set().union(*(f for _,_,f in hits))
    stats["reports"]["total"] += 1
    stats["triggers"].update(terms)
    stats["occurrences"].update(t for t,_,_ in hits)
    stats["sections"].update(sections)
    stats["features"].update(features)
    if len(terms) == 1:
        stats["sole_trigger"].update(terms)
        if terms == {"borderline"}:
            markers = features & {"cardiomegaly_word", "heart_size_word", "silhouette_word"}
            stats["borderline_only"]["|".join(sorted(markers)) or "other"] += 1
    else:
        stats["reports"]["multiple_terms"] += 1
    if sections <= {"history", "indication", "comparison"}:
        stats["reports"]["only_background"] += 1
    if all("direct_term" not in f for _,_,f in hits):
        stats["reports"]["no_same_sentence_term"] += 1
    for term in terms:
        flags = set().union(*(f for t,_,f in hits if t == term))
        stats["by_term_"+term].update(flags)


def run(folder, floor):
    root = folder.parent
    source = floor/"summary.json"
    prior = json.loads(source.read_text())
    plan = json.loads((folder/"plan.json").read_text())
    if (floor.resolve().parent != root.resolve() or prior["plan"] != hash_file(folder/"plan.json")
            or prior["script"] != hash_file(Path(review_floor.__file__))
            or plan["code"] != source_files() or plan["split"] != hash_file(root/"split.json")):
        raise ValueError("SOURCE_DRIFT")
    groups = {k:defaultdict(Counter) for k in ("all", "exclusive")}
    counts = Counter()
    with get_context("spawn").Pool(8) as pool:
        for combo, hits in pool.imap(inspect_row, development(root), chunksize=256):
            counts[combo] += 1
            if hits:
                add(groups["all"], hits)
                if combo == ("uncertain",):
                    add(groups["exclusive"], hits)
    expected = prior["groups"]["development"]
    if (report(counts) != expected or any(groups[k]["reports"]["total"] !=
            expected["reasons"]["uncertain"][field] for k,field in
            (("all","hits"),("exclusive","exclusive")))):
        raise ValueError("COUNT_DRIFT")
    out = Path(mkdtemp(prefix="uncertain-audit-",dir=root))/"summary.json"
    save(out, dict(floor=hash_file(source), script=hash_file(Path(__file__)), groups=groups))
    return out


if __name__ == "__main__":
    print(run(*map(Path, sys.argv[1:])))
