#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export CLINICAL_WORK
python_cmd=python3
if [ -x .venv/bin/python ]; then python_cmd=.venv/bin/python; fi
"$python_cmd" main.py --root "${CLINICAL_WORK:-work}" worker &
worker_pid=$!
trap 'kill "$worker_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
"$python_cmd" -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
