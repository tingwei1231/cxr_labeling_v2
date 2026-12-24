"""Repeat the full 64-client synthetic benchmark twice on one warm service."""
import sys
from itertools import combinations
from pathlib import Path
from statistics import median
from tempfile import mkdtemp

from cxr_gb10 import compare, group, read, remaining, resources, save


def validate(root, folder):
    summary, = read(folder / "summary.json")
    if (summary["simulated"] is not False or summary["clients"] != 64
            or summary["level"] != 64 or summary["reports"] != 512
            or summary["request_error_rate"] or summary["run"] != 1):
        raise ValueError("Expected a real, complete level 64 run")
    rows = read(folder / "1.json")
    baseline = read(root / "v5.json")
    if (rows.keys() != baseline.keys()
            or any(rows[k].keys() != baseline[k].keys() for k in rows)
            or compare(baseline, rows) != read(folder / "1-diff.json")
            or resources(folder / "1-metrics.jsonl") != read(folder / "resources.json")):
        raise ValueError("Incomplete repeat")
    return rows


def analyze(outputs):
    pairs = {}
    for a, b in combinations(outputs, 2):
        diff = compare(outputs[a], outputs[b])
        labels = [r for r in diff if r[2][0] != r[3][0]]
        pairs[f"{a}-{b}"] = dict(fields=len(diff), reports=len({x[0] for x in diff}),
                                 label_fields=len(labels), label_reports=len({x[0] for x in labels}))
    repeated, changed = [], set()
    for i, row in outputs[1].items():
        for key in row:
            values = [records[i][key] for records in outputs.values()]
            if len({v[0] for v in values}) > 1:
                changed.add(i)
            hits = [n for n, records in outputs.items() if records[i][key][3] == "MODEL_RETRY_EXHAUSTED"]
            if len(hits) > 1:
                repeated.append([i, key, hits])
    return dict(pairs=pairs, identical_label_reports=len(outputs[1])-len(changed),
                recurring_exhaustion=repeated)


def run(root, check=False):
    if remaining(root):
        raise ValueError("Complete the original benchmark first")
    folders = {1: root / "64", 2: root / "64-repeat-2", 3: root / "64-repeat-3"}
    outputs, runs = {}, []
    for n, folder in folders.items():
        if not folder.exists():
            if check:
                print("Next round", n)
                return
            attempt = Path(mkdtemp(prefix=f"attempt-repeat-{n}-", dir=root))
            for name in ("excel_rows.json", "v5.json"):
                (attempt / name).write_bytes((root / name).read_bytes())
            group(attempt, 64, full=True, p4=True, clients=64)
            result = attempt / "64"
            save(result / "resources.json", resources(result / "1-metrics.jsonl"))
            validate(root, result)
            result.rename(folder)
        outputs[n] = validate(root, folder)
        summary, = read(folder / "summary.json")
        runs.append(dict(round=n, rpm=summary["reports_per_min"], p95_s=summary["p95_s"],
                         exhausted=summary["stats"].get("exhausted", 0),
                         resources=read(folder / "resources.json")))
    report = analyze(outputs)
    report.update(runs=runs, median_rpm=median(r["rpm"] for r in runs))
    save(root / "64-stability.json", report)
    print(report)
    if check:
        print("Complete")


if __name__ == "__main__":
    run(Path(sys.argv[1]), check=sys.argv[2] == "--check")
