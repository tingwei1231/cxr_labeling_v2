"""Offline Comparison review simulation. Never rewrite labels or evidence."""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from core import sections
from gb10_context import ABS, NEG, POS
from gb10_headers import heading_offsets
import gb10_history
from gb10_history_report import source, summarize, write_report
from gb10_stress_report import score
import gb10_temporal
from storage import hash_file

POLICIES = ("extended", "all_comparison", "cited", "temporal")
# Only explicit time cues in single-target synthetic clauses are supported.
CUES = {
    NEG: r"resolved|resolution of|no longer (?:seen|visible|present)|has cleared",
    POS: r"persists|stable|unchanged|no interval change in|remains visible|new|has developed|"
         r"interval appearance of|now evident",
    ABS: r"earlier|prior|previously|last year|remote|follow-up",
}


def cue(phrase):
    if re.search(r"\b(?:possible|possibly|may|uncertain|cannot exclude|no new|not|without)\b", phrase, re.I):
        return None
    hits = {label for label, pattern in CUES.items()
            if re.search(r"\b(?:" + pattern + r")\b", phrase, re.I)}
    # A past reference can accompany an explicit change since the earlier exam.
    if len(hits) > 1 and re.search(r"\b(?:no longer|since)\b", phrase, re.I):
        hits.discard(ABS)
    return next(iter(hits)) if len(hits) == 1 else None


def decisions(text, name, predicted, start, end):
    section = source(text, start, end, True)
    history = section in ("history", "clinical history")
    comparison = [c for c in heading_offsets(text)
                  if source(text, c["start"], c["end"], True) == "comparison"]
    mentions = [c for c in comparison if re.search(rf"\b{re.escape(name)}\b", c["text"], re.I)]
    cited = section == "comparison"
    reason = ""
    if history:
        reason = "病史證據"
    elif mentions or cited:
        if len(mentions) != 1 or len(re.findall(r"\b(?:alpha|beta)\b", mentions[0]["text"], re.I)) != 1:
            reason = "目標或範圍不明"
        else:
            clause = mentions[0]
            expected = cue(clause["text"])
            if expected is None:
                reason = "時間不明"
            elif predicted != expected:
                reason = "時間與標籤不符"
            elif expected != ABS and (start, end) != (clause["start"], clause["end"]):
                reason = "位置不符"
    return dict(extended=history, all_comparison=history or bool(comparison),
                cited=history or cited, temporal=bool(reason)), reason


def evaluate(rows, batch):
    _, _, routes, details = score(rows, batch=batch)
    fields, evidence = defaultdict(list), []
    for i, group, _, name, label, predicted, _, _, start, end, status, text in details:
        flags, reason = decisions(text, name, predicted, start, end)
        fields[i].append(flags)
        evidence.append([i, group, name, label, predicted, status, source(text, start, end, True),
                         start, end, text[start:end] if start is not None else None,
                         *flags.values(), reason, text])
    totals, reports = summarize(routes, fields, POLICIES)
    return totals, reports, evidence


def load(root, old):
    cfg, raw, timing = [root / name for name in ("settings.json", "predictions.jsonl", "timing.json")]
    hashes = {p.name: hash_file(p) for p in (cfg, raw, timing)}
    if old and hashes != json.loads((root / "summary.json").read_text())["新增"]["sha256"]:
        raise ValueError("SOURCE_MISMATCH")
    trial = gb10_history if old else gb10_temporal
    if json.loads(cfg.read_text()) != trial.config():
        raise ValueError("SETTINGS_MISMATCH")
    result = evaluate(map(json.loads, raw.read_text().splitlines()), trial.batch())
    return result, hashes


def export(root, previous):
    batches = [(title, folder, *load(folder, old))
               for title, folder, old in (("回測", previous, True), ("新增", root, False))]
    return write_report(root, batches, [*POLICIES, "時間策略覆核原因"])


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
