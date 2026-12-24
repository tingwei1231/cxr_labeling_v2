"""Full synthetic GB10 benchmark with a fixed 64-client load."""
import json
import sys
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

from cxr_concurrency import compare, group, save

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
    folder.rename(dest)
    if level == 64:
        outputs = {n: read(root / str(n) / "1.json") for n in LEVELS}
        for a, b in combinations(LEVELS, 2):
            save(root / f"{a}-vs-{b}.json", compare(outputs[a], outputs[b]))


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]))
