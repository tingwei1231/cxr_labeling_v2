"""Version-locked, resumable classification worker."""
import json
import time
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime

import pyarrow.parquet as pq

from core import canonical, classify_rules, derive, digest, result
from dataset_audit import validate_mapping
from inference import PROMPT, request, validate_model, validate_reply
from knowledge import representative_examples, retrieve
from storage import RESULT_SCHEMA, development_manifest, now, write_parquet

VERSIONS = {"preprocessing": "sections/1", "validator": "review-gate/2",
            "pipeline": "chunk/2", "prompt": digest(PROMPT)}
MODES = ("rule-only", "full", "benchmark")
LEASE_SECONDS = 600


def schema_hash(package):
    return digest(canonical([package["findings"], package.get("derived", {})]))


def check_mapping(data, package):
    validate_mapping(data["mapping"]["key"], data["mapping"]["body"], "development",
                     package["findings"].keys() | package.get("derived", {}).keys())


def create_job(store, dataset_id, package_hash, mode, model=None, chunk_size=1000):
    if mode not in MODES or chunk_size < 1:
        raise ValueError("INVALID_JOB_SETTINGS")
    model = model or {}
    if mode != "rule-only":
        validate_model(model)
    elif model:
        raise ValueError("RULE_ONLY_HAS_NO_MODEL")
    job_id = uuid.uuid4().hex
    with closing(store.connect()) as db, db:
        dataset = db.execute("SELECT manifest FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        lookup = db.execute("SELECT payload FROM packages WHERE hash=? AND status='PUBLISHED'",
                            (package_hash,)).fetchone()
        if not dataset or not lookup:
            raise ValueError("DATASET_OR_PUBLISHED_PACKAGE_REQUIRED")
        data = development_manifest(dataset["manifest"])
        package = json.loads(lookup["payload"])
        if digest(lookup["payload"]) != package_hash:
            raise ValueError("PACKAGE_HASH_MISMATCH")
        check_mapping(data, package)
        manifest = dict(mode=mode, dataset_hash=digest(dataset["manifest"]), dataset_id=dataset_id,
                        package_hash=package_hash, schema_hash=schema_hash(package),
                        model=model, chunk_size=chunk_size, versions=VERSIONS)
        stamp = now()
        db.execute("INSERT INTO jobs VALUES (?, ?, 'PENDING', ?, ?, NULL)",
                   (job_id, canonical(manifest), stamp, stamp))
        unit = 0
        for shard in data["shards"]:
            for start in range(0, shard["rows"], chunk_size):
                db.execute("INSERT INTO units(job_id,unit,shard,offset,size) VALUES (?,?,?,?,?)",
                           (job_id, unit, shard["path"], start, min(chunk_size, shard["rows"] - start)))
                unit += 1
    return job_id


def control(store, job_id, action):
    transitions = {
        "pause": ("PAUSED", ("PENDING", "RUNNING")),
        "resume": ("PENDING", ("PAUSED", "FAILED")),
        "cancel": ("CANCELLED", ("PENDING", "RUNNING", "PAUSED", "FAILED")),
    }
    state, allowed = transitions[action]
    with closing(store.connect()) as db, db:
        placeholders = ",".join("?" for _ in allowed)
        if not db.execute(f"UPDATE jobs SET status=?,updated=?,error=NULL WHERE id=? AND status IN ({placeholders})",
                          (state, now(), job_id, *allowed)).rowcount:
            raise ValueError("INVALID_JOB_TRANSITION")


def load_locked(store, job_id):
    manifest = json.loads(store.job(job_id)["manifest"])
    with closing(store.connect()) as db:
        dataset = db.execute("SELECT manifest FROM datasets WHERE id=?", (manifest["dataset_id"],)).fetchone()[0]
        package = db.execute("SELECT payload FROM packages WHERE hash=?", (manifest["package_hash"],)).fetchone()[0]
        commits = db.execute("SELECT * FROM commits WHERE job_id=?", (job_id,)).fetchall()
    package_value = json.loads(package)
    if (manifest["versions"] != VERSIONS or digest(dataset) != manifest["dataset_hash"] or
            digest(package) != manifest["package_hash"] or
            schema_hash(package_value) != manifest["schema_hash"]):
        raise ValueError("LOCKED_FINGERPRINT_MISMATCH")
    data = development_manifest(dataset)
    check_mapping(data, package_value)
    return manifest, data, package_value, commits


def claim(store, job_id):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job["status"] not in ("RUNNING", "PENDING"):
            return None
        unit = db.execute("""
            SELECT u.* FROM units u WHERE u.job_id=? AND NOT EXISTS
            (SELECT 1 FROM commits c WHERE c.job_id=u.job_id AND c.unit=u.unit AND c.stage='FINAL')
            ORDER BY u.unit LIMIT 1
            """, (job_id,)).fetchone()
        if unit is None:
            db.execute("UPDATE jobs SET status='COMPLETED',updated=? WHERE id=?", (now(), job_id))
            return None
        if unit["expires"] is not None and unit["expires"] > time.time():
            return None
        owner = uuid.uuid4().hex
        expires = time.time() + LEASE_SECONDS
        generation = unit["generation"] + 1
        db.execute("UPDATE units SET owner=?,expires=?,generation=? WHERE job_id=? AND unit=?",
                   (owner, expires, generation, job_id, unit["unit"]))
        db.execute("UPDATE jobs SET status='RUNNING',updated=? WHERE id=?", (now(), job_id))
        return dict(unit) | dict(owner=owner, generation=generation, expires=expires)


def renew(store, unit):
    current = time.time()
    # Reserve enough lease time for both attempts without a write per report.
    if unit["expires"] - current > 180:
        return
    expires = current + LEASE_SECONDS
    with closing(store.connect()) as db, db:
        if not db.execute("""
            UPDATE units SET expires=? WHERE job_id=? AND unit=? AND owner=? AND generation=? AND expires>?
            """, (expires, unit["job_id"], unit["unit"], unit["owner"],
                  unit["generation"], current)).rowcount:
            raise ValueError("LEASE_LOST")
    unit["expires"] = expires


def commit(store, unit, stage, rows, stats, fault):
    job_id, number = unit["job_id"], unit["unit"]
    path = store.root / "results" / job_id / stage.lower() / f"{number}-{unit['generation']}.parquet"
    checksum = write_parquet(path, rows, RESULT_SCHEMA)
    fault(f"{stage}_BEFORE_COMMIT")
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("""
            SELECT 1 FROM units WHERE job_id=? AND unit=? AND owner=? AND generation=? AND expires>?
            """, (job_id, number, unit["owner"], unit["generation"], time.time())).fetchone()
        status = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()[0]
        if not active or status == "CANCELLED":
            raise ValueError("LEASE_LOST_OR_CANCELLED")
        db.execute("INSERT INTO commits VALUES (?,?,?,?,?,?,?,?)",
                   (job_id, number, stage, path.relative_to(store.root).as_posix(), checksum,
                    len(rows), canonical(stats), now()))
        if stage == "FINAL":
            db.execute("UPDATE units SET owner=NULL,expires=NULL WHERE job_id=? AND unit=?", (job_id, number))
    fault(f"{stage}_AFTER_COMMIT")


def reports_for(path, offset, size):
    result_rows = []
    position = 0
    for batch in pq.ParquetFile(path).iter_batches(batch_size=1000):
        end = position + batch.num_rows
        if end > offset:
            start = max(0, offset - position)
            length = min(batch.num_rows - start, size - len(result_rows))
            result_rows.extend(batch.slice(start, length).to_pylist())
        if len(result_rows) == size:
            break
        position = end
    if len(result_rows) != size:
        raise ValueError("UNIT_INPUT_COUNT_MISMATCH")
    return result_rows


def quarantine_superseded_attempts(store, unit):
    job = unit["job_id"]
    number = unit["unit"]
    folder = store.root / "results" / job
    with closing(store.connect()) as db:
        registered = {row[0] for row in db.execute(
            "SELECT path FROM commits WHERE job_id=? AND unit=?", (job, number))}
    for stage in ("rule", "final"):
        for path in (folder / stage).glob(f"{number}-*"):
            generation = path.stem.rsplit("-", 1)[-1]
            if (not generation.isdigit() or int(generation) >= unit["generation"] or
                    path.relative_to(store.root).as_posix() in registered):
                continue
            destination = folder / "quarantine" / stage / path.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.replace(destination)
            except FileNotFoundError:
                continue


def bind(decisions, report, manifest, package, job_id, elapsed):
    return [dict(decision, job_id=job_id, report_id=report["report_id"], finding_id=finding,
                 model_revision=manifest["model"].get("model_revision"),
                 rule_version=package["version"], prompt_version=manifest["versions"]["prompt"],
                 processing_ms=elapsed)
            for finding, decision in decisions.items()]


def stage_a(db, reports, manifest, package, job_id):
    execution = digest(canonical({key: manifest[key] for key in ("mode", "package_hash", "schema_hash",
                                                               "model", "versions")}))
    rows, stats = [], Counter()
    for report in reports:
        started = time.perf_counter()
        key = digest(canonical([report["content_hash"], execution]))
        cached = db.execute("SELECT payload FROM cache WHERE key=?", (key,)).fetchone()
        if cached:
            decisions = json.loads(cached[0])
            stats["cache_completed"] += 1
        else:
            decisions = classify_rules(report["text"], package)
            derived = [derive(policy, decisions) for policy in package.get("derived", {}).values()]
            if all(row["label"] is not None for row in [*decisions.values(), *derived]):
                stats["rule_completed"] += 1
                db.execute("INSERT OR IGNORE INTO cache VALUES (?,?)", (key, canonical(decisions)))
        stats["rule_resolved_findings"] += sum(row["label"] is not None for row in decisions.values())
        rows.extend(bind(decisions, report, manifest, package, job_id, (time.perf_counter() - started) * 1000))
    return rows, stats


def stage_b_c(store, unit, reports, rows, manifest):
    with closing(store.connect()) as db:
        package = json.loads(db.execute("SELECT payload FROM packages WHERE hash=?",
                                       (manifest["package_hash"],)).fetchone()[0])
        contexts = retrieve(db, manifest["package_hash"], package["findings"])
    model = manifest["model"]
    grouped = {}
    for row in rows:
        grouped.setdefault(row["report_id"], []).append(row)
    stats = Counter()
    for report in reports:
        pending = [row for row in grouped[report["report_id"]] if row["decision_status"] == "UNRESOLVED"]
        if not pending or manifest["mode"] == "rule-only":
            continue
        renew(store, unit)
        targets = [row["finding_id"] for row in pending]
        started = time.perf_counter()
        if len(report["text"]) > model.get("max_report_chars", 32768):
            decisions = {finding: result(reason="CONTEXT_LIMIT", source="MODEL", review=True) for finding in targets}
        else:
            stats["model_reports"] += 1
            context = {target: {"rules": contexts[target]} for target in targets}
            if model.get("retrieve_examples", False):
                with closing(store.connect()) as db:
                    for target in targets:
                        context[target]["examples"] = representative_examples(
                            db, manifest["package_hash"], target, report["text"])
            for _ in range(2):
                stats["model_requests"] += 1
                try:
                    reply = request(model, report["text"], targets, context)
                    decisions = validate_reply(reply, targets, report["text"], package)
                    break
                except (ValueError, OSError, TypeError, KeyError, IndexError):
                    stats["model_failed_attempts"] += 1
            else:
                decisions = {finding: result(reason="MODEL_RETRY_EXHAUSTED", source="MODEL", review=True)
                             for finding in targets}
        elapsed = (time.perf_counter() - started) * 1000
        for row in pending:
            row.update(decisions[row["finding_id"]])
            row["processing_ms"] += elapsed
    return stats


def append_derived(rows, reports, manifest, package, job_id):
    policies = package.get("derived", {})
    if not policies:
        return
    grouped = {}
    for row in rows:
        grouped.setdefault(row["report_id"], {})[row["finding_id"]] = row
    for report in reports:
        decisions = {key: derive(policy, grouped[report["report_id"]]) for key, policy in policies.items()}
        rows.extend(bind(decisions, report, manifest, package, job_id, 0.0))


def run(store, job_id, fault=lambda stage: None, max_units=None):
    manifest, dataset, package, commits = load_locked(store, job_id)
    verified_inputs = {shard["path"]: store.checked_path(shard) for shard in dataset["shards"]}
    for row in commits:
        store.checked_path(row)
    processed = 0
    while max_units is None or processed < max_units:
        unit = claim(store, job_id)
        if unit is None:
            break
        try:
            quarantine_superseded_attempts(store, unit)
            reports = reports_for(verified_inputs[unit["shard"]], unit["offset"], unit["size"])
            with closing(store.connect()) as db:
                prior = db.execute("SELECT * FROM commits WHERE job_id=? AND unit=? AND stage='RULE'",
                                   (job_id, unit["unit"])).fetchone()
            if prior:
                rows = pq.read_table(store.checked_path(prior)).to_pylist()
                stats = Counter(json.loads(prior["stats"]))
            else:
                with closing(store.connect()) as db, db:
                    rows, stats = stage_a(db, reports, manifest, package, job_id)
                commit(store, unit, "RULE", rows, stats, fault)
            stats.update(stage_b_c(store, unit, reports, rows, manifest))
            append_derived(rows, reports, manifest, package, job_id)
            required = package["findings"].keys() | package.get("derived", {}).keys()
            expected = {(report["report_id"], finding) for report in reports for finding in required}
            actual = {(row["report_id"], row["finding_id"]) for row in rows}
            if actual != expected or len(rows) != len(expected):
                raise ValueError("RESULT_KEY_MISMATCH")
            stats.update(Counter(row["decision_status"] for row in rows))
            stats.update(f"reason:{row['reason_code']}" for row in rows)
            stats["reports"] = len(reports)
            commit(store, unit, "FINAL", rows, stats, fault)
            processed += 1
        except Exception as exc:
            with closing(store.connect()) as db, db:
                released = db.execute("""UPDATE units SET owner=NULL,expires=NULL
                    WHERE job_id=? AND unit=? AND owner=?""",
                    (job_id, unit["unit"], unit["owner"])).rowcount
                if released:
                    db.execute("UPDATE jobs SET status='FAILED',updated=?,error=? WHERE id=? AND status='RUNNING'",
                               (now(), type(exc).__name__, job_id))
            raise


def summary(store, job_id):
    job, commits, stamp = store.snapshot(job_id)
    counts = Counter()
    for row in commits:
        counts.update(json.loads(row["stats"]))
    with closing(store.connect()) as db:
        manifest = json.loads(job["manifest"])
        dataset = db.execute("SELECT manifest FROM datasets WHERE id=?", (manifest["dataset_id"],)).fetchone()[0]
        total = json.loads(dataset)["accepted"]
        stage_counts = {row["stage"]: row["n"] for row in db.execute(
            "SELECT stage,count(*) AS n FROM commits WHERE job_id=? GROUP BY stage", (job_id,))}
    recent = [row for row in commits if (datetime.fromisoformat(stamp) -
                                        datetime.fromisoformat(row["committed"])).total_seconds() <= 60]
    recent_reports = sum(json.loads(row["stats"])["reports"] for row in recent)
    throughput = recent_reports / 60 if recent else None
    return dict(job_id=job_id, status=job["status"], mode=manifest["mode"], total_reports=total,
                committed_units=len(commits), counts=dict(counts), snapshot_at=stamp, error=job["error"],
                rule_units=stage_counts.get("RULE", 0), recent_reports_per_second=throughput,
                eta_seconds=(max(0, total - counts["reports"]) / throughput if throughput else None))
