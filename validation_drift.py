"""Compare registered development job settings offline without loading report shards."""
import argparse
from importlib.metadata import PackageNotFoundError
import json
import os
import sqlite3

from core import canonical, digest
from storage import Store
from validation_freeze import worker_profile
from validation_preflight import fingerprint, read_object

ERRORS = {
    "PROMPT_MISMATCH": "Prompt 已變更",
    "LOCKED_FINGERPRINT_MISMATCH": "任務鎖定的版本、資料或規則已變更",
    "RULE_INDEX_MISMATCH": "規則索引不符",
    "EXAMPLE_INDEX_MISMATCH": "範例索引不符",
    "DEVELOPMENT_DATASET_REQUIRED": "僅可比對開發任務",
}


def compare(store, job, identity):
    if not fingerprint(identity):
        return dict(status="INVALID", reason="快照識別碼格式錯誤")
    try:
        saved = read_object(store.root / "validation-freezes" / f"{identity}.json")
        if (digest(canonical(saved)) != identity or saved.get("kind") != "worker"
                or saved.get("format") != "validation-freeze/1"):
            return dict(status="INVALID", reason="快照內容或類型不符")
        current = worker_profile(store, job)
        if digest(canonical(current)) == identity:
            return dict(status="MATCH", changes=[])
        # Only expose field names from the locally constructed profile.
        changes = []
        for key, value in current.items():
            old = saved.get(key)
            if key in saved and canonical(old) == canonical(value):
                continue
            if isinstance(value, dict) and isinstance(old, dict):
                changes.extend(f"{key}.{name}" for name in value
                               if name not in old or canonical(old[name]) != canonical(value[name]))
                if old.keys() - value.keys():
                    changes.append(key)
            else:
                changes.append(key)
        if saved.keys() - current.keys():
            changes.append("extra_fields")
        return dict(status="DRIFT", changes=sorted(changes))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError,
            sqlite3.Error, PackageNotFoundError) as exc:
        return dict(status="INVALID", reason=ERRORS.get(str(exc), "無法核對快照、任務或執行環境"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.environ.get("CLINICAL_WORK", "work"))
    parser.add_argument("job")
    parser.add_argument("freeze_id")
    args = parser.parse_args()
    result = compare(Store(args.root), args.job, args.freeze_id)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["status"] == "MATCH" else 1)
