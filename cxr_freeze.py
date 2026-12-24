"""Freeze local binary CXR development artifacts without opening any dataset."""
import argparse
import json
from pathlib import Path

from core import canonical, digest
import cxr_binary_client as client
from cxr_pipeline import KEYS, RULES
from storage import hash_file
from validation_freeze import ROOT, common, freeze, verify

MODEL_DIR = ROOT / "models" / "gemma-4-26B-A4B-it"


def model_files(folder):
    index = folder / "model.safetensors.index.json"
    shards = set(json.loads(index.read_text())["weight_map"].values())
    required = {"model.safetensors.index.json", "config.json", "generation_config.json",
                "tokenizer.json", "tokenizer_config.json", "chat_template.jinja"}
    files = {p.name: p for p in folder.iterdir() if p.is_file() and p.suffix in
             (".safetensors", ".json", ".jinja", ".model", ".txt", ".py")}
    if not shards or shards != {name for name in files if name.endswith(".safetensors")}:
        raise ValueError("WEIGHT_INDEX_MISMATCH")
    if not required <= files.keys():
        raise ValueError("MISSING_MODEL_CONFIG")
    def stamps():
        return {k: (s.st_ino, s.st_size, s.st_mtime_ns) for k, p in files.items() for s in [p.stat()]}
    before = stamps()
    hashes = {name: hash_file(path) for name, path in sorted(files.items())}
    if before != stamps():
        raise ValueError("MODEL_CHANGED_DURING_FREEZE")
    return hashes


def cxr_profile(folder=MODEL_DIR, simulate=()):
    enabled = sorted(set(simulate))
    if set(enabled) - set(RULES.values()):
        raise ValueError("UNKNOWN_RULE_VERSION")
    profile = common("cxr-binary-development", (
        "cxr_binary_client.py", "cxr_backtest.py", "run_cxr_backtest.sh", "cxr_induction.py",
        "cxr_pipeline.py", "cxr_enhance.py", "cxr_normal.py", "cxr_trial.py", "core.py",
        "configs/cxr-draft.json", "configs/cxr-trial-terms.json"))
    schema = json.loads((ROOT / "configs/cxr-draft.json").read_text())
    files = model_files(folder)
    profile.update(model_files=files, model_sha256=digest(canonical(files)),
                   schema_version=schema["version"], approval=schema["approval_status"],
                   targets=list(KEYS), available_rules=RULES, simulated_rules=enabled,
                   prompt_sha256=digest(client.PROMPT), generation=client.GENERATION.copy(),
                   clients=client.CLIENTS, attempts=client.ATTEMPTS, timeout_s=client.TIMEOUT)
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "work")
    parser.add_argument("--simulate", action="append", choices=RULES.values(), default=[])
    parser.add_argument("--verify", metavar="FREEZE_ID")
    args = parser.parse_args()
    profile = cxr_profile(simulate=args.simulate)
    if args.verify is None:
        identity = freeze(args.root, profile)
    else:
        identity = args.verify
        verify(args.root, identity, profile)
    print(json.dumps(dict(freeze_id=identity, verified=args.verify is not None,
                          approval=profile["approval"], clients=profile["clients"],
                          simulated_rules=profile["simulated_rules"])))


if __name__ == "__main__":
    main()
