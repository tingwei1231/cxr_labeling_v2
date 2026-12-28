"""Exercise the local Gemma endpoint through a new synthetic-only job."""
import argparse
import json
from contextlib import closing
from http.client import HTTPException
from tempfile import TemporaryDirectory

from fixtures import synthetic_package
from gb10_check import fetch
from knowledge import publish
from pipeline import create_job, run, summary
from storage import Store
from validation_rehearsal import register

MODEL = "gemma-4-26b-a4b-it"


def smoke(port=8000, clause_offsets=False):
    try:
        fetch("127.0.0.1", port, "/health")
        models = json.loads(fetch("127.0.0.1", port, "/v1/models"))["data"]
        if not any(item["id"] == MODEL for item in models):
            return dict(status="BLOCKED", reason="MODEL_NAME_MISMATCH")
    except (OSError, HTTPException, KeyError, TypeError, ValueError):
        return dict(status="BLOCKED", reason="SERVICE_UNAVAILABLE")

    model = dict(adapter="local", engine="vllm", model=MODEL,
                 endpoint=f"http://127.0.0.1:{port}/v1/chat/completions",
                 model_revision="unverified", tokenizer_revision="unverified",
                 quantization="unverified", max_report_chars=3000,
                 generation=dict(temperature=0, max_tokens=256,
                                 chat_template_kwargs={"enable_thinking": False}))
    if clause_offsets:
        model["clause_offsets"] = True
    with TemporaryDirectory(prefix="gb10-synthetic-") as directory:
        store = Store(directory)
        batch = register(store, "smoke", [("1", "Findings: No alpha."),
                                          ("2", "Findings: Alpha detected.")])
        package = synthetic_package()
        package["findings"]["alpha"]["model_evidence_patterns"] = {"POSITIVE": "Alpha detected"}
        with closing(store.connect()) as db:
            fingerprint = publish(db, package, "synthetic-smoke")
        job = create_job(store, batch["dataset_id"], fingerprint, "full", model)
        run(store, job)
        stats = summary(store, job)
        counts = stats["counts"]
        passed = (stats["status"] == "COMPLETED" and counts.get("reports") == 2
                  and counts.get("model_requests") == 1
                  and counts.get("reason:MODEL_EVIDENCE_SUPPORTED") == 1)
        return dict(status="PASS" if passed else "FAIL", synthetic_only=True,
                    reports=counts.get("reports", 0), requests=counts.get("model_requests", 0),
                    evidence_supported=counts.get("reason:MODEL_EVIDENCE_SUPPORTED", 0),
                    failed_attempts=counts.get("model_failed_attempts", 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clause-offsets", action="store_true")
    args = parser.parse_args()
    result = smoke(clause_offsets=args.clause_offsets)
    result["clause_offsets"] = args.clause_offsets
    print(json.dumps(result))
    raise SystemExit(0 if result["status"] == "PASS" else 1)
