"""Content-addressed local configuration snapshots. Never runs inference or scoring."""
from contextlib import closing
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
from tempfile import NamedTemporaryFile

from core import canonical, digest
import inference
from pipeline import load_locked
from storage import hash_file

ROOT = Path(__file__).resolve().parent


def common(kind, files):
    return dict(format="validation-freeze/1", kind=kind, python=platform.python_version(),
                machine=platform.machine(), dependencies={p: version(p) for p in
                ("pyarrow", "openpyxl", "PyYAML", "duckdb")},
                sources={name: hash_file(ROOT / name) for name in files})


def worker_profile(store, job_id):
    manifest, _, package, _ = load_locked(store, job_id)
    model = manifest["model"]
    if manifest["mode"] != "rule-only":
        inference.validate_model(model)
    elif model:
        raise ValueError("RULE_ONLY_HAS_NO_MODEL")
    if digest(inference.PROMPT) != manifest["versions"]["prompt"]:
        raise ValueError("PROMPT_MISMATCH")
    fingerprint = manifest["package_hash"]
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        rules = [tuple(r) for r in db.execute("""SELECT finding,rule_id,payload FROM rule_index
            WHERE package_hash=? ORDER BY finding,rule_id""", (fingerprint,))]
        expected = sorted((r["finding"], r["id"], canonical(r)) for r in package["rules"])
        if rules != expected:
            raise ValueError("RULE_INDEX_MISMATCH")
        if model.get("retrieve_examples"):
            examples = [tuple(r) for r in db.execute("""SELECT finding,example FROM examples_fts
                WHERE package_hash=? ORDER BY rowid""", (fingerprint,))]
            if sorted(examples) != sorted((k, s) for k, v in package["findings"].items()
                                          for s in v.get("examples", [])):
                raise ValueError("EXAMPLE_INDEX_MISMATCH")
    profile = common("worker", ("pipeline.py", "inference.py", "knowledge.py", "core.py",
                                "storage.py", "dataset_audit.py"))
    # Do not copy fixed replies, report text, endpoints or arbitrary generation payloads.
    generation = model.get("generation", {})
    if not isinstance(generation, dict):
        raise ValueError("INVALID_GENERATION")
    params = {k: v for k, v in generation.items() if k in
              ("temperature", "top_p", "top_k", "seed", "max_tokens") and type(v) in (int, float)}
    profile.update(mode=manifest["mode"], versions=manifest["versions"], chunk_size=manifest["chunk_size"],
                   package_sha256=fingerprint, rule_version=package["version"],
                   schema_sha256=manifest["schema_hash"], model_sha256=digest(canonical(model)),
                   adapter=model.get("adapter", "none"), generation=params,
                   model_revisions={k: model[k] for k in ("engine", "model", "model_revision",
                                    "tokenizer_revision", "quantization") if model.get("adapter") == "local"},
                   max_report_chars=model.get("max_report_chars", 32768),
                   requests_per_worker=1 if model else 0, server_concurrency=None)
    return profile


def freeze(root, profile):
    payload = canonical(profile)
    identity = digest(payload)
    folder = Path(root) / "validation-freezes"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{identity}.json"
    with NamedTemporaryFile(dir=folder, delete=False) as temp:
        path = Path(temp.name)
        temp.write((payload + "\n").encode())
    try:
        try:
            target.hardlink_to(path)
        except FileExistsError:
            verify(root, identity, profile)
    finally:
        path.unlink(missing_ok=True)
    return identity


def verify(root, identity, profile):
    if not re.fullmatch("[0-9a-f]{64}", identity):
        raise ValueError("INVALID_FREEZE_ID")
    path = Path(root) / "validation-freezes" / f"{identity}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    if digest(canonical(saved)) != identity:
        raise ValueError("FREEZE_CONTENT_MISMATCH")
    if digest(canonical(profile)) != identity:
        changed = sorted(k for k in saved.keys() | profile.keys() if saved.get(k) != profile.get(k))
        raise ValueError("FREEZE_MISMATCH: " + ", ".join(changed))
