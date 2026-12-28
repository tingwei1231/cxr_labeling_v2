"""Read-only inventory of formal validation evidence. Never launches a job."""
import json
from pathlib import Path
import re
import sqlite3
import os

from validation_evidence import matches, receipt_path, versions

from core import canonical, digest

ROOT = Path(os.environ.get("CLINICAL_WORK", "work"))
FIELDS = {
    "physician_review": "醫師會議結論與規則定版",
    "thresholds": "臨床驗收門檻",
    "development": "開發集版本",
    "holdout": "保留集版本",
    "patient_split": "病患隔離證明",
    "time_split": "時間切分證明",
    "duplicate_audit": "跨用途查重紀錄",
    "freeze": "正式推論設定快照",
}


def read_object(path):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate key")
        return dict(pairs)

    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return value


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def valid_freeze(root, identity):
    if not fingerprint(identity):
        return False
    try:
        saved = read_object(root / "validation-freezes" / f"{identity}.json")
        return (digest(canonical(saved)) == identity and saved.get("format") == "validation-freeze/1"
                and saved.get("kind") == "worker" and saved.get("adapter") == "local")
    except (OSError, ValueError, RecursionError):
        return False


def valid_audit(root, identity, datasets):
    if not fingerprint(identity):
        return False
    try:
        return matches(read_object(receipt_path(root, identity)), identity, datasets)
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def inventory(root, datasets):
    result = {role: sorted(key for key, count in group.items() if count)
              for role, group in datasets.items()}
    result["freeze"] = sorted(p.stem for p in (root / "validation-freezes").glob("*.json")
                              if valid_freeze(root, p.stem))
    result["duplicate_audit"] = sorted(p.stem for p in (root / "validation-audits").glob("*.json")
                                       if valid_audit(root, p.stem, datasets))
    return dict(format="technical-inventory/1", candidates=result)


def inspect_readiness(root):
    blockers = {}
    try:
        record = read_object(root / "validation-evidence.json")
        if record.get("format") != "formal-evidence/1" or record.get("synthetic_only") is not False:
            raise ValueError("wrong scope")
    except FileNotFoundError:
        record = {}
    except (OSError, ValueError, RecursionError):
        blockers["record"] = "佐證清單不可讀、格式錯誤或非正式用途"
        record = {}

    scope = {key: record.get(key) for key in FIELDS}
    for key, title in FIELDS.items():
        if not fingerprint(scope[key]):
            blockers[key] = title + "缺少有效 SHA-256"
    if "holdout" not in blockers and scope["development"] == scope["holdout"]:
        blockers["holdout"] = "開發集與保留集版本相同"

    try:
        datasets = versions(root)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, RecursionError):
        datasets = {"development": {}, "holdout": {}}
        blockers["record"] = "無法核對資料集登記或佐證清單"
    for role in datasets:
        if role not in blockers and not datasets[role].get(scope[role]):
            blockers[role] = "版本未登記、用途不符或無有效報告"
    audit_id = scope["duplicate_audit"]
    if fingerprint(audit_id) and not valid_audit(root, audit_id, datasets):
        blockers["duplicate_audit"] = "查重紀錄缺失、版本不符或查重未通過"
    identity = scope["freeze"]
    if fingerprint(identity) and not valid_freeze(root, identity):
        blockers["freeze"] = "無法核對本機模型快照、內容漂移或用途不符"

    scope_id = digest(canonical(scope)) if not blockers else None
    approval = record.get("approval")
    if not (scope_id and isinstance(approval, dict) and approval.get("decision") == "approved"
            and approval.get("scope") == scope_id and fingerprint(approval.get("evidence"))):
        blockers["approval"] = "缺少與完整範圍相符的核准紀錄"
    # Local metadata cannot establish authority, even when every digest is present.
    blockers["authority"] = "尚未串接獨立授權來源以驗證佐證及核准效期"
    blockers["runner"] = "正式專用執行入口尚未開放"
    return dict(status="BLOCKED", scope_sha256=scope_id, blockers=blockers,
                datasets=datasets, freeze_id=identity if "freeze" not in blockers else None)


if __name__ == "__main__":
    print(json.dumps(inspect_readiness(ROOT), ensure_ascii=False, indent=2))
    raise SystemExit(1)
