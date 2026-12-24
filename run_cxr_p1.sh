#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p work/cxr-benchmark
mode=()
runner=cxr_concurrency.py
if (( $# == 0 )); then
    root=$(mktemp -d work/cxr-benchmark/p1-XXXXXXXX)
    levels=(1 2 4 8 16)
elif [[ $# == 1 && ( $1 == --mask-pilot || $1 == --cue-pilot ) ]]; then
    root=$(mktemp -d work/cxr-benchmark/${1#--}-XXXXXXXX)
    levels=(32)
    if [[ $1 == --cue-pilot ]]; then runner=cxr_cue_pilot.py; else runner=cxr_mask_pilot.py; fi
elif [[ $# == 1 && ( $1 == --retry-ab || $1 == --retry-abc || $1 == --retry-bd || $1 == --retry-de || $1 == --retry-dh ) ]]; then
    root=$(mktemp -d work/cxr-benchmark/${1#--}-XXXXXXXX)
    levels=(32)
    mode=("$1")
    .venv/bin/python cxr_concurrency.py --prepare-full "$root"
elif [[ $# == 2 && $1 == --repeat-64 && $2 =~ ^gb10-[[:alnum:]]{8}$ ]]; then
    root="work/cxr-benchmark/$2"
    runner=cxr_repeat64.py
    levels=(64)
    status=$(.venv/bin/python "$runner" "$root" --check)
    echo "$status"
    [[ $status != *Complete ]] || exit 0
elif [[ $# == 2 && $1 == --resume-gb10 && $2 =~ ^gb10-[[:alnum:]]{8}$ ]]; then
    root="work/cxr-benchmark/$2"
    runner=cxr_gb10.py
    pending=$(.venv/bin/python - "$root" <<'CHECK'
import contextlib, sys
from pathlib import Path
from cxr_gb10 import remaining
with contextlib.redirect_stdout(sys.stderr):
    levels = remaining(Path(sys.argv[1]))
print(*levels)
CHECK
)
    [[ -n $pending ]] || { echo "All GB10 levels complete"; exit 0; }
    read -r -a levels <<< "$pending"
elif [[ $# == 1 && $1 == --gb10-full ]]; then
    root=$(mktemp -d work/cxr-benchmark/gb10-XXXXXXXX)
    levels=(16 32 64)
    runner=cxr_gb10.py
    .venv/bin/python cxr_concurrency.py --prepare-full "$root"
elif [[ $# == 1 && $1 == --p4-full ]]; then
    root=$(mktemp -d work/cxr-benchmark/p4-full-XXXXXXXX)
    levels=(16 32)
    mode=(--p4-full)
    .venv/bin/python cxr_concurrency.py --prepare-full "$root"
elif [[ $# == 1 && $1 == --p4 ]]; then
    root=$(mktemp -d work/cxr-benchmark/p4-XXXXXXXX)
    levels=(16 32)
    mode=(--p4)
elif [[ $# == 1 && $1 == --full ]]; then
    root=$(mktemp -d work/cxr-benchmark/p3-XXXXXXXX)
    levels=(8 16)
    mode=(--full)
    .venv/bin/python cxr_concurrency.py --prepare-full "$root"
elif [[ $# == 2 && $1 == --resume-4 && $2 =~ ^p1-[[:alnum:]]+$ ]]; then
    root="work/cxr-benchmark/$2"
    levels=(4 8 16)
    .venv/bin/python - "$root" <<'CHECK'
import json, random, sys
from pathlib import Path
from cxr_benchmark import reports

root = Path(sys.argv[1])
indices = random.Random(42).sample(range(len(reports())), 64)
if json.loads((root / "excel_rows.json").read_text()) != [i+2 for i in indices]:
    sys.exit("Sample mismatch")
for level in (1, 2):
    folder = root / str(level)
    runs = json.loads((folder / "summary.json").read_text())
    if len(runs) != 3 or any(r["simulated"] or r["level"] != level or r["run"] != n
                             or r["request_error_rate"] for n, r in enumerate(runs, 1)):
        sys.exit(f"Invalid level {level}")
    for n in range(1, 4):
        if set(json.loads((folder / f"{n}.json").read_text())) != {str(i+2) for i in indices}:
            sys.exit(f"Incomplete level {level} run {n}")
print("Baseline and level 2 verified")
CHECK
    for level in "${levels[@]}"; do
        if [[ -e "$root/$level" || -e "$root/$level.log" ]]; then
            echo "Existing output for level $level, stopping to avoid overwrite"
            exit 1
        fi
    done
else
    echo "Usage: bash run_cxr_p1.sh [--resume-4 p1-RUNID | --full | --p4 | --p4-full | --gb10-full | --repeat-64 gb10-RUNID | --resume-gb10 gb10-RUNID | --retry-ab | --retry-abc | --retry-bd | --retry-de | --retry-dh | --mask-pilot | --cue-pilot]"
    exit 2
fi
echo "$root"
docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then docker_cmd=(sudo docker); fi
original=cxr-gemma26b-v2
image=$("${docker_cmd[@]}" inspect --format '{{.Image}}' "$original")
[[ $image == sha256:db59febc6c47* ]] || { echo "Unexpected baseline image $image"; exit 1; }
[[ $("${docker_cmd[@]}" inspect --format '{{.State.Status}}' "$original") == exited ]]
if (( $# == 2 )); then
    [[ $(cat "$root/image.txt") == "$image" ]] || { echo "Image mismatch"; exit 1; }
else
    echo "$image" > "$root/image.txt"
fi
id=
cleanup() {
    if [[ -n $id ]]; then
        "${docker_cmd[@]}" stop "$id" >/dev/null || return 1
        id=
    fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM
for level in "${levels[@]}"; do
    id=$("${docker_cmd[@]}" run -d --rm --name "cxr-${root##*/}-$level" \
        --gpus all --shm-size=8g -p 127.0.0.1:8000:8000 \
        --mount "type=bind,src=$PWD/models/gemma-4-26B-A4B-it,dst=/model,readonly" \
        -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
        "$image" /model --served-model-name gemma-4-26b-a4b-it \
        --host 0.0.0.0 --port 8000 --dtype bfloat16 --max-model-len 4096 \
        --max-num-seqs "$level" --gpu-memory-utilization 0.85 \
        --limit-mm-per-prompt '{"image":0,"audio":0}')
    echo "level=$level container=$id"
    deadline=$((SECONDS+1200))
    until curl -fs --noproxy '*' --max-time 3 http://127.0.0.1:8000/health >/dev/null; do
        (( SECONDS < deadline )) || { echo 'Startup timed out'; exit 1; }
        [[ $("${docker_cmd[@]}" inspect --format '{{.State.Running}}' "$id") == true ]]
        sleep 5
    done
    log="$root/$level.log"
    if [[ $runner == cxr_repeat64.py ]]; then log=$(mktemp "$root/repeat-64-XXXXXXXX.log"); fi
    .venv/bin/python "$runner" "${mode[@]}" "$root" "$level" | tee "$log"
    cleanup
done
