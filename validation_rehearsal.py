"""Offline synthetic validation rehearsal. Never accepts an existing dataset or job."""
import csv
import json
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import mkdtemp

from openpyxl import load_workbook

from core import canonical, digest
from dataset_audit import audit
from evaluation import CATEGORIES, evaluate_snapshot
from evaluation_export import export_differences
from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run, summary
from storage import Store, hash_file
from validation_freeze import freeze, verify, worker_profile

# Deliberately include disagreements. These labels test accounting, not clinical accuracy.
SCENARIOS = (
    ("Alpha is present.", "POSITIVE", "MATCH"),
    ("No alpha.", "NEGATIVE", "MATCH"),
    ("Possible alpha.", "POSITIVE", "OTHER"),
    ("Alpha detected.", "POSITIVE", "MATCH"),
    ("Alpha is present. No alpha.", "NEGATIVE", "NEEDS_REVIEW"),
    ("Alpha is present.", "NEGATIVE", "FP"),
    ("No alpha.", "POSITIVE", "FN"),
    ("No interval change in alpha.", "POSITIVE", "INFERENCE_FAILED"),
)
COUNT = 512


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def register(store, name, rows, role="development"):
    path = store.root / f"{name}.csv"
    with path.open("x", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["source_key", "report"])
        out.writerows(rows)
    return store.import_data(path, "source_key", "report", role=role, shard_size=128)


def inputs():
    for i in range(COUNT):
        sentence = SCENARIOS[i % len(SCENARIOS)][0]
        beta = "Beta is present." if i % 2 else "No beta."
        yield str(i), f"Findings: {sentence} {beta}\nComparison: Synthetic fixture {i}."


def reference(root, dataset):
    """Produce the separate gold file after the prediction snapshot is committed."""
    gold = root / "synthetic-gold.csv"
    expected = {"alpha": {}, "beta": {}}
    with gold.open("x", encoding="utf-8", newline="") as f:
        out = csv.writer(f)
        out.writerow(["report_id", "finding_id", "label"])
        for i in range(COUNT):
            rid = digest(canonical([dataset, str(i)]))
            _, alpha, category = SCENARIOS[i % len(SCENARIOS)]
            out.writerow([rid, "alpha", alpha])
            out.writerow([rid, "beta", "POSITIVE" if i % 2 else "NEGATIVE"])
            expected["alpha"][rid] = category
            expected["beta"][rid] = "MATCH"
    return gold, expected


def verify_excel(path, finding, expected, report):
    with closing(load_workbook(path, read_only=True)) as book:
        require(len(book.sheetnames) == 10, "SHEET_COUNT_MISMATCH")
        meta = dict(list(book["評估快照"].values)[1:])
        require(meta["明細病徵"] == finding and all(meta[k] == v for k, v in report["snapshot"].items()),
                "EXCEL_SNAPSHOT_MISMATCH")
        rows = list(book["逐欄比較"].values)[1:]
        require(len(rows) == len(expected) and all(r[1] == finding for r in rows)
                and {r[0]: r[5] for r in rows} == expected, "EXCEL_COMPARISON_MISMATCH")
        distribution = list(book["各病徵分布"].values)[1:]
        require(distribution == [(k, v["n"], *[v["categories"][c] for c in CATEGORIES])
                                 for k, v in report["findings"].items()], "EXCEL_TOTAL_MISMATCH")
        for code, title in CATEGORIES.items():
            if code != "MATCH":
                sheet = f"{code} {title}" if code in ("FP", "FN") else title
                require(list(book[sheet].values)[1:] == [r for r in rows if r[5] == code],
                        "EXCEL_EXCEPTION_MISMATCH")


def synthetic_split():
    # Synthetic patient keys and integer study days, separate from inference inputs.
    return {"dev": ("patient-dev", 0),
            **{str(i): (f"patient-{i}", 1) for i in range(COUNT)}}


def mock_approval(scope):
    """Fixture only. No authority to approve an independent validation."""
    return {"decision": "approved-synthetic", "scope": digest(canonical(scope))}


def _run_exercise(store, target, identity, split, approval):
    manifest = json.loads(store.job(target)["manifest"])
    scope = dict(job=target, dataset=manifest["dataset_hash"], freeze=identity, split=split)
    require(approval == {"decision": "approved-synthetic", "scope": digest(canonical(scope))},
            "SYNTHETIC_APPROVAL_REQUIRED")
    require(set(split) == {"dev", *(str(i) for i in range(COUNT))}, "SPLIT_KEYS")
    for patient, day in split.values():
        require(isinstance(patient, str) and patient.strip() and type(day) is int, "SPLIT_METADATA")
    dev_patient, cutoff = split["dev"]
    for key, (patient, day) in split.items():
        if key != "dev":
            require(patient.strip() != dev_patient.strip(), "PATIENT_OVERLAP")
            require(day > cutoff, "TIME_OVERLAP")
    profile = worker_profile(store, target)
    verify(store.root, identity, profile)
    require(profile["adapter"] == "fixed", "FIXED_ONLY")
    run(store, target)
    verify(store.root, identity, worker_profile(store, target))
    return store.snapshot(target)


def rehearse(parent):
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(mkdtemp(prefix="synthetic-validation-", dir=parent))
    store = Store(root)
    development = register(store, "development", [("dev", "Findings: No alpha.")])
    reserved = register(store, "reserved", [("reserved", "Findings: Synthetic isolation check.")], "holdout")
    rows = list(inputs())
    batch = register(store, "exercise", rows)
    require([key for key, _ in rows] == [str(i) for i in range(COUNT)], "EXERCISE_KEYS")
    risk = audit(store)
    require(risk["status"] == "NO_DUPLICATES" and risk["reports"] == COUNT + 2, "AUDIT_FAILED")
    package = synthetic_package()
    phrase = "Alpha detected"
    package["findings"]["alpha"]["model_evidence_patterns"] = {"POSITIVE": phrase}
    replies = {text: [dict(finding_id="alpha", label="POSITIVE", start=text.index(phrase),
                           end=text.index(phrase) + len(phrase))]
               for _, text in inputs() if phrase in text}
    beta = synthetic_package("beta")
    package["findings"].update(beta["findings"])
    package["rules"].extend(dict(rule, id="beta-" + rule["id"]) for rule in beta["rules"])
    with closing(store.connect()) as db:
        fingerprint = publish(db, package, "synthetic-test")

    def job(data):
        return create_job(store, data["dataset_id"], fingerprint, "full",
                          {"adapter": "fixed", "replies": replies}, chunk_size=64)

    try:
        job(reserved)
    except ValueError as error:
        if str(error) != "DEVELOPMENT_DATASET_REQUIRED":
            raise
    else:
        raise ValueError("HOLDOUT_ACCESS_ALLOWED")
    template = job(development)
    identity = freeze(root, worker_profile(store, template))
    run(store, template)
    target = job(batch)
    split = synthetic_split()
    scope = dict(job=target, dataset=digest(canonical(batch)), freeze=identity, split=split)
    approval = mock_approval(scope)
    snapshot = _run_exercise(store, target, identity, split, approval)
    require(snapshot[0]["status"] == "COMPLETED", "INCOMPLETE_JOB")
    counts = summary(store, target)["counts"]
    cases = COUNT // len(SCENARIOS)
    require(counts.get("reason:MODEL_EVIDENCE_SUPPORTED") == cases
            and counts.get("reason:MODEL_RETRY_EXHAUSTED") == cases
            and counts.get("model_failed_attempts") == 2 * cases
            and counts.get("model_requests") == 3 * cases, "MODEL_PATH_MISMATCH")
    gold, expected = reference(root, batch["dataset_id"])
    report = evaluate_snapshot(store, target, gold, snapshot=snapshot)
    require(report["matched_rows"] == report["gold_rows"] == 2 * COUNT
            and not report["extra_rows"] and not report["missing_rows"], "KEY_MISMATCH")
    require(report["exact_reports"] == Counter(expected["alpha"].values())["MATCH"], "EXACT_MISMATCH")
    report_path = root / "evaluation.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    saved = json.loads(report_path.read_text())
    outputs = [report_path, gold]
    for finding, cases in expected.items():
        require(Counter(saved["findings"][finding]["categories"]) == Counter(cases.values()),
                "CATEGORY_MISMATCH")
        path = root / f"{finding}-differences.xlsx"
        export_differences(store, snapshot, report, gold, finding, path)
        verify_excel(path, finding, cases, saved)
        outputs.append(path)
    result = dict(status="PASS", synthetic_only=True, adapter="fixed", holdout_access="rejected",
                  mock_approval=approval, audit=risk, freeze_id=identity, job=target, reports=COUNT, exact=report["exact_reports"],
                  categories=report["overall"]["categories"], worker=counts,
                  sha256={p.name: hash_file(p) for p in outputs})
    (root / "rehearsal.json").write_text(json.dumps(result, indent=2))
    return root


if __name__ == "__main__":
    print(rehearse(Path(__file__).resolve().parent / "work") / "rehearsal.json")
