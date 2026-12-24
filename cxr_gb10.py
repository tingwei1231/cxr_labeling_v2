"""Full synthetic GB10 benchmark with a fixed 64-client load."""
import json
import sys
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from cxr_concurrency import compare, group, prepare_full, save

LEVELS = (16, 32, 64)


def read(path):
    return json.loads(path.read_text())


def resources(path):
    samples = [json.loads(line) for line in path.read_text().splitlines()]
    peaks = {}
    for key in ("gpu_pct", "vllm:kv_cache_usage_perc", "vllm:gpu_cache_usage_perc",
                "vllm:num_requests_running", "vllm:num_requests_waiting"):
        values = [float(s[key]) for s in samples if key in s and s[key] != "N/A"]
        if values:
            peaks[key] = max(values)
    if "vllm:num_requests_running" not in peaks:
        raise ValueError("Missing vLLM metrics")
    return dict(peak=peaks, min_available_mib=min(s["MemAvailable"] for s in samples)/1024,
                swap_out_pages=samples[-1]["pswpout"] - samples[0]["pswpout"],
                monitor_errors=sum("monitor_error" in s for s in samples))


def remaining(root):
    with TemporaryDirectory() as d:
        prepare_full(Path(d))
        for name in ("excel_rows.json", "v5.json"):
            if read(root / name) != read(Path(d) / name):
                raise ValueError("Changed synthetic baseline")
    pending = []
    for level in LEVELS:
        folder = root / str(level)
        if not folder.exists():
            pending.append(level)
            continue
        summary, = read(folder / "summary.json")
        if (pending or summary["simulated"] is not False or summary["level"] != level
                or summary["clients"] != 64 or summary["reports"] != 512
                or summary["request_error_rate"] or summary["run"] != 1):
            raise ValueError("Invalid completed level")
        rows = read(folder / "1.json")
        baseline = read(root / "v5.json")
        if (rows.keys() != baseline.keys()
                or any(rows[k].keys() != baseline[k].keys() for k in rows)
                or compare(baseline, rows) != read(folder / "1-diff.json")
                or resources(folder / "1-metrics.jsonl") != read(folder / "resources.json")):
            raise ValueError("Incomplete completed level")
    return pending


def run(root, level, simulate=False):
    if level not in LEVELS:
        raise ValueError("Unsupported GB10 level")
    dest = root / str(level)
    if dest.exists():
        raise FileExistsError(dest)
    attempt = Path(mkdtemp(prefix=f"attempt-{level}-", dir=root))
    for name in ("excel_rows.json", "v5.json"):
        (attempt / name).write_bytes((root / name).read_bytes())
    group(attempt, level, simulate=simulate, full=True, p4=True, clients=64)
    folder = attempt / str(level)
    if not simulate:
        save(folder / "resources.json", resources(folder / "1-metrics.jsonl"))
    if level == 64:
        outputs = {n: read((folder if n == level else root / str(n)) / "1.json") for n in LEVELS}
        for a, b in combinations(LEVELS, 2):
            save(root / f"{a}-vs-{b}.json", compare(outputs[a], outputs[b]))
    folder.rename(dest)


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]))
