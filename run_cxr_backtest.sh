#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if (( $# > 1 )) || { (( $# == 1 )) && [[ ! -f "$1/plan.json" ]]; }; then
    echo "Expected no arguments or a frozen review sample directory"; exit 2
fi
engine=(docker)
mode=docker
if ! docker info >/dev/null 2>&1; then
    sudo -v
    engine=(sudo docker)
    mode=sudo
fi
image=$("${engine[@]}" inspect -f '{{.Image}}' cxr-gemma26b-v2)
[[ $image == sha256:db59febc6c47* ]] || { echo "Unexpected model image"; exit 1; }
[[ $("${engine[@]}" inspect -f '{{.State.Status}}' cxr-gemma26b-v2) == exited ]] || {
    echo "Original container is active; leaving it unchanged"; exit 1;
}
id=
cleanup_backtest() {
    if [[ -n $id ]]; then
        "${engine[@]}" stop "$id" >/dev/null
    fi
}
trap cleanup_backtest EXIT
trap 'exit 130' INT TERM
id=$("${engine[@]}" run -d --rm --network none --log-driver none \
    --gpus all --shm-size=8g \
    --mount "type=bind,src=$PWD/models/gemma-4-26B-A4B-it,dst=/model,readonly" \
    -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 -e VLLM_NO_USAGE_STATS=1 \
    "$image" /model --served-model-name gemma-4-26b-a4b-it \
    --host 127.0.0.1 --port 8000 --dtype bfloat16 --max-model-len 4096 \
    --max-num-seqs 32 --gpu-memory-utilization 0.85 \
    --limit-mm-per-prompt '{"image":0,"audio":0}')
echo "Waiting for isolated model service"
deadline=$((SECONDS+1200))
until "${engine[@]}" exec "$id" python3 -c 'import http.client; c=http.client.HTTPConnection("127.0.0.1",8000,timeout=3); c.request("GET","/health"); assert c.getresponse().status==200' 2>/dev/null; do
    (( SECONDS < deadline )) || { echo "Startup timed out"; exit 1; }
    [[ $("${engine[@]}" inspect -f '{{.State.Running}}' "$id") == true ]]
    sleep 5
done
if (( $# == 1 )); then
    .venv/bin/python -B cxr_review_sample.py "$1" "$id" "$mode"
    exit 0
fi
echo "Predicting 100 reports; scoring starts only after predictions are saved"
.venv/bin/python -B cxr_backtest.py "$id" "$mode"
