"""P1.16 development-only normality simulation against frozen P1.15."""
import json
import re
from pathlib import Path
from tempfile import mkdtemp

from cxr_enhance import BASE, SOURCE, DISEASES, NORMAL, inputs, norm, overlay, score, verified
from storage import hash_file

REFERENCE = BASE / "enhance-g_v7ar_0" / "analysis.json"
PATTERNS = {
    "incidental": r"\b(?:degenerative|spurs?|tortuosity|spondylolisthesis)\b",
    "surgery": r"\b(?:s/p|post[- ]?operative|replacement)\b",
    "device": r"\b(?:catheter|fixation|stenting|metallic clips?)\b",
    "old_fracture": r"\bold fractures?\b",
    "negative_fracture": r"\bno [^.;]{0,60}\bfractures?\b",
    "apical": r"\bapical pleural changes?\b",
}
ARMS = {
    "baseline": set(),
    "device_or_surgery": {"device", "surgery"},
    "combined": {"device", "surgery", "old_fracture", "incidental"},
}


def cues(report):
    flags = set()
    for part in re.split(r"[.;\n]", report):
        text = norm(part)
        uncertain = re.search(
            r"\b(?:no|not|without|absent|removed|removal|possible|suspected|resolved|history of)\b",
            text)
        for name, pattern in PATTERNS.items():
            if uncertain and name not in ("negative_fracture", "apical"):
                continue
            if re.search(pattern, text):
                flags.add(name)
    return flags


def simulate(predictions, features, selected):
    return [dict(row, **{NORMAL: 0}) if flags & selected else row.copy()
            for row, flags in zip(predictions, features, strict=True)]


def run():
    reference = json.loads(REFERENCE.read_text())
    frozen = SOURCE / "predictions.json"
    answers, fingerprint = verified()
    texts = inputs()
    if (len(answers) != 100 or fingerprint != reference["source_sha256"]
            or hash_file(frozen) != reference["prediction_sha256"]
            or texts != [row["report"] for _, row in answers]):
        raise ValueError("Source or prediction mismatch")
    stages, _ = overlay(texts, json.loads(frozen.read_text())["binary"])
    base = stages["angle_nipple"]
    if score(answers, base)[0] != reference["metrics"]["angle_nipple"]:
        raise ValueError("P1.15 mismatch")
    features = [cues(text) for text in texts]
    results = {}
    for name, selected in ARMS.items():
        predictions = simulate(base, features, selected)
        metrics, errors = score(answers, predictions)
        corrected, added = [], []
        for (line, row), before, after in zip(answers, base, predictions):
            if before[NORMAL] != after[NORMAL]:
                (corrected if after[NORMAL] == row[NORMAL] else added).append(line)
        results[name] = dict(normal=metrics[NORMAL], overall=metrics["ALL"],
                             corrected=corrected, added=added,
                             remaining=[e for e in errors if e[1] == NORMAL])
        print(name, metrics[NORMAL], metrics["ALL"]["f1"], len(corrected), len(added))
    controls = [[line, row[NORMAL], pred[NORMAL], sorted(flags)]
                for (line, row), pred, flags in zip(answers, base, features)
                if not any(row[k] for k in DISEASES)]
    dest = Path(mkdtemp(prefix="normal-", dir=BASE))
    (dest / "analysis.json").write_text(json.dumps(dict(
        source_sha256=fingerprint, prediction_sha256=reference["prediction_sha256"],
        controls=controls, results=results), indent=2) + "\n")
    print(dest, len(controls))
    for _, actual, predicted, flags in controls:
        print(actual, predicted, flags)


if __name__ == "__main__":
    run()
