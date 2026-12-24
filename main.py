"""Offline operator and worker CLI."""
import argparse
import csv
import json
import time
import uuid
from contextlib import closing
from pathlib import Path

from cxr_samples import prepare_samples
from dataset_audit import audit
from evaluation import evaluate_snapshot
from fixtures import CASES, synthetic_package
from knowledge import load_package, publish, retire
from physician import prepare
from pipeline import MODES, control, create_job, run, summary
from rule_mining import backtest, mine
from storage import DATASET_ROLES, Store
from validation_freeze import freeze, verify, worker_profile


def demo(root, count=6):
    store = Store(root)
    fixture = store.root / f"synthetic-{uuid.uuid4().hex}.csv"
    with fixture.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_key", "report"])
        for index in range(count):
            report = CASES[index % len(CASES)][0]
            if count > len(CASES):
                report += f"\nComparison: Synthetic record {index + 1}."
            writer.writerow((f"{index:06}", report))
    dataset = store.import_data(fixture, "source_key", "report")
    with closing(store.connect()) as db:
        package = publish(db, synthetic_package(), "synthetic-fixtures")
    job_id = create_job(store, dataset["dataset_id"], package, "full", {"adapter": "fixed"}, chunk_size=1000)
    run(store, job_id)
    return job_id


def worker(store):
    while True:
        with closing(store.connect()) as db:
            jobs = db.execute("""SELECT id FROM jobs WHERE status IN ('PENDING','RUNNING')
                ORDER BY created""").fetchall()
        for job in jobs:
            try:
                run(store, job["id"])
            except (OSError, ValueError, RuntimeError) as exc:
                with closing(store.connect()) as db, db:
                    db.execute("""UPDATE jobs SET status='FAILED',error=? WHERE id=? AND status IN
                                ('PENDING','RUNNING')""", (type(exc).__name__, job["id"]))
        time.sleep(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("work"))
    commands = parser.add_subparsers(dest="command", required=True)
    samples = commands.add_parser("prepare-cxr-samples")
    samples.add_argument("reports", type=Path)
    samples.add_argument("draft", type=Path)
    physician = commands.add_parser("prepare-physician")
    physician.add_argument("path", type=Path)
    commands.add_parser("audit-datasets", help="Report aggregate duplicate and mapping risks")
    importer = commands.add_parser("import")
    importer.add_argument("path")
    importer.add_argument("--key", default="source_key")
    importer.add_argument("--text", default="report")
    importer.add_argument("--role", choices=DATASET_ROLES, default="development",
                          help="Reserve holdout inputs without enabling development jobs")
    publisher = commands.add_parser("publish")
    publisher.add_argument("path")
    publisher.add_argument("--publisher", required=True)
    retirement = commands.add_parser("retire")
    retirement.add_argument("package")
    job = commands.add_parser("create")
    job.add_argument("dataset")
    job.add_argument("package")
    job.add_argument("--mode", choices=MODES, default="rule-only")
    job.add_argument("--model", type=Path)
    for name in ("freeze-job", "verify-job"):
        command = commands.add_parser(name)
        command.add_argument("job")
        if name == "verify-job":
            command.add_argument("freeze_id")
    for name in ("run", "status", "pause", "resume", "cancel", "export", "evaluate"):
        command = commands.add_parser(name)
        command.add_argument("job")
        if name in ("export", "evaluate"):
            command.add_argument("path")
        if name == "run":
            command.add_argument("--freeze-id")
        if name == "evaluate":
            command.add_argument("--physician", action="store_true")
        if name == "export":
            command.add_argument("--finding")
    commands.add_parser("worker")
    mining = commands.add_parser("mine")
    mining.add_argument("dataset")
    replay = commands.add_parser("backtest")
    replay.add_argument("dataset")
    replay.add_argument("package")
    sample = commands.add_parser("demo")
    sample.add_argument("--count", type=int, default=6)
    args = parser.parse_args()
    store = Store(args.root)
    match args.command:
        case "prepare-cxr-samples":
            value = prepare_samples(store, args.reports, args.draft)
        case "prepare-physician":
            value = prepare(store, args.path)
        case "audit-datasets":
            value = audit(store)
        case "import":
            value = store.import_data(args.path, args.key, args.text, role=args.role)
        case "publish":
            with closing(store.connect()) as db:
                value = publish(db, load_package(args.path), args.publisher)
        case "retire":
            with closing(store.connect()) as db:
                retire(db, args.package)
            value = {"status": "RETIRED", "package": args.package}
        case "create":
            model = json.loads(args.model.read_text(encoding="utf-8")) if args.model else None
            value = create_job(store, args.dataset, args.package, args.mode, model)
        case "freeze-job":
            value = dict(freeze_id=freeze(store.root, worker_profile(store, args.job)))
        case "verify-job":
            verify(store.root, args.freeze_id, worker_profile(store, args.job))
            value = dict(verified=True, freeze_id=args.freeze_id)
        case "run":
            if args.freeze_id is not None:
                verify(store.root, args.freeze_id, worker_profile(store, args.job))
            started = time.perf_counter()
            before = summary(store, args.job)["counts"].get("reports", 0)
            run(store, args.job)
            value = summary(store, args.job)
            elapsed = time.perf_counter() - started
            count = value["counts"].get("reports", 0) - before
            value.update(elapsed_seconds=elapsed, new_reports=count, reports_per_second=count / elapsed)
        case "status":
            value = summary(store, args.job)
        case "pause" | "resume" | "cancel":
            control(store, args.job, args.command)
            value = summary(store, args.job)
        case "export":
            value = store.export(args.job, args.path, args.finding)
        case "evaluate":
            value = evaluate_snapshot(store, args.job, args.path, physician=args.physician)
        case "demo":
            value = summary(store, demo(args.root, args.count))
        case "mine":
            value = str(mine(store, args.dataset))
        case "backtest":
            value = backtest(store, args.dataset, load_package(args.package))
        case "worker":
            worker(store)
            return
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
