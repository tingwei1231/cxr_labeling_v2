import argparse
import hashlib
import json
from pathlib import Path


def inventory(root):
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("SYMLINK_IN_BUNDLE")
        if path.is_file() and path != root / "manifest.json":
            with path.open("rb") as handle:
                files[path.relative_to(root).as_posix()] = hashlib.file_digest(handle, "sha256").hexdigest()
    return files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["create", "verify"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("target", choices=["linux-arm64", "linux-x86_64", "windows-x86_64"])
    args = parser.parse_args()
    folder = args.folder.resolve(strict=True)
    path = folder / "manifest.json"
    files = inventory(folder)
    if not files:
        raise SystemExit("EMPTY_BUNDLE")
    manifest = {"target": args.target, "sha256": files}
    if args.action == "create":
        with path.open("x", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
    elif json.loads(path.read_text(encoding="utf-8")) != manifest:
        raise SystemExit("BUNDLE_INVENTORY_MISMATCH")
    print(f"{args.target}: {len(files)} files")


if __name__ == "__main__":
    main()
