#!/usr/bin/env bash
# Start only the existing local baseline. Never create or replace a container.
set -euo pipefail
cd "$(dirname "$0")/.."
engine=(docker)
if ! docker info >/dev/null 2>&1; then engine=(sudo docker); fi
name=cxr-gemma26b-v2
info=$("${engine[@]}" inspect --type container --format '{{.Id}} {{.Image}} {{.State.Status}} {{json .HostConfig.PortBindings}}' "$name")
read -r id image status ports <<< "$info"
if [[ $image != sha256:db59febc6c47* || $ports != '{"8000/tcp":[{"HostIp":"127.0.0.1","HostPort":"8000"}]}' ]]; then
    echo "Unexpected baseline image or port binding. No changes." >&2
    exit 1
fi
if [[ $status == exited ]]; then
    .venv/bin/python -B - <<'PY'
from pathlib import Path
import os, sqlite3
root = Path(os.environ.get("CLINICAL_WORK", "work")).resolve()
db = sqlite3.connect((root / "state.sqlite").as_uri() + "?mode=ro", uri=True)
if db.execute("SELECT 1 FROM jobs WHERE status IN ('PENDING','RUNNING') LIMIT 1").fetchone():
    raise SystemExit("Active queue. No changes.")
PY
    "${engine[@]}" start "$id"
elif [[ $status != running ]]; then
    echo "Unexpected container state. No changes." >&2
    exit 1
fi
deadline=$((SECONDS+1200))
until curl -fs --noproxy '*' --max-time 3 http://127.0.0.1:8000/health >/dev/null; do
    (( SECONDS < deadline )) || { echo "Health timeout" >&2; exit 1; }
    [[ $("${engine[@]}" inspect --format '{{.State.Running}}' "$id") == true ]] || exit 1
    sleep 5
done
echo "GB10 model health OK"
