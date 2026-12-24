"""GB10 synthetic benchmark. Run via run_cxr_p1.sh or use --simulate offline."""
import json
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from cxr_benchmark import OUT, NoRedirect, candidates, local, reports, trial

from cxr_failure_review import review as failure_review
from cxr_integrated import audit_counts, integrate

LEVELS = (1, 2, 4, 8, 16)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def process(item, send, rejected=None, *, retry_feedback=False, check_history=False, recovery=False, audit=None):
    index, text = item
    start = time.monotonic()
    stats = Counter()
    rows = trial(text)
    if audit is not None:
        check_history = True
        if rejected is None:
            rejected = []
    candidates(text, rows, stats, send, rejected=rejected, retry_feedback=retry_feedback,
               check_history=check_history, recovery=recovery)
    if audit is not None:
        integrate(text, rows, stats, send, rejected, audit)
    fields = ("candidate_label", "candidate_span", "decision_status", "reason_code")
    result = {k: [row.get(f) for f in fields] for k, row in rows.items()}
    return index, result, stats, time.monotonic() - start


def monitor(stop, path):
    client = build_opener(ProxyHandler({}), NoRedirect())
    with path.open("w") as log:
        while not stop.is_set():
            sample = {"time": time.time()}
            for file, keys in [("/proc/meminfo", ("MemAvailable", "SwapFree")),
                               ("/proc/vmstat", ("pswpin", "pswpout"))]:
                for line in Path(file).read_text().splitlines():
                    key, value, *_ = line.split()
                    if key.rstrip(":") in keys:
                        sample[key.rstrip(":")] = int(value)
            try:
                with client.open("http://127.0.0.1:8000/metrics", timeout=2) as response:
                    for line in response.read().decode().splitlines():
                        key = line.split("{")[0].split(" ")[0]
                        if key in ("vllm:num_requests_running", "vllm:num_requests_waiting",
                                   "vllm:kv_cache_usage_perc", "vllm:gpu_cache_usage_perc"):
                            sample[key] = float(line.split()[-1])
                sample["gpu_pct"] = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    text=True, timeout=3).strip()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                sample["monitor_error"] = type(exc).__name__
            print(json.dumps(sample), file=log, flush=True)
            stop.wait(1)


def compare(base, current):
    return [[row, key, old, current[row][key]] for row, fields in base.items()
            for key, old in fields.items() if old != current[row][key]]


def prepare_full(root):
    source = OUT / "v5-full-i81a0vci"
    data = reports()
    rows = {}
    for line in (source / "results.jsonl").read_text().splitlines():
        record = json.loads(line)
        i = record["excel_row"]
        fields = ("candidate_label", "candidate_span", "decision_status", "reason_code")
        rows[str(i)] = {k: [r.get(f) for f in fields] for k, r in record["results"].items()}
    if len(data) != 512 or set(rows) != set(map(str, range(2, 514))):
        raise ValueError("Expected 512 reports")
    quotes = [json.loads(line) for line in (source / "candidates.jsonl").read_text().splitlines()]
    if len(quotes) != 371 or sum(bool(r[0]) for row in rows.values() for r in row.values()) != 371:
        raise ValueError("Unexpected v5 candidate count")
    for q in quotes:
        i, start, end = q["excel_row"], q["start"], q["end"]
        if (data[i-2][start:end] != q["quote"] or
                rows[str(i)][q["finding"]][:2] != [q["candidate"], [start, end]]):
            raise ValueError(f"Baseline mismatch at Excel row {i}")
    save(root / "v5.json", rows)
    save(root / "excel_rows.json", list(range(2, 514)))
    print("Verified v5 baseline: 512 reports, 371 quotes")


def history_metrics(rows, traces, recovery, audits=None):
    counts = Counter()
    for index, events in traces.items():
        fields = rows[str(index)]
        counts["total_review"] += sum(v[2] == "NEEDS_REVIEW" for v in fields.values())
        first_history = {}
        last_reason = {}
        for event in events:
            last_reason[event["finding"]] = event["reason"]
            if event["reason"] == "historical_quote":
                first_history.setdefault(event["finding"], event["attempt"])
        extra = {k for k, n in first_history.items() if recovery and n == 2}
        if audits is not None:
            extra = {k for k, entry in audits[index].items() if "mask_span" in entry}
        counts["third_requests"] += len(extra) if audits is not None else int(bool(extra))
        counts["third_findings"] += len(extra)
        counts["third_quoted"] += sum(bool(fields[k][0]) for k in extra)
        counts["history_flagged"] += len(first_history)
        for key in first_history:
            counts["history_quoted" if fields[key][0] else "history_exhausted"] += 1
        for key, field in fields.items():
            if field[3] == "MODEL_RETRY_EXHAUSTED" and key not in first_history:
                category = "request_exhausted" if last_reason[key].endswith("Error") else "format_exhausted"
                counts[category] += 1
    return counts


def group(root, level, simulate=False, full=False, p4=False, *, arm=None, clients=None):
    if clients is None:
        clients = 32 if p4 else 16
    reference = 16 if p4 else 1
    data = reports()
    indices = range(len(data)) if full else random.Random(42).sample(range(len(data)), 64)
    items = [(i+2, data[i]) for i in indices]
    manifest = root / "excel_rows.json"
    if level == reference and not full:
        save(manifest, [i for i, _ in items])
    if json.loads(manifest.read_text()) != [i for i, _ in items]:
        raise ValueError("Sample order mismatch")
    dest = root / (arm or str(level))
    dest.mkdir()
    send = (lambda text, keys, **kwargs: dict.fromkeys(keys, "")) if simulate else local
    if arm == "temporal":
        send = partial(send, temporal=True)
    summaries = []
    with ThreadPoolExecutor(max_workers=clients) as pool:
        def batch(inputs, traces=None, audits=None):
            def worker(item):
                rejected = traces[item[0]] if traces is not None else None
                audit = audits[item[0]] if audits is not None else None
                if arm == "integrated" and audit is None:
                    audit = {}
                return process(item, send, rejected, audit=audit, retry_feedback=arm in ("feedback", "temporal"),
                               check_history=arm == "history", recovery=arm == "recovery")
            return list(pool.map(worker, inputs))
        warm = batch(items[:clients])
        if any(s["requests"] and not (s["quoted"] + s["empty"]) for _, _, s, _ in warm):
            raise RuntimeError("Warmup failed")
        for run in range(1, 2 if full else 4):
            stop = threading.Event()
            watcher = threading.Thread(target=monitor, args=(stop, dest / f"{run}-metrics.jsonl"))
            if not simulate:
                watcher.start()
            try:
                start = time.monotonic()
                traces = {i: [] for i, _ in items}
                audits = {i: {} for i, _ in items} if arm == "integrated" else None
                results = batch(items, traces, audits)
                seconds = time.monotonic() - start
            finally:
                stop.set()
                if not simulate:
                    watcher.join()
            stats = Counter()
            for _, _, counts, _ in results:
                stats.update(counts)
            durations = sorted(t for _, _, _, t in results)
            rows = {str(i): r for i, r, _, _ in results}
            save(dest / f"{run}.json", rows)
            save(dest / f"{run}-rejections.json", {i: v for i, v in traces.items() if v})
            if full and not simulate:
                review = failure_review(items, rows, {str(i): events for i, events in traces.items()})
                if len(review["failures"]) != stats["exhausted"]:
                    raise ValueError("Retry count mismatch")
                save(dest / f"{run}-review.json", review)
            base = json.loads((root / ("v5.json" if full else f"{reference}/1.json")).read_text())
            diff = compare(base, rows)
            save(dest / f"{run}-diff.json", diff)
            errors = sum(v for k, v in stats.items() if k not in
                         ("requests", "retries", "empty", "quoted", "exhausted"))
            total = stats["quoted"] + stats["empty"] + stats["exhausted"]
            summary = dict(level=level, clients=clients, run=run, simulated=simulate, seconds=seconds,
                           reports=len(items), reports_per_min=len(items)*60/seconds, median_s=statistics.median(durations),
                           p95_s=durations[(95*len(items)-1)//100], differences=len(diff), stats=stats,
                           request_error_rate=errors/max(1, stats["requests"]),
                           exhausted_rate=stats["exhausted"]/max(1, total))
            if arm:
                summary["arm"] = arm
                outcomes = Counter()
                for index, events in traces.items():
                    for event in events:
                        if event["attempt"] == 1:
                            field = rows[str(index)][event["finding"]]
                            if field[3] == "MODEL_RETRY_EXHAUSTED":
                                outcomes["exhausted"] += 1
                            else:
                                outcomes["quoted" if field[0] else "empty"] += 1
                summary["retry_outcomes"] = outcomes
            if audits is not None:
                save(dest / f"{run}-audit.json", {i: a for i, a in audits.items() if a})
                summary["integration"] = audit_counts(audits)
            if arm in ("history", "recovery", "integrated"):
                summary["history_metrics"] = history_metrics(rows, traces, arm == "recovery", audits)
            summaries.append(summary)
            save(dest / "summary.json", summaries)
            print(summary, flush=True)
            if errors or not total or (not simulate and
                    not (dest / f"{run}-metrics.jsonl").stat().st_size):
                raise RuntimeError("Check service and metrics before continuing")
    return statistics.median(s["reports_per_min"] for s in summaries)


def summarize_pair(a, b):
    diff = compare(a, b)
    counts = Counter()
    for _, _, old, new in diff:
        if bool(old[0]) != bool(new[0]):
            counts["added" if new[0] else "removed"] += 1
        elif old[0]:
            counts["label_changed"] += old[0] != new[0]
            counts["span_changed"] += old[1] != new[1]
    return diff, dict(changes=len(diff), reports_changed=len({r[0] for r in diff}),
                  candidates=counts)


def retry_ab(root, simulate=False, *, temporal=False, history=False, recovery=False, integrated=False):
    arms = ("baseline", "feedback", "temporal") if temporal else ("baseline", "feedback")
    if integrated:
        arms = ("history", "integrated")
    elif recovery:
        arms = ("history", "recovery")
    elif history:
        arms = ("feedback", "history")
    for arm in arms:
        group(root, 32, simulate=simulate, full=True, p4=True, arm=arm)
    rows = {arm: json.loads((root / arm / "1.json").read_text()) for arm in arms}
    diff, result = summarize_pair(rows[arms[0]], rows[arms[1]])
    save(root / "retry-diff.json", diff)
    result["simulated"] = simulate
    for arm in arms:
        result[arm] = json.loads((root / arm / "summary.json").read_text())[0]
    print(arms[0], "vs", arms[1], len(diff), result["candidates"])
    if temporal or history or recovery or integrated:
        traces = {}
        for arm in arms:
            events = json.loads((root / arm / "1-rejections.json").read_text())
            traces[arm] = {(i, e["finding"]): e["reason"] for i, items in events.items()
                           for e in items if e["attempt"] == 1}
        shared = set.intersection(*(set(t) for t in traces.values()))
        result["shared_retries"] = len(shared)
        focus = {("4", "tuberculosis"), ("9", "pneumonia"), ("294", "tuberculosis")}
        if integrated:
            audit = json.loads((root / "integrated/1-audit.json").read_text())
            focus.update((i, k) for i, entries in audit.items() for k, e in entries.items()
                         if e.get("check") == "cue_conflict")
        if recovery or integrated:
            focus.add(("482", "tuberculosis"))
        if history or recovery or integrated:
            focus.update({("156", "pneumonia"), ("363", "pneumonia"), ("410", "tuberculosis")})
        if history:
            events = json.loads((root / "history/1-rejections.json").read_text())
            flagged = {(i, e["finding"]) for i, items in events.items()
                       for e in items if e["reason"] == "historical_quote"}
            result["history_outcomes"] = Counter(
                "quoted" if rows["history"][i][key][0] else "pending_review" for i, key in flagged)
            print("Historical quotes", result["history_outcomes"])
        review = []
        for i, key in sorted(focus.union(*traces.values()), key=lambda pair: (int(pair[0]), pair[1])):
            entry = dict(excel_row=int(i), finding=key, shared_retry=(i, key) in shared)
            for arm in arms:
                label, span, status, reason = rows[arm][i][key]
                entry[arm] = dict(first_rejection=traces[arm].get((i, key)), label=label,
                                  span=span, status=status, reason=reason)
            if integrated:
                entry["audit"] = audit.get(i, {}).get(key)
            review.append(entry)
        save(root / "retry-review.json", review)
        print("Shared retries", len(shared))
    if temporal:
        for arm in ("baseline", "feedback"):
            name = arm + "-vs-temporal"
            diff, result[name] = summarize_pair(rows[arm], rows["temporal"])
            save(root / (name + ".json"), diff)
            print(name, result[name])
    save(root / "retry-summary.json", result)


if __name__ == "__main__":
    if sys.argv[1:2] in (["--retry-ab"], ["--retry-abc"], ["--retry-bd"], ["--retry-de"], ["--retry-dh"]):
        if sys.argv[3:] != ["32"]:
            raise ValueError("Retry A/B requires level 32")
        retry_ab(Path(sys.argv[2]), temporal=sys.argv[1] == "--retry-abc",
                 history=sys.argv[1] == "--retry-bd", recovery=sys.argv[1] == "--retry-de",
                 integrated=sys.argv[1] == "--retry-dh")
    elif sys.argv[1:2] in (["--p4"], ["--p4-full"]):
        full = sys.argv[1] == "--p4-full"
        root, level = Path(sys.argv[2]), int(sys.argv[3])
        if level not in (16, 32):
            raise ValueError("P4 requires level 16 or 32")
        speed = group(root, level, p4=True, full=full)
        runs = json.loads((root / "16/summary.json").read_text())
        baseline = statistics.median(r["reports_per_min"] for r in runs)
        print("Median reports/min", speed, "speedup vs level 16", speed / baseline)
        if level == 32:
            for run in range(1, len(runs) + 1):
                a, b = [json.loads((root / str(n) / f"{run}.json").read_text())
                        for n in (16, 32)]
                save(root / f"16-vs-32-{run}.json", compare(a, b))
    elif sys.argv[1:2] == ["--prepare-full"]:
        prepare_full(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--full"]:
        root, level = Path(sys.argv[2]), int(sys.argv[3])
        group(root, level, full=True)
        if level == 16:
            a, b = [json.loads((root / str(n) / "1.json").read_text()) for n in (8, 16)]
            save(root / "8-vs-16.json", compare(a, b))
    elif sys.argv[1:] == ["--simulate"]:
        OUT.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="simulation-", dir=OUT))
        print(root)
        for level in LEVELS:
            group(root, level, True)
    else:
        root, level = Path(sys.argv[1]), int(sys.argv[2])
        speed = group(root, level)
        baseline = json.loads((root / "1/summary.json").read_text())
        print("Median reports/min", speed, "speedup",
              speed/statistics.median(s["reports_per_min"] for s in baseline))
