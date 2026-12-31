"""Stage registered research models in Drive and recover by digest (SR-15, SR-16).

The Git catalog pins every file, including provenance. The mounted folder cannot
attest remote sync or ACLs. Never remove sources or infer qualification here.
"""

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

import provenance

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from privacyguard.storage import CloudStorage, StorageError, resolve_storage_root, sha256_file

CATALOG = ROOT / "evaluation" / "research_models.json"
CATEGORY = "models/artifacts"
NAMES = {"model.onnx", "model.safetensors", "delta.safetensors", "config.json",
         "tokenizer.json", "tokenizer_config.json", "span_config.json", "labels.json", "provenance.json"}


def require(condition):
    if not condition:
        raise StorageError("STORAGE_INTEGRITY")


def check_path(path):
    for part in (path, *path.parents):
        require(not part.is_symlink() and not part.is_junction())


def pins(files):
    return hashlib.sha256("".join(f"{name}\0{digest}\n" for name, digest in sorted(files.items())
                                  if name != provenance.FILE).encode()).hexdigest()


def catalog():
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    register = json.loads((ROOT / "evaluation/models.json").read_text(encoding="utf-8"))
    registered = {(m["id"], a.get("sha256") or a.get("digest"))
                  for m in register["models"] for a in m["artifacts"]}
    require(rows["schema"] == "research-models.v1")
    entries = {}
    for row in rows["releases"]:
        digest, files = row["sha256"], row["files"]
        require(row["scope"] == "private-drive" and (row["model"], digest) in registered)
        require(digest not in entries and set(files) <= NAMES and provenance.FILE in files and len(files) > 1)
        require(all(re.fullmatch("[a-f0-9]{64}", value) for value in files.values()))
        require(pins(files) == digest)
        entries[digest] = files
    return entries


def inspect_model(path):
    check_path(path)
    files = {}
    for item in path.iterdir():
        check_path(item)
        require(item.name in NAMES and item.is_file())
        files[item.name] = sha256_file(item)
    record = provenance.load(path)
    require(record and provenance.assess(record)["deployable"])
    return files


def manifest(files):
    return (json.dumps(files, sort_keys=True, separators=(",", ":")) + "\n").encode()


def stage(store, digest, files, source):
    require(inspect_model(source) == files and pins(files) == digest)
    # Never stage unverified bytes directly from mutable job output.
    with tempfile.TemporaryDirectory(prefix="pg-pins-") as tmp:
        for name, sha in files.items():
            key = f"objects/{sha}"
            target = store.root / CATEGORY / key
            check_path(target)
            if not target.exists():
                snapshot = Path(tmp) / name
                with (source / name).open("rb") as src, snapshot.open("xb") as dst:
                    while chunk := src.read(1024 * 1024):
                        dst.write(chunk)
                require(sha256_file(snapshot) == sha)
                store.put_file(snapshot, CATEGORY, key, expected_sha256=sha)
                snapshot.unlink()
            store.verify_file(CATEGORY, key, sha)
    key = f"releases/{digest}.json"
    target = store.root / CATEGORY / key
    check_path(target)
    data = manifest(files)
    if not target.exists():
        store.put_bytes(data, CATEGORY, key)
    store.verify_file(CATEGORY, key, hashlib.sha256(data).hexdigest())


def recover(store, digest, files, destination):
    check_path(destination)
    require(not destination.exists() and pins(files) == digest)
    directory = store.root / CATEGORY
    marker = directory / "releases" / f"{digest}.json"
    check_path(marker)
    require(sha256_file(marker) == hashlib.sha256(manifest(files)).hexdigest())
    # Publish only after rechecking both the byte pins and current eligibility.
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp) / "restored"
        folder.mkdir()
        for name, sha in files.items():
            source = directory / "objects" / sha
            check_path(source)
            require(source.is_file() and sha256_file(source) == sha)
            with source.open("rb") as src, (folder / name).open("xb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
        require(inspect_model(folder) == files)
        folder.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "stage", "recover", "verify"))
    parser.add_argument("digest", nargs="?")
    parser.add_argument("directory", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        entries = catalog()
        if args.action == "check":
            print(json.dumps({"pins": len(entries)}))
            return 0
        root = resolve_storage_root(repo_root=ROOT)
        require(root and root.is_dir())
        store = CloudStorage(root)
        if args.action == "verify":
            for digest, files in entries.items():
                with tempfile.TemporaryDirectory() as tmp:
                    recover(store, digest, files, Path(tmp) / "test")
            print(json.dumps({"mount_recovered": len(entries)}))
        else:
            operation = stage if args.action == "stage" else recover
            require(args.directory and args.digest in entries)
            operation(store, args.digest, entries[args.digest], args.directory)
            print(json.dumps({"mount": args.action, "sha256": args.digest}))
        return 0
    except (StorageError, OSError, ValueError, KeyError, TypeError, provenance.ProvenanceError):
        print("Research storage check failed. Keep the source.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
