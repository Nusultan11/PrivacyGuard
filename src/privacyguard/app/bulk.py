"""Explicit, resumable local folder export through Workspace."""

import argparse
import ctypes
import hashlib
import json
import os
import sqlite3
import stat
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .. import __version__
from ..messages import BULK, bulk_error
from ..organization import _CREATOR_OWNER, _TRUSTED_SIDS, _security, load_active_policy
from ..protection import SUPPORTED_EXTENSIONS, ProtectionError, Workspace, default_home
from ..vault_keys import dpapi_sealer
from .enterprise import read_file
from .launch import _claim, find_sandbox

LIMIT = 100_000
DEFAULT_WORKERS = min(8, max(2, (os.cpu_count() or 4) // 2))


def _key(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).digest()


_CACHED_USER_SID = None


def _current_user_sid():
    global _CACHED_USER_SID
    if _CACHED_USER_SID is not None:
        return _CACHED_USER_SID
    # Current process token pseudo-handle, TokenUser.
    token = ctypes.create_string_buffer(256)
    api = ctypes.windll.advapi32
    if not api.GetTokenInformation(ctypes.c_void_p(-4), 1, token, len(token), ctypes.byref(ctypes.c_ulong())):
        raise ctypes.WinError()
    sid = ctypes.c_wchar_p()
    if not api.ConvertSidToStringSidW(ctypes.c_void_p.from_buffer(token), ctypes.byref(sid)):
        raise ctypes.WinError()
    try:
        _CACHED_USER_SID = sid.value
    finally:
        ctypes.windll.kernel32.LocalFree(sid)
    return _CACHED_USER_SID


def _private(path):
    if os.name != "nt":
        return
    allowed = _TRUSTED_SIDS | {_current_user_sid(), _CREATOR_OWNER}
    owner, entries = _security(path)
    if owner not in allowed or entries is None or any(
        kind != 1 and (kind != 0 or principal not in allowed)
        for kind, _, _, principal in entries
    ):
        raise ProtectionError("INPUT_INVALID")


def _check(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ProtectionError("INPUT_INVALID")
    return info


def _pin(stack, path, directory=True):
    """Deny rename/delete while walking Windows paths, and writes while reading a file."""
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        create = kernel.CreateFileW
        create.restype = ctypes.c_void_p
        handle = create(str(path), 0x80, 3 if directory else 1, None, 3, 0x02200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError()
        stack.callback(kernel.CloseHandle, ctypes.c_void_p(handle))
    info = _check(path)
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
        raise ProtectionError("INPUT_INVALID")


def _folder(stack, path):
    path = path.absolute()
    if os.name == "nt":
        fs = ctypes.create_unicode_buffer(32)
        kernel = ctypes.windll.kernel32
        if (len(path.drive) != 2 or kernel.GetDriveTypeW(path.anchor) != 3
                or not kernel.GetVolumeInformationW(path.anchor, None, 0, None, None, None, fs, len(fs))
                or fs.value != "NTFS"):
            raise ProtectionError("INPUT_INVALID")
    for part in reversed((path, *path.parents)):
        _pin(stack, part)
    return path.resolve(strict=True)


def _files(folder):
    files = []
    pending = [folder]
    visited = 0
    while pending:
        parent = pending.pop()
        with ExitStack() as stack:
            current = folder
            for part in parent.relative_to(folder).parts:
                current /= part
                _pin(stack, current)
            for path in parent.iterdir():
                visited += 1
                if visited > 400_000 or len(path.parts) > 128:
                    raise ProtectionError("BATCH_LIMIT")
                if path.is_symlink() or (os.name == "nt" and path.is_junction()):
                    raise ProtectionError("INPUT_INVALID")
                if path.is_dir():
                    _check(path)
                    pending.append(path)
                elif path.suffix.lower() in SUPPORTED_EXTENSIONS and not path.name.startswith("~$"):
                    if len(files) >= LIMIT:
                        raise ProtectionError("BATCH_LIMIT")
                    files.append(path)
    return sorted(files, key=lambda p: p.as_posix())


@contextmanager
def _input(root, path):
    with ExitStack() as stack:
        current = root
        for part in path.parent.relative_to(root).parts:
            current /= part
            _pin(stack, current)
        _pin(stack, path, False)
        yield read_file(path)


def _manifest(db, files, root, destination, binding, seal, unseal, *, workers=1):
    paths = {_key(p.relative_to(root).as_posix()): p for p in files}
    header = db.execute("SELECT receipt FROM saved WHERE id=0").fetchone()
    if header is None:
        if not files or any(destination.iterdir()) or db.execute("SELECT 1 FROM saved").fetchone():
            raise ProtectionError("INPUT_INVALID")

        def _hash_one(item):
            name, path = item
            try:
                with _input(root, path) as blob:
                    digest = hashlib.sha256(blob).digest()
            except (OSError, ProtectionError):
                digest = bytes(32)
            return name + digest

        records = bytearray()
        if workers > 1 and len(paths) >= 64:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="privacyguard-manifest") as pool:
                for rec in pool.map(_hash_one, paths.items()):
                    records.extend(rec)
        else:
            for item in paths.items():
                records.extend(_hash_one(item))
        with db:
            db.execute("INSERT INTO saved VALUES(0,NULL,?)", (seal(binding + records),))
    else:
        raw = unseal(header[0])
        if raw[:32] != binding or len(raw) <= 32 or (len(raw) - 32) % 64 or len(raw) > 32 + LIMIT * 64:
            raise ProtectionError("INPUT_INVALID")
        records = raw[32:]
    items = [(paths.pop(bytes(records[i:i+32]), None), bytes(records[i+32:i+64]))
             for i in range(0, len(records), 64)]
    if paths:
        raise ProtectionError("INPUT_INVALID")
    return _key(binding.hex(), hashlib.sha256(records).hexdigest()).hex(), items


def _matches(path, expected):
    with ExitStack() as stack:
        _pin(stack, path, False)
        _private(path)
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def _protect_one(workspace, name, blob, language):
    session = workspace.analyze(name, blob)
    try:
        partial_coverage = not session.complete
        output = workspace.protect(session.session_id, reversible=False, text_only=partial_coverage, language=language)
        return output, partial_coverage
    finally:
        workspace.close(session.session_id)


def _publish(db, folder, index, identity, output, partial_coverage, seal, job, policy_check):
    suffix = Path(output.name).suffix.lower()
    target = folder / f"{index:06d}{suffix}"
    if os.path.lexists(target):
        raise ProtectionError("OUTPUT_UNVERIFIED")
    token = uuid4().hex
    expected = hashlib.sha256(output.content).hexdigest()
    receipt = seal(json.dumps([job, index, identity.hex(), suffix, expected, token, partial_coverage]).encode())
    with db:
        db.execute("INSERT INTO saved VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET receipt=excluded.receipt "
                   "WHERE source=excluded.source", (index, identity, receipt))
        if not db.execute("SELECT changes()").fetchone()[0]:
            raise ProtectionError("VAULT_INTEGRITY")
    temporary = folder / (token + ".partial")
    stream = temporary.open("xb")
    try:
        with stream:
            stream.write(output.content)
            stream.flush()
            os.fsync(stream.fileno())
        if not _matches(temporary, expected):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        policy_check()
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return "saved", index, partial_coverage


def _check_existing(db, folder, index, identity, unseal, job, policy_check):
    row = db.execute("SELECT id, receipt FROM saved WHERE source=?", (identity,)).fetchone()
    if not row:
        return None
    number, receipt = row
    data = json.loads(unseal(receipt))
    if (data[:3] != [job, number, identity.hex()] or data[3] not in SUPPORTED_EXTENSIONS
            or len(data) != 7 or not _uuid_valid(data[5]) or not 1 <= number <= index):
        raise ProtectionError("VAULT_INTEGRITY")
    target = folder / f"{number:06d}{data[3]}"
    partial = folder / (data[5] + ".partial")
    if os.path.lexists(partial):
        if not stat.S_ISREG(_check(partial).st_mode):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        if not os.path.lexists(target) and _matches(partial, data[4]):
            policy_check()
            os.link(partial, target)
        partial.unlink()
    if os.path.lexists(target):
        if not _matches(target, data[4]):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        return ("duplicate" if number != index else "resumed"), number, data[6]
    if number != index:
        raise ProtectionError("FILE_UNREADABLE")
    return None


def _save(workspace, db, folder, index, source, blob, digest, seal, unseal, job, policy_check, language):
    identity = _key(source.suffix.lower(), digest.hex())
    existing = _check_existing(db, folder, index, identity, unseal, job, policy_check)
    if existing is not None:
        return existing
    output, partial_coverage = _protect_one(workspace, source.name, blob, language)
    return _publish(db, folder, index, identity, output, partial_coverage, seal, job, policy_check)


def _uuid_valid(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def export(workspace, source, destination, home, sealer, report, *, detail=None, language="ru", live=False,
           workers=1):
    if type(workers) is not int or not 1 <= workers <= 16:
        raise ProtectionError("INPUT_INVALID")
    with ExitStack() as stack:
        source, destination, home = (_folder(stack, p) for p in (source, destination, home))
        policy = workspace.policy.policy
        if (source.is_relative_to(destination) or destination.is_relative_to(source) or policy is None
                or home.is_relative_to(destination) or home.is_relative_to(source)):
            raise ProtectionError("INPUT_INVALID")
        _private(destination)
        _private(home)
        journal = home / (_key(str(destination).casefold()).hex() + ".db")
        for path in (journal, Path(str(journal) + "-journal"), Path(str(journal) + "-wal"), Path(str(journal) + "-shm")):
            if os.path.lexists(path):
                if _check(path).st_nlink != 1 or not path.is_file():
                    raise ProtectionError("VAULT_INTEGRITY")
                _private(path)
        if not _claim(stack, home, "bulk.lock"):
            raise ProtectionError("APP_BUSY")
        files = _files(source)
        binding = _key("bulk-v2", __version__, str(source), str(destination), destination.stat().st_ino,
                       policy.source, policy.digest, policy.default_profile, language)
        seal, unseal = sealer
        db = stack.enter_context(closing(sqlite3.connect(journal)))
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8_000_000)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        schema = "CREATE TABLE saved(id INTEGER PRIMARY KEY, source BLOB UNIQUE, receipt BLOB NOT NULL)"
        if not db.execute("SELECT 1 FROM sqlite_schema").fetchone():
            db.execute(schema)
        if db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL").fetchall() != [(schema,)]:
            raise ProtectionError("VAULT_INTEGRITY")
        job, items = _manifest(db, files, source, destination, binding, seal, unseal, workers=workers)

        def policy_check():
            current = load_active_policy(home).policy if live else workspace.policy.policy
            if current is None or (current.source, current.digest) != (policy.source, policy.digest):
                raise ProtectionError("ORG_POLICY_INVALID")

        def _read_and_verify(index, path, expected):
            if path is None:
                raise ProtectionError("FILE_UNREADABLE")
            with _input(source, path) as blob:
                digest = hashlib.sha256(blob).digest()
                if expected == bytes(32):
                    # A file unreadable at admission is bound on its first successful read.
                    stamp = _key(job, index, digest.hex())
                    prior = db.execute("SELECT receipt FROM saved WHERE id=?", (-index,)).fetchone()
                    if prior is None:
                        with db:
                            db.execute("INSERT INTO saved VALUES(?,NULL,?)", (-index, seal(stamp)))
                    elif unseal(prior[0]) != stamp:
                        raise ProtectionError("INPUT_INVALID")
                elif digest != expected:
                    raise ProtectionError("INPUT_INVALID")
                return blob, digest

        failures = missing = 0
        total = len(items)
        if workers == 1:
            for index, (path, expected) in enumerate(items, 1):
                policy_check()
                try:
                    if path is None:
                        missing += 1
                    blob, digest = _read_and_verify(index, path, expected)
                    status, number, partial = _save(workspace, db, destination, index, path, blob, digest,
                                                    seal, unseal, job, policy_check, language)
                    del blob
                    code = None
                except (ProtectionError, OSError) as error:
                    if isinstance(error, ProtectionError) and error.code in ("ORG_POLICY_INVALID", "VAULT_INTEGRITY"):
                        raise
                    failures += 1
                    status, number, partial = "failed", index, False
                    code = error.code if isinstance(error, ProtectionError) else "BULK_IO"
                if detail:
                    detail(index, number, partial, code)
                report(index, total, status)
        else:
            # Bounded-memory ordered pipeline: analyze+protect run concurrently in worker threads
            # (each using its own single-use AppContainer worker per SR-02), while SQLite receipts,
            # atomic publication, duplicate detection, and progress reporting commit in strict ordinal order.
            window_limit = workers * 2
            pending: deque = deque()
            inflight_identities: set[bytes] = set()
            executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="privacyguard-bulk")

            def _drain_one():
                nonlocal failures
                entry = pending.popleft()
                kind = entry[0]
                if kind == "ready":
                    _, index, status, number, partial, code = entry
                else:
                    _, index, identity, future = entry
                    try:
                        output, partial_coverage = future.result()
                        policy_check()
                        status, number, partial = _publish(
                            db, destination, index, identity, output, partial_coverage, seal, job, policy_check
                        )
                        del output
                        code = None
                    except (ProtectionError, OSError) as error:
                        if isinstance(error, ProtectionError) and error.code in ("ORG_POLICY_INVALID", "VAULT_INTEGRITY"):
                            raise
                        failures += 1
                        status, number, partial = "failed", index, False
                        code = error.code if isinstance(error, ProtectionError) else "BULK_IO"
                    finally:
                        inflight_identities.discard(identity)
                if detail:
                    detail(index, number, partial, code)
                report(index, total, status)

            try:
                for index, (path, expected) in enumerate(items, 1):
                    while len(pending) >= window_limit:
                        _drain_one()
                    policy_check()
                    try:
                        if path is None:
                            missing += 1
                        blob, digest = _read_and_verify(index, path, expected)
                        identity = _key(path.suffix.lower(), digest.hex())
                        # If an earlier ordinal with the same (suffix, digest) is still in flight,
                        # drain until it commits so duplicate detection stays exact (number < index).
                        while identity in inflight_identities:
                            _drain_one()
                        existing = _check_existing(db, destination, index, identity, unseal, job, policy_check)
                        if existing is not None:
                            del blob
                            status, number, partial = existing
                            pending.append(("ready", index, status, number, partial, None))
                        else:
                            inflight_identities.add(identity)
                            future = executor.submit(_protect_one, workspace, path.name, blob, language)
                            del blob
                            pending.append(("future", index, identity, future))
                    except (ProtectionError, OSError) as error:
                        if isinstance(error, ProtectionError) and error.code in ("ORG_POLICY_INVALID", "VAULT_INTEGRITY"):
                            raise
                        failures += 1
                        code = error.code if isinstance(error, ProtectionError) else "BULK_IO"
                        pending.append(("ready", index, "failed", index, False, code))
                    # Commit any leading ready items immediately so resume/recheck streams smoothly.
                    while pending and (pending[0][0] == "ready" or pending[0][3].done()):
                        _drain_one()
                while pending:
                    _drain_one()
            finally:
                executor.shutdown(wait=True, cancel_futures=True)
        if missing:
            raise ProtectionError("INPUT_INVALID")
        return int(bool(failures))


def main():
    from .server import _default_language

    parser = argparse.ArgumentParser(description=BULK[_default_language()][0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--save-to", required=True, type=Path)
    parser.add_argument("--language", choices=BULK, default=_default_language())
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    args = parser.parse_args()
    words = BULK[args.language]
    labels = dict(zip(("saved", "resumed", "duplicate", "failed"), words[1:5]))
    counts = Counter()
    print(words[0], flush=True)

    def detail(index, number, partial, code):
        if partial:
            counts["partial"] += 1
            print(number, words[5])
        if code:
            print(number, bulk_error(code, args.language))
        if not code and number != index:
            print(index, "->", number)

    def report(index, total, status):
        counts[status] += 1
        print(f"{index}/{total}", labels[status], flush=True)

    try:
        home = default_home()
        home.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            home = _folder(stack, home)
            _private(home)
            with ExitStack() as starting:
                if not _claim(starting, home, "startup.lock") or not _claim(stack, home, "server.lock"):
                    raise ProtectionError("APP_BUSY")
                (home / "instance.json").unlink(missing_ok=True)
            sandbox, _ = find_sandbox()
            return export(Workspace(home, sandbox), args.source, args.save_to, home,
                          dpapi_sealer(b"PrivacyGuard bulk v2"), report,
                          detail=detail, language=args.language, live=True, workers=args.workers)
    except KeyboardInterrupt:
        print(words[6])
        return 130
    except ProtectionError as error:
        print(bulk_error(error.code, args.language))
        return 1
    except Exception:
        print(words[7])
        return 1
    finally:
        print(*(f"{label} {counts[key]}" for key, label in labels.items()), words[5], counts["partial"])


if __name__ == "__main__":
    raise SystemExit(main())
