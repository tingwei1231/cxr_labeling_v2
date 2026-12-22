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
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from cxr_benchmark import OUT, NoRedirect, candidates, local, reports, trial

LEVELS = (1, 2, 4, 8, 16)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def process(item, send):
    index, text = item
    start = time.monotonic()
    stats = Counter()
    rows = trial(text)
    candidates(text, rows, stats, send)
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


def group(root, level, simulate=False, full=False, p4=False):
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
    dest = root / str(level)
    dest.mkdir()
    send = (lambda text, keys: dict.fromkeys(keys, "")) if simulate else local
    summaries = []
    with ThreadPoolExecutor(max_workers=clients) as pool:
        def batch(inputs):
            return list(pool.map(lambda item: process(item, send), inputs))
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
                results = batch(items)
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
            summaries.append(summary)
            save(dest / "summary.json", summaries)
            print(summary, flush=True)
            if errors or not total or (not simulate and
                    not (dest / f"{run}-metrics.jsonl").stat().st_size):
                raise RuntimeError("Check service and metrics before continuing")
    return statistics.median(s["reports_per_min"] for s in summaries)


if __name__ == "__main__":
    if sys.argv[1:2] in (["--p4"], ["--p4-full"]):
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
