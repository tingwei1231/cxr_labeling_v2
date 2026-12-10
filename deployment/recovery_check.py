"""Compare forced process exits with a no-fault synthetic control."""
import argparse
import csv
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixtures import CASES, synthetic_package
from knowledge import publish
from pipeline import create_job, run
from storage import Store

PHASES = ("RULE_BEFORE_COMMIT", "RULE_AFTER_COMMIT", "FINAL_BEFORE_COMMIT", "FINAL_AFTER_COMMIT")


def values(store, job):
    return {(r["report_id"], r["finding_id"]): (r["label"], r["decision_status"], r["reason_code"],
                                                         r["candidate_label"], r["evidence"])
            for r in store.results(job)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--child", nargs=2)
    args = parser.parse_args()
    store = Store(args.root)
    if args.child:
        job, target = args.child
        def crash(phase):
            if phase == target:
                os._exit(72)
        run(store, job, fault=crash)
        return
    source = store.root / "synthetic-recovery.csv"
    with source.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["key", "report"])
        writer.writerows((str(index), CASES[index % len(CASES)][0]) for index in range(args.count))
    dataset = store.import_data(source, "key", "report")
    with closing(store.connect()) as db:
        package = publish(db, synthetic_package(), "fixture")
    settings = dict(adapter="fixed", replies={
        CASES[6][0]: [dict(finding_id="alpha", label="POSITIVE", start=9, end=25)]
    })
    control = create_job(store, dataset["dataset_id"], package, "full", settings)
    recovered = create_job(store, dataset["dataset_id"], package, "full", settings)
    run(store, control)
    for phase in PHASES:
        child = subprocess.run([sys.executable, __file__, str(args.root), "--child", recovered, phase], check=False)
        if child.returncode != 72:
            raise RuntimeError(f"crash hook not reached: {phase} ({child.returncode})")
        # Advance only the crashed process's synthetic lease rather than waiting ten minutes.
        with closing(store.connect()) as db, db:
            db.execute("UPDATE units SET expires=0 WHERE job_id=? AND owner IS NOT NULL", (recovered,))
    run(store, recovered)
    expected, actual = values(store, control), values(store, recovered)
    if len(expected) != args.count or actual != expected or sum(1 for _ in store.results(recovered)) != args.count:
        raise RuntimeError("RECOVERY_RESULTS_DIFFER")
    if store.job(recovered)["status"] != "COMPLETED":
        raise RuntimeError("RECOVERY_JOB_NOT_COMPLETE")
    print(f"{args.count} reports; {len(PHASES)} forced process exits; zero missing, duplicate or differing results")


if __name__ == "__main__":
    main()
