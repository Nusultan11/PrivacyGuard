"""Explicit, resumable local folder export through Workspace (D-53, D-62)."""

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import sys
import threading
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, closing, contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from ..document_ir import MAX_INPUT
from ..messages import BULK, bulk_error
from ..organization import _CREATOR_OWNER, _TRUSTED_SIDS, _security, _sid_text, load_active_policy
from ..policies import POLICY_VERSION
from ..protection import SUPPORTED_EXTENSIONS, ProtectionError, Workspace, default_home
from ..vault_keys import dpapi_sealer
from .enterprise import protect_or_text, read_file
from .launch import _claim, find_sandbox

LIMIT = 100_000
MAX_ENTRIES = 400_000
DEFAULT_WORKERS = min(6, max(2, (os.cpu_count() or 4) // 2))
MAX_IN_FLIGHT = MAX_INPUT
"""Source bytes being processed or waiting for their turn to be saved (one file may be this large)."""
MIN_FREE = 256 * 1024 * 1024
"""The job pauses before the disk of the destination or of the data folder has less than this."""
MAX_FAULTS = 16
"""The job pauses after this many failures of the computer (not of a document) without a saved copy."""

_UNREAD = bytes(32)
_FAULTS = frozenset({"BULK_IO", "SANDBOX_UNAVAILABLE", "VAULT_UNAVAILABLE", "NER_MODEL_UNAVAILABLE"})
_STOPS = frozenset({"ORG_POLICY_INVALID", "VAULT_INTEGRITY"})
_V2_JOBS = {"detection.v34": ("1.33.0", "1.32.0", "1.31.1", "1.31.0")}
"""Versions whose unfinished jobs used the same detection rules and can be continued."""


class _Stop(ProtectionError):
    """Ends the run: no later file could be handled either. Repeating the command resumes."""


class _Cancelled(Exception):
    pass


def _key(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=True).encode()).digest()


@lru_cache(maxsize=1)
def _current_user_sid():
    # Current process token pseudo-handle, TokenUser.
    token = ctypes.create_string_buffer(256)
    api = ctypes.windll.advapi32
    if not api.GetTokenInformation(ctypes.c_void_p(-4), 1, token, len(token), ctypes.byref(ctypes.c_ulong())):
        raise ctypes.WinError()
    return _sid_text(ctypes.c_void_p.from_buffer(token))


# Files and folders ------------------------------------------------------------------------------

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
        # Windows ignores the sharing mode of a handle that asks for attributes only, so ask for
        # FILE_TRAVERSE or FILE_READ_DATA as well.
        handle = create(str(path), 0x80 | (0x20 if directory else 0x1), 3 if directory else 1, None, 3, 0x02200000, None)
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
    try:
        for part in reversed((path, *path.parents)):
            _pin(stack, part)
        return path.resolve(strict=True)
    except FileNotFoundError:
        raise ProtectionError("INPUT_INVALID") from None


def _files(folder, skipped=None):
    """Supported files in a stable order. `skipped` counts everything left out, by reason."""
    skipped = Counter() if skipped is None else skipped
    files = []
    pending = [folder]
    visited = 0
    while pending:
        parent = pending.pop()
        try:
            with ExitStack() as stack:
                current = folder
                for part in parent.relative_to(folder).parts:
                    current /= part
                    _pin(stack, current)
                entries = stack.enter_context(os.scandir(parent))
                for entry in entries:
                    visited += 1
                    path = parent / entry.name
                    if visited > MAX_ENTRIES or len(path.parts) > 128:
                        raise ProtectionError("BATCH_LIMIT")
                    if entry.is_symlink() or entry.is_junction():
                        skipped["link"] += 1  # Never followed: its target is outside this folder.
                    elif entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                    elif path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                        skipped["unsupported"] += 1
                    elif entry.name.startswith("~$"):
                        skipped["temporary"] += 1
                    else:
                        if len(files) >= LIMIT:
                            raise ProtectionError("BATCH_LIMIT")
                        files.append(path)
        except OSError:
            skipped["folder"] += 1  # Its documents are unknown.
        except ProtectionError as error:
            if error.code != "INPUT_INVALID":
                raise
            skipped["folder"] += 1  # Replaced by a link, or kept by a cloud provider.
    return sorted(files, key=lambda p: p.as_posix())


@contextmanager
def _source(root, path):
    """Keep a source file and the folders above it in place while it is read."""
    with ExitStack() as stack:
        try:
            current = root
            for part in path.parent.relative_to(root).parts:
                current /= part
                _pin(stack, current)
            _pin(stack, path, False)
        except FileNotFoundError:
            raise ProtectionError("SOURCE_MISSING") from None
        except OSError:
            raise ProtectionError("FILE_UNREADABLE") from None
        except ProtectionError:
            raise ProtectionError("SOURCE_LINK") from None
        yield


@contextmanager
def _input(root, path):
    with _source(root, path):
        yield read_file(path)


def _stream_digest(root, path):
    """Hash a pinned source file without loading its bytes into memory."""
    with _source(root, path), path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size > MAX_INPUT:
            raise ProtectionError("RESOURCE_LIMIT")
        return hashlib.file_digest(stream, "sha256").digest()


def _digest(root, path):
    try:
        return _stream_digest(root, path)
    except (OSError, ProtectionError):
        return _UNREAD


def _matches(path, expected):
    with ExitStack() as stack:
        _pin(stack, path, False)
        _private(path)
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def _space(*folders):
    if any(shutil.disk_usage(folder).free < MIN_FREE for folder in folders):
        raise _Stop("BULK_SPACE")


# The journal ------------------------------------------------------------------------------------

@contextmanager
def _journal(db):
    """One durable transaction. A journal that cannot be written ends the run, not one file."""
    try:
        with db:
            yield
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        raise _Stop({sqlite3.SQLITE_FULL: "BULK_SPACE", sqlite3.SQLITE_CORRUPT: "VAULT_INTEGRITY",
                     sqlite3.SQLITE_NOTADB: "VAULT_INTEGRITY"}.get(code, "BULK_IO")) from None


def _opened(unseal, sealed):
    try:
        return unseal(sealed)
    except OSError:
        raise _Stop("VAULT_INTEGRITY") from None


def _open_journal(stack, path):
    db = stack.enter_context(closing(sqlite3.connect(path)))
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8_000_000)
    schema = "CREATE TABLE saved(id INTEGER PRIMARY KEY, source BLOB UNIQUE, receipt BLOB NOT NULL)"
    with _journal(db):
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        if not db.execute("SELECT 1 FROM sqlite_schema").fetchone():
            db.execute(schema)
        if db.execute("SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL").fetchall() != [(schema,)]:
            raise ProtectionError("VAULT_INTEGRITY")
    return db


def _snapshot(raw, header, legacy):
    """(binding, records) of a sealed snapshot that this command may continue."""
    binding, records = raw[:32], raw[32:]
    if binding not in legacy:
        line, _, records = raw.partition(b"\n")
        try:
            stored = json.loads(line)
        except ValueError:
            stored = None
        if type(stored) is not dict or stored.get("job") != header["job"]:
            raise ProtectionError("BULK_OTHER_RULES")
        for name, code in (("folders", "BULK_OTHER_FOLDERS"), ("rules", "BULK_OTHER_RULES"),
                           ("language", "BULK_OTHER_LANGUAGE")):
            if stored.get(name) != header[name]:
                raise ProtectionError(code)
        binding = hashlib.sha256(line).digest()
    if not records or len(records) % 64 or len(records) > LIMIT * 64:
        raise ProtectionError("VAULT_INTEGRITY")
    return binding, records


def _manifest(db, files, skipped, root, destination, header, legacy, seal, unseal, *, workers, notice):
    """The ordered (path, SHA-256) snapshot of this job, sealed before the first copy is saved."""
    paths = {_key(p.relative_to(root).as_posix()): p for p in files}
    with _journal(db):
        row = db.execute("SELECT receipt FROM saved WHERE id=0").fetchone()
        started = row is not None or db.execute("SELECT 1 FROM saved").fetchone()
    if row is None:
        if started or any(destination.iterdir()):
            raise ProtectionError("BULK_NOT_EMPTY")
        if skipped["folder"]:
            raise ProtectionError("BULK_SOURCE")
        if not files:
            raise ProtectionError("BULK_NO_FILES")
        records = bytearray()
        entries = list(paths.items())
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="privacyguard-manifest")
        try:
            for start in range(0, len(entries), 1000):
                batch = entries[start:start + 1000]
                for (name, _), digest in zip(batch, pool.map(lambda item: _digest(root, item[1]), batch)):
                    records += name + digest
                if len(records) % 64_000 == 0:
                    notice("snapshot", len(records) // 64)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        line = json.dumps(header, sort_keys=True).encode()
        binding = hashlib.sha256(line).digest()
        with _journal(db):
            db.execute("INSERT INTO saved VALUES(0,NULL,?)", (seal(line + b"\n" + records),))
    else:
        binding, records = _snapshot(_opened(unseal, row[0]), header, legacy)
    items = [(paths.pop(bytes(records[i:i+32]), None), bytes(records[i+32:i+64]))
             for i in range(0, len(records), 64)]
    job = _key(binding.hex(), hashlib.sha256(records).hexdigest()).hex()
    return job, items, len(paths)


def _uuid_valid(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


class _Copies:
    """Saved copies and their receipts. Used by one thread."""

    def __init__(self, db, folder, total, seal, unseal, job, policy_check):
        self._db, self._folder, self._total = db, folder, total
        self._seal, self._unseal, self._job, self._policy_check = seal, unseal, job, policy_check

    def bound(self, index, digest):
        """Whether this is the content first read for a file that was unreadable at the start."""
        stamp = _key(self._job, index, digest.hex())
        with _journal(self._db):
            prior = self._db.execute("SELECT receipt FROM saved WHERE id=?", (-index,)).fetchone()
            if prior is None:
                self._db.execute("INSERT INTO saved VALUES(?,NULL,?)", (-index, self._seal(stamp)))
        return prior is None or _opened(self._unseal, prior[0]) == stamp

    def find(self, identity):
        """(number, partial coverage, verified) of the copy with this content, or None."""
        with _journal(self._db):
            row = self._db.execute("SELECT id, receipt FROM saved WHERE source=?", (identity,)).fetchone()
        if not row:
            return None
        number, receipt = row
        try:
            data = json.loads(_opened(self._unseal, receipt))
        except ValueError:
            raise _Stop("VAULT_INTEGRITY") from None
        # A repeat can be saved before the file it repeats: that one failed or was unreadable first.
        if (type(data) is not list or len(data) != 7 or data[:3] != [self._job, number, identity.hex()]
                or data[3] not in SUPPORTED_EXTENSIONS or not _uuid_valid(data[5]) or not 1 <= number <= self._total):
            raise _Stop("VAULT_INTEGRITY")
        target = self._folder / f"{number:06d}{data[3]}"
        partial = self._folder / (data[5] + ".partial")
        if os.path.lexists(partial):
            if not stat.S_ISREG(_check(partial).st_mode):
                raise ProtectionError("OUTPUT_UNVERIFIED")
            if not os.path.lexists(target) and _matches(partial, data[4]):
                self._policy_check()
                os.link(partial, target)
            partial.unlink()
        if not os.path.lexists(target):
            return number, data[6], False
        if not _matches(target, data[4]):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        return number, data[6], True

    def without_source(self, index, expected):
        """The verified copy of a file that is gone or was changed, by its place in the snapshot."""
        with _journal(self._db):
            row = self._db.execute("SELECT source FROM saved WHERE id=?", (index,)).fetchone()
        identities = [row[0]] if row else []
        if expected != _UNREAD:
            identities += [_key(suffix, expected.hex()) for suffix in sorted(SUPPORTED_EXTENSIONS)]
        for identity in identities:
            found = self.find(identity)
            if found and found[2]:
                return found
        return None

    def publish(self, index, identity, output, partial_coverage):
        suffix = Path(output.name).suffix.lower()
        target = self._folder / f"{index:06d}{suffix}"
        if os.path.lexists(target):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        token = uuid4().hex
        expected = hashlib.sha256(output.content).hexdigest()
        receipt = self._seal(json.dumps(
            [self._job, index, identity.hex(), suffix, expected, token, partial_coverage]).encode())
        with _journal(self._db):
            self._db.execute("INSERT INTO saved VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET receipt=excluded.receipt "
                             "WHERE source=excluded.source", (index, identity, receipt))
            if not self._db.execute("SELECT changes()").fetchone()[0]:
                raise _Stop("VAULT_INTEGRITY")
        temporary = self._folder / (token + ".partial")
        stream = temporary.open("xb")
        try:
            with stream:
                stream.write(output.content)
                stream.flush()
                os.fsync(stream.fileno())
            if not _matches(temporary, expected):
                raise ProtectionError("OUTPUT_UNVERIFIED")
            self._policy_check()
            os.link(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)


# Processing -------------------------------------------------------------------------------------

def _protect_one(workspace, name, blob, language, progress=None):
    """Protect one document as a folder export does. Every failure stays with this document."""
    try:
        session = workspace.analyze(name, blob, progress=progress)
        try:
            output, refused = protect_or_text(workspace, session, reversible=False, progress=progress, language=language)
            return output, refused is not None or not session.complete
        finally:
            workspace.close(session.session_id)
    except ProtectionError:
        if not blob:
            raise ProtectionError("SOURCE_EMPTY") from None
        raise
    except _Cancelled:
        raise
    except OSError:
        raise ProtectionError("BULK_IO") from None
    except Exception:
        raise ProtectionError("INTERNAL") from None


def _nothing(*_):
    pass


def export(workspace, source, destination, home, sealer, report, *, detail=_nothing, notice=_nothing, language="ru",
           live=False, workers=1):
    """Protect every supported file under `source` into `destination`; repeat to resume.

    `report(index, total, status)` and `detail(index, number, partial, code, path)` are called once per file
    in order, `notice(kind, count)` for the snapshot and for everything left out. Returns 0 only when every
    file of the snapshot has a verified copy and no document was added to the folder since."""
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
        _space(destination, home)
        folders = str(source), str(destination), destination.stat().st_ino
        header = {"job": "bulk-v3", "folders": _key(*folders).hex(), "language": language,
                  "rules": _key(POLICY_VERSION, policy.source, policy.digest, policy.default_profile).hex()}
        legacy = {_key("bulk-v2", version, *folders, policy.source, policy.digest, policy.default_profile, language)
                  for version in _V2_JOBS.get(POLICY_VERSION, ())}
        # Folders deeper than 260 characters need the extended form unless Windows was configured for them.
        root = Path("\\\\?\\" + str(source)) if os.name == "nt" else source
        skipped = Counter()
        files = _files(root, skipped)
        seal, unseal = sealer
        db = _open_journal(stack, journal)
        job, items, added = _manifest(db, files, skipped, root, destination, header, legacy, seal, unseal,
                                      workers=workers, notice=notice)
        del files
        for kind in ("unsupported", "temporary", "link", "folder"):
            if skipped[kind]:
                notice(kind, skipped[kind])
        if added:
            notice("added", added)

        def policy_check():
            active = load_active_policy(home) if live else workspace.policy
            current = active.policy
            if current is None:
                raise _Stop(active.error or "ORG_POLICY_INVALID")
            if (current.source, current.digest) != (policy.source, policy.digest):
                raise _Stop("BULK_OTHER_RULES")

        copies = _Copies(db, destination, len(items), seal, unseal, job, policy_check)
        failures = _process(workspace, copies, items, root, language, workers, report, detail,
                            check=lambda: (policy_check(), _space(destination, home)),
                            gone="FILE_UNREADABLE" if skipped["folder"] else "SOURCE_MISSING")
        return int(bool(failures or added or skipped["folder"]))


def _process(workspace, copies, items, root, language, workers, report, detail, *, check, gone):
    """Ordered pipeline with bounded memory: documents are analyzed and protected concurrently, each in its
    own single-use workers (SR-02), while receipts, copies and progress commit in the order of the snapshot."""
    failures = faults = held = 0
    pending: deque = deque()
    running: set[bytes] = set()
    cancelled = threading.Event()

    def progress(_stage, _value):
        if cancelled.is_set():
            raise _Cancelled

    def finish(index, status, number, partial=False, code=None):
        nonlocal failures, faults
        failures += status == "failed"
        if status == "saved":
            faults = 0
        detail(index, number, partial, code, items[index - 1][0])
        report(index, len(items), status)
        if status == "failed" and code in _FAULTS:
            faults += 1
            if faults >= MAX_FAULTS:
                raise _Stop(code)

    def failed(error):
        """The code of a failure of one file; a failure that ends the run is raised again."""
        if isinstance(error, ProtectionError):
            if isinstance(error, _Stop) or error.code in _STOPS:
                raise error
            return error.code
        return "BULK_IO"

    def drain():
        nonlocal held
        index, size, number, identity, outcome = pending.popleft()
        held -= size
        if identity is None:
            finish(index, *outcome)
            return
        code = None
        partial = False
        # Windows delivers Ctrl+C to this thread only between two waits, never during one without an end.
        while not outcome.done():
            wait((outcome,), timeout=0.5)
        try:
            output, partial = outcome.result()
            copies.publish(number, identity, output, partial)
        except (ProtectionError, OSError) as error:
            code = failed(error)
        finally:
            running.discard(identity)
        if code:
            finish(index, "failed", index, False, code)
        else:
            finish(index, "saved", number, partial)

    def admit(index, path, expected):
        """Queue one file: its outcome when that is already known, otherwise its processing."""
        nonlocal held
        if path is not None and expected != _UNREAD:
            identity = _key(path.suffix.lower(), expected.hex())
            if identity not in running:
                found = copies.find(identity)
                if found and found[2]:
                    try:
                        digest = _stream_digest(root, path)
                    except ProtectionError as error:
                        code = failed(error)
                        if code == "SOURCE_MISSING":
                            return "resumed" if found[0] == index else "duplicate", found[0], found[1], "BULK_COPY_KEPT"
                        return "failed", index, False, code
                    except OSError:
                        return "failed", index, False, "FILE_UNREADABLE"
                    if digest != expected:
                        return "failed", index, False, "SOURCE_CHANGED"
                    return "resumed" if found[0] == index else "duplicate", found[0], found[1]
        code = gone
        blob = None
        if path is not None:
            try:
                size = path.lstat().st_size
            except OSError:
                size = 0
            while pending and held + min(size, MAX_INPUT) > MAX_IN_FLIGHT:
                drain()
            try:
                with _input(root, path) as blob:
                    digest = hashlib.sha256(blob).digest()
                if copies.bound(index, digest) if expected == _UNREAD else digest == expected:
                    code = None
                else:
                    code = "SOURCE_CHANGED"
            except ProtectionError as error:
                code = failed(error)
        if code:
            del blob
            kept = copies.without_source(index, expected)
            if kept and code == "SOURCE_MISSING":
                # The copy of the admitted version is complete and there is nothing left to protect.
                return "resumed" if kept[0] == index else "duplicate", kept[0], kept[1], "BULK_COPY_KEPT"
            return "failed", index, False, code
        identity = _key(path.suffix.lower(), digest.hex())
        while identity in running:  # The same content is in work: its copy serves both.
            drain()
        found = copies.find(identity)
        if found and found[2]:
            return "resumed" if found[0] == index else "duplicate", found[0], found[1]
        while pending and held + len(blob) > MAX_IN_FLIGHT:
            drain()
        held += len(blob)
        running.add(identity)
        # A receipt without its copy keeps its number, also when its own source is gone by now.
        pending.append((index, len(blob), found[0] if found else index, identity,
                        executor.submit(_protect_one, workspace, path.name, blob, language, progress)))
        return None

    executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="privacyguard-bulk")
    try:
        for index, (path, expected) in enumerate(items, 1):
            while len(pending) >= workers * 2:
                drain()
            check()
            try:
                known = admit(index, path, expected)
            except (ProtectionError, OSError) as error:
                known = "failed", index, False, failed(error)
            if known is not None:
                pending.append((index, 0, index, None, known))
            # Report what is ready at once, so that rechecking saved copies streams smoothly.
            while pending and (pending[0][3] is None or pending[0][4].done()):
                drain()
        while pending:
            drain()
    finally:
        cancelled.set()
        executor.shutdown(wait=True, cancel_futures=True)
    return failures


# Command ----------------------------------------------------------------------------------------

@contextmanager
def _awake():
    """Keep an unattended computer from going to sleep in the middle of a job."""
    kernel = ctypes.windll.kernel32 if os.name == "nt" else None
    if kernel is not None:
        kernel.SetThreadExecutionState(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    try:
        yield
    finally:
        if kernel is not None:
            kernel.SetThreadExecutionState(0x80000000)


def main():
    from .server import _default_language

    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")  # A redirected output may not know Kazakh or Russian letters.
    parser = argparse.ArgumentParser(description=BULK[_default_language()]["intro"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--save-to", required=True, type=Path)
    parser.add_argument("--language", choices=BULK, default=_default_language())
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--names", action="store_true", help=BULK[_default_language()]["names"])
    args = parser.parse_args()
    words = BULK[args.language]
    counts = Counter()
    unprotected = {}  # Documents outside the list, by reason.
    total = 0
    code = 1
    workspace = None
    print(words["intro"], flush=True)

    def detail(index, number, partial, code, path):
        if partial:
            counts["partial"] += 1
            print(number, words["partial"])
        if code:
            print(index, bulk_error(code, args.language))
            if args.names and path is not None:
                print(index, str(path).removeprefix("\\\\?\\"))
        if number != index:
            print(index, "->", number)

    def report(index, count, status):
        nonlocal total
        total = count
        counts[status] += 1
        print(f"{index}/{count}", words[status], flush=True)

    def notice(kind, count):
        if kind in ("folder", "added"):
            unprotected[kind] = count
        print(words[kind].format(count), flush=True)

    try:
        home = default_home()
        home.mkdir(parents=True, exist_ok=True)
        with _awake(), ExitStack() as stack:
            home = _folder(stack, home)
            _private(home)
            with ExitStack() as starting:
                if not _claim(starting, home, "startup.lock") or not _claim(stack, home, "server.lock"):
                    raise ProtectionError("APP_BUSY")
                (home / "instance.json").unlink(missing_ok=True)
            try:
                sandbox, _ = find_sandbox()
            except LookupError:
                raise ProtectionError("SANDBOX_UNAVAILABLE") from None
            workspace = Workspace(home, sandbox)
            code = export(workspace, args.source, args.save_to, home,
                          dpapi_sealer(b"PrivacyGuard bulk v2"), report, detail=detail, notice=notice,
                          language=args.language, live=True, workers=args.workers)
    except KeyboardInterrupt:
        code = 130
    except ProtectionError as error:
        print(bulk_error(error.code, args.language))
    except OSError:
        print(bulk_error("BULK_IO", args.language))
    except Exception:
        print(bulk_error("INTERNAL", args.language))
    states = "saved", "resumed", "duplicate", "failed"
    pending = total - sum(counts[key] for key in states)
    print(*(f"{words[key]} {counts[key]}" for key in states), words["partial"], counts["partial"],
          words["pending"], pending if total else "?")
    for kind, count in unprotected.items():  # Said before the first file, now out of sight.
        print(words[kind].format(count))
    if workspace is not None and workspace.audit_failures:
        print(words["audit"].format(workspace.audit_failures))
    listed = total and not pending and not counts["failed"]  # Repeating cannot protect the other documents.
    print(words["paused" if code == 130 else "complete" if not code else "listed" if listed and unprotected
                else "incomplete"], flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
