"""Read-only GB10 service checks. Never submits inference or claims queued jobs."""
import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
from urllib.parse import urlsplit

from inference import validate_model
from validation_preflight import read_object

MAIN = Path(__file__).resolve().with_name("main.py")


def gpu():
    result = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                            capture_output=True, text=True, timeout=5, check=True)
    return "NVIDIA GB10" in result.stdout.splitlines()


def database(root):
    with closing(sqlite3.connect((root / "state.sqlite").as_uri() + "?mode=ro",
                                 uri=True, timeout=2)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"datasets", "jobs", "units", "commits", "packages", "review_events",
                    "examples_fts", "rule_index"}
        return required <= tables and db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)


def worker(root, proc=Path("/proc")):
    for process in proc.glob("[0-9]*"):
        try:
            args = (process / "cmdline").read_bytes().decode().strip("\0").split("\0")
            if len(args) < 3 or args[-1] != "worker" or not Path(args[0]).name.startswith("python"):
                continue
            cwd = (process / "cwd").resolve(strict=True)
            if (cwd / args[1]).resolve() != MAIN:
                continue
            options = args[2:-1]
            if not options:
                workspace = "work"
            elif len(options) == 2 and options[0] == "--root":
                workspace = options[1]
            else:
                continue
            if (cwd / workspace).resolve() == root:
                return True
        except (OSError, UnicodeError, RuntimeError):
            continue
    return False


def fetch(host, port, path):
    if host not in ("127.0.0.1", "::1"):
        raise ValueError("loopback only")
    with closing(HTTPConnection(host, port, timeout=3)) as connection:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("unexpected HTTP status")
        data = response.read(1048577)
        if len(data) > 1048576:
            raise ValueError("oversize response")
        return data


def job_model(root, job):
    with closing(sqlite3.connect((root / "state.sqlite").as_uri() + "?mode=ro",
                                 uri=True, timeout=2)) as db:
        row = db.execute("SELECT json_extract(manifest,'$.model') FROM jobs WHERE id=?", (job,)).fetchone()
    if not row:
        raise ValueError("unknown job")
    return json.loads(row[0])


def config(model):
    validate_model(model)
    required = ("engine", "model", "model_revision", "tokenizer_revision", "quantization")
    if model.get("adapter") != "local" or any(
            not isinstance(model[k], str) or not model[k].strip() or model[k].startswith("verified-")
            for k in required):
        raise ValueError("missing model settings")
    url = urlsplit(model["endpoint"])
    params = model["generation"]
    if not isinstance(params, dict):
        raise ValueError("invalid generation")
    temperature = params.get("temperature")
    tokens = params.get("max_tokens")
    if (url.path != "/v1/chat/completions" or url.port == 0
            or type(tokens) is not int or tokens <= 0
            or type(temperature) not in (int, float) or not math.isfinite(temperature)
            or temperature < 0):
        raise ValueError("invalid generation or endpoint")
    return url.hostname, url.port or 80, model["model"]


def inspect_services(root, model_path=None, ui_port=8501, job=None):
    root = root.resolve()
    checks = {}

    def probe(key, test):
        try:
            checks[key] = "PASS" if test() else "FAIL"
        except (OSError, HTTPException, sqlite3.Error, subprocess.SubprocessError,
                ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            checks[key] = "FAIL"

    probe("arm64_linux", lambda: platform.system() == "Linux" and platform.machine() in ("aarch64", "arm64"))
    probe("gb10", gpu)
    probe("database", lambda: database(root))
    probe("worker_process", lambda: worker(root))
    probe("streamlit", lambda: fetch("127.0.0.1", ui_port, "/_stcore/health").strip() == b"ok")
    host, port, name = "127.0.0.1", 8000, None
    if model_path is None and job is None:
        checks["inference_config"] = "NOT_CHECKED"
    else:
        try:
            model = job_model(root, job) if job is not None else read_object(model_path)
            host, port, name = config(model)
            checks["inference_config"] = "PASS"
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            checks["inference_config"] = "FAIL"
    probe("model_health", lambda: fetch(host, port, "/health") is not None)
    if name and checks["model_health"] == "PASS":
        probe("served_model", lambda: any(item["id"] == name for item in
                                         json.loads(fetch(host, port, "/v1/models"))["data"]))
    else:
        checks["served_model"] = "NOT_CHECKED"
    return dict(status="PASS" if set(checks.values()) == {"PASS"} else "BLOCKED",
                model_port=port, ui_port=ui_port, checks=checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(os.environ.get("CLINICAL_WORK", "work")))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--model", type=Path)
    source.add_argument("--job")
    parser.add_argument("--ui-port", type=int, default=8501)
    args = parser.parse_args()
    result = inspect_services(args.root, args.model, args.ui_port, args.job)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "PASS" else 1)
