#!/bin/sh
set -eu
project="$(CDPATH='' cd "$(dirname "$0")/.." && pwd)"
bundle="$(CDPATH='' cd "$1" && pwd)"
case "$(uname -m)" in
  aarch64) target=linux-arm64 ;;
  x86_64) target=linux-x86_64 ;;
  *) echo "Unsupported architecture" >&2; exit 2 ;;
esac
python3 "$project/deployment/assets.py" verify "$bundle" "$target"
python3 -m venv "$project/.venv"
PIP_NO_INDEX=1 "$project/.venv/bin/python" -m pip install --no-index \
  --find-links "$bundle/wheels" -r "$bundle/requirements.lock"
