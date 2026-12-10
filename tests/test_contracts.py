import csv
import json
from contextlib import closing

import pyarrow.parquet as pq
import pytest

from fixtures import CASES, synthetic_package
from inference import validate_reply
from knowledge import publish, retrieve
from main import demo
from pipeline import control, create_job, run, summary
from rule_mining import mine
from storage import Store

from core import classify_rules


def test_500_synthetic(tmp_path):
    job = demo(tmp_path, 500)
    store = Store(tmp_path)
    rows = list(store.results(job))
    assert len(rows) == 500
    assert len({row["report_id"] for row in rows}) == 500
    assert [r["label"] for r in rows] == [CASES[i % len(CASES)][1] for i in range(500)]
    package = synthetic_package("beta")
    assert classify_rules("Findings: β. Beta is present.", package)["beta"]["evidence"][0]["start"] == 13
    manifest = json.loads(store.job(job)["manifest"])
    candidates = json.loads(mine(store, manifest["dataset_id"]).read_text(encoding="utf-8"))
    assert candidates["status"] == "CANDIDATE"
    assert candidates["patterns"][0]["count"] > 1
    store.export(job, tmp_path / "result.parquet")
    assert pq.ParquetFile(tmp_path / "result.parquet").metadata.num_rows == 500
    store.export(job, tmp_path / "result.xlsx", "alpha")


def test_import_keeps_distinct_ids_and_zeroes(tmp_path):
    store = Store(tmp_path)
    csv_file = tmp_path / "input.csv"
    csv_file.write_text("id,report\n001,test\n1,test\n001,again\n2,\n", encoding="utf-8")
    data = store.import_data(csv_file, "id", "report", shard_size=2)
    rows = pq.read_table(store.root / data["shards"][0]["path"]).to_pylist()
    assert [r["source_key"] for r in rows] == ["001", "1"]
    assert len({r["report_id"] for r in rows}) == 2
    assert rows[0]["content_hash"] == rows[1]["content_hash"]
    assert data["errors"] == {"DUPLICATE_SOURCE_KEY": 1, "EMPTY_OR_NON_TEXT_REPORT": 1}


def test_model_alignment_and_review_gate():
    package = synthetic_package()
    package["findings"]["beta"] = package["findings"]["alpha"]
    reply = [{"finding_id": "beta", "label": "NEGATIVE", "start": 0, "end": 7},
             {"finding_id": "alpha", "label": "NOT_MENTIONED", "start": None, "end": None}]
    rows = validate_reply(reply, ["alpha", "beta"], "No beta.", package)
    assert rows["beta"]["candidate_label"] == "NEGATIVE"
    assert rows["beta"]["decision_status"] == "NEEDS_REVIEW"
    with pytest.raises(ValueError, match="MODEL_TARGET_MISSING"):
        validate_reply(reply[:1], ["alpha", "beta"], "No beta.", package)
    with pytest.raises(ValueError, match="MODEL_TARGET_MISMATCH"):
        validate_reply([reply[0], reply[0]], ["alpha", "beta"], "No beta.", package)


def test_pause_resume_and_version_lock(tmp_path):
    store = Store(tmp_path)
    path = tmp_path / "sample.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([["id", "report"], ["001", "Findings: No alpha."]])
    dataset = store.import_data(path, "id", "report")
    with closing(store.connect()) as db:
        package = publish(db, synthetic_package(), "fixture")
        assert len(retrieve(db, package, ["alpha"])["alpha"]) == 3
    job = create_job(store, dataset["dataset_id"], package, "rule-only")
    control(store, job, "pause")
    run(store, job)
    assert not list(store.results(job))
    assert store.export(job, tmp_path / "partial.csv")["incomplete"]
    control(store, job, "resume")
    run(store, job)
    assert summary(store, job)["counts"]["reports"] == 1
    with closing(store.connect()) as db, db:
        db.execute("UPDATE datasets SET manifest=manifest||' '")
    with pytest.raises(ValueError, match="LOCKED_FINGERPRINT_MISMATCH"):
        run(store, job)


def test_second_package_and_semantically_supported_model_result(tmp_path):
    store = Store(tmp_path)
    report = "Findings: Beta is seen."
    path = tmp_path / "sample.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([["id", "report"], ["001", report]])
    data = store.import_data(path, "id", "report")
    second = synthetic_package("beta")
    second["findings"]["beta"]["model_evidence_patterns"] = {"POSITIVE": "beta is seen"}
    second["derived"] = {"synthetic_normal": {"assertion": "all_absent", "inputs": ["beta"]}}
    with closing(store.connect()) as db:
        package = publish(db, second, "fixture")
    model = {"adapter": "fixed", "replies": {report: [
        {"finding_id": "beta", "label": "POSITIVE", "start": 10, "end": 22}
    ]}}
    job = create_job(store, data["dataset_id"], package, "full", model)
    run(store, job)
    rows = {row["finding_id"]: row for row in store.results(job)}
    assert rows["beta"]["source"] == "MODEL"
    assert rows["beta"]["label"] == "POSITIVE"
    assert rows["synthetic_normal"]["label"] == "NEGATIVE"
