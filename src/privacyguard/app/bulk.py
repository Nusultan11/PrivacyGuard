"""Explicit local folder export. Re-run the same command to resume an interrupted save."""

import argparse
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import ExitStack, closing
from pathlib import Path
from uuid import uuid4

from .. import __version__
from ..protection import SUPPORTED_EXTENSIONS, ProtectionError, Workspace, default_home
from ..vault_keys import dpapi_sealer
from .enterprise import read_file
from .launch import _claim, find_sandbox

LIMIT = 100_000


def _key(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).digest()


def _local_folder(path):
    path = path.absolute()
    if os.name == "nt":
        import ctypes

        if len(path.drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
            raise ProtectionError("INPUT_INVALID")
        for part in reversed((path, *path.parents)):
            if part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ProtectionError("INPUT_INVALID")
    return path.resolve(strict=True)


def _files(folder):
    files = []
    for path in folder.iterdir():
        if path.suffix.lower() in SUPPORTED_EXTENSIONS and not path.name.startswith("~$"):
            if len(files) >= LIMIT:
                raise ProtectionError("BATCH_LIMIT")
            files.append(path)
    if not files:
        raise ProtectionError("INPUT_INVALID")
    return sorted(files, key=lambda path: path.name)


def _digest(path):
    if path.is_symlink() or not path.is_file():
        raise ProtectionError("FILE_UNREADABLE")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _save(workspace, db, folder, index, source, seal, unseal, job):
    if source.is_symlink() or not source.is_file():
        raise ProtectionError("FILE_UNREADABLE")
    blob = read_file(source)
    digest = hashlib.sha256(blob).digest()
    existing = db.execute("SELECT source FROM saved WHERE id=?", (index,)).fetchone()
    if existing and existing[0] != digest:
        raise ProtectionError("INPUT_INVALID")
    row = db.execute("SELECT id, receipt FROM saved WHERE source=?", (digest,)).fetchone()
    if row:
        number, receipt = row
        data = json.loads(unseal(receipt))
        if data[:3] != [job.hex(), number, digest.hex()] or data[3] not in SUPPORTED_EXTENSIONS:
            raise ProtectionError("VAULT_INTEGRITY")
        target = folder / f"{number:06d}{data[3]}"
        if target.exists():
            if _digest(target).hex() != data[4]:
                raise ProtectionError("OUTPUT_UNVERIFIED")
            return "duplicate" if number != index else "resumed"
        if number != index:
            raise ProtectionError("FILE_UNREADABLE")
    session = workspace.analyze(source.name, blob)
    try:
        output = workspace.protect(session.session_id, reversible=False, text_only=not session.complete)
    finally:
        workspace.close(session.session_id)
    suffix = Path(output.name).suffix.lower()
    target = folder / f"{index:06d}{suffix}"
    if target.exists() or target.is_symlink():
        raise ProtectionError("OUTPUT_UNVERIFIED")
    # Commit the intent before publishing. A crash after publication is reconciled by digest.
    receipt = seal(json.dumps([job.hex(), index, digest.hex(), suffix,
                               hashlib.sha256(output.content).hexdigest()]).encode())
    with db:
        db.execute("INSERT INTO saved VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET receipt=excluded.receipt "
                   "WHERE source=excluded.source", (index, digest, receipt))
        if not db.execute("SELECT changes()").fetchone()[0]:
            raise ProtectionError("INPUT_INVALID")
    temporary = folder / (uuid4().hex + ".partial")
    stream = temporary.open("xb")
    try:
        with stream:
            stream.write(output.content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)  # Atomic publication without replacing an existing file.
    finally:
        temporary.unlink(missing_ok=True)
    return "saved"


def export(workspace, source, destination, home, sealer, report):
    source, destination = _local_folder(source), _local_folder(destination)
    if source == destination or not destination.is_dir() or workspace.policy.policy is None:
        raise ProtectionError("INPUT_INVALID")
    files = _files(source)
    job = _key(__version__, str(source), str(destination), workspace.policy.policy.digest, [p.name for p in files])
    journal = home / (_key(str(destination)).hex() + ".db")
    seal, unseal = sealer
    with closing(sqlite3.connect(journal)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS saved(id INTEGER PRIMARY KEY, source BLOB UNIQUE, receipt BLOB)")
            header = db.execute("SELECT receipt FROM saved WHERE id=0").fetchone()
            if header is None:
                if any(destination.iterdir()):
                    raise ProtectionError("INPUT_INVALID")
                db.execute("INSERT INTO saved VALUES(0,NULL,?)", (seal(job),))
            elif unseal(header[0]) != job:
                raise ProtectionError("INPUT_INVALID")
        failures = 0
        for index, path in enumerate(files, 1):
            try:
                status = _save(workspace, db, destination, index, path, seal, unseal, job)
            except (ProtectionError, OSError):
                failures += 1
                status = "failed"
            report(index, len(files), status)
        return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description="Mask a flat folder locally without restoration. Ctrl+C to pause.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--save-to", required=True, type=Path, help="Empty local NTFS folder, or same folder to resume")
    args = parser.parse_args()
    try:
        home = default_home()
        home.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            with ExitStack() as starting:
                if not _claim(starting, home, "startup.lock") or not _claim(stack, home, "server.lock"):
                    raise ProtectionError("APP_BUSY")
                (home / "instance.json").unlink(missing_ok=True)
            sandbox, _ = find_sandbox()
            return export(Workspace(home, sandbox), args.source, args.save_to, home,
                          dpapi_sealer(b"PrivacyGuard bulk v1"), lambda i, n, state: print(i, n, state, flush=True))
    except KeyboardInterrupt:
        return 130
    except Exception:
        print("Export stopped. Check local folders, free space and application availability.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
