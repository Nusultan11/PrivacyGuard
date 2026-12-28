"""Window-side enterprise services: batch queues, Explorer intake and the administrator's draft.

Everything here keeps document bytes and results in memory only, bounded and expiring like the
single-document flow (SR-07, D-21). The administrator's draft is the only file: the plain
dictionary source, sealed with DPAPI for the administrator's own Windows account.
"""

import csv
import hashlib
import io
import json
import os
import re
import threading
import time
import zipfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4

from .._files import replace_file
from ..categories import CATEGORIES
from ..document_ir import MAX_INPUT
from ..organization import PolicyError, compile_source, source_from_policy, template_source
from ..protection import SUPPORTED_EXTENSIONS, Output, ProtectionError, Session, Workspace, detect_format, writable_name

MAX_BATCH_FILES = 300
MAX_BATCH_BYTES = 256 * 1024 * 1024
MAX_BATCHES = 2
BATCH_SECONDS = 15 * 60
"""A finished batch's results stay in memory this long after the last window activity on it."""
INTAKE_SECONDS = 15 * 60
MAX_INTAKE = 16
MAX_WALK_ENTRIES = 50_000
MAX_DRAFT_BYTES = 16 * 1024 * 1024
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]')
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?")


def safe_relative(path: str) -> tuple[str, ...]:
    """Folder parts of an untrusted relative path, cleaned for a ZIP entry (no traversal)."""
    if type(path) is not str or len(path) > 1024:
        raise ProtectionError("INPUT_INVALID")
    parts = []
    for part in re.split(r"[\\/]+", path):
        part = _UNSAFE.sub("_", part).strip(" .")
        if not part or part in (".", ".."):
            continue
        if _RESERVED.fullmatch(part):
            part = "_" + part
        parts.append(part[:120])
    if len(parts) > 16:
        raise ProtectionError("INPUT_INVALID")
    return tuple(parts)


class Cancelled(Exception):
    """Raised from a progress callback after the batch was cancelled."""


@dataclass(repr=False)
class BatchItem:
    item_id: str
    name: str
    folder: tuple[str, ...]
    size: int
    blob: bytes | None = field(repr=False)
    status: str = "queued"
    """queued, running, done, text, inspected, failed, rejected, cancelled, duplicate."""
    error: dict | None = None
    summary: dict | None = None
    output: Output | None = field(default=None, repr=False)
    reviewed: bool = False
    digest: str = ""
    """SHA-256 of the content, to recognize the same file added twice."""
    duplicate_of: str | None = None
    reference: str = ""
    removed: bool = False
    """Taken out of the list while it was being processed; its result is discarded."""

    def view(self) -> dict:
        return {"id": self.item_id, "reference": self.reference, "name": self.name, "folder": "/".join(self.folder), "size": self.size,
                "status": self.status, "error": self.error, "summary": self.summary, "reviewed": self.reviewed,
                "download": self.output is not None, "duplicate_of": self.duplicate_of}


@dataclass(repr=False)
class Batch:
    batch_id: str
    mode: str
    reversible: bool
    profile: str | None
    language: str
    items: dict[str, BatchItem] = field(default_factory=dict)
    state: str = "collecting"
    """collecting, running, done, cancelled."""
    touched: float = field(default_factory=time.monotonic)
    pending_intake: bool = False
    cancel: bool = False
    current: str | None = None
    progress: float = 0.0
    bytes: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    """The manager's lock: the batch thread and requests change the items while others look at them."""

    serial: int = 0

    def append(self, item: BatchItem) -> None:
        # Never reuse a report reference after removal or expose an API identifier.
        self.serial += 1
        item.reference = f"PG-{self.serial:03d}"
        self.items[item.item_id] = item

    def view(self) -> dict:
        with self.lock:
            return self._view()

    def _view(self) -> dict:
        counts: dict[str, int] = {}
        for item in self.items.values():
            counts[item.status] = counts.get(item.status, 0) + 1
        finished = sum(value for key, value in counts.items() if key not in ("queued", "running"))
        return {"id": self.batch_id, "mode": self.mode, "reversible": self.reversible, "state": self.state,
                "current": self.current, "progress": round(self.progress, 3), "counts": counts,
                "total": len(self.items), "finished": finished,
                "items": [item.view() for item in self.items.values()]}


def protect_or_text(workspace: Workspace, session: Session, *, reversible: bool, kept: frozenset[str] = frozenset(),
                    progress=None, language: str = "ru") -> tuple[Output, str | None]:
    """Protect one document without a person: a verified copy in its own format, or the verified text
    when the format cannot be released (SR-05). Returns the output and the code of such a refusal."""
    text_only = not session.complete
    try:
        return workspace.protect(session.session_id, kept=kept, reversible=reversible, text_only=text_only,
                                 progress=progress, language=language), None
    except ProtectionError as error:
        if text_only or error.code not in ("OUTPUT_UNSUPPORTED", "OUTPUT_UNVERIFIED"):
            raise
        return workspace.protect(session.session_id, kept=kept, reversible=False, text_only=True,
                                 progress=progress, language=language), error.code


def _outcome(output: Output) -> dict:
    return {**{key: output.summary[key] for key in ("total", "kept", "reversible", "text_only")},
            "record": output.record_id, "output": output.name}


class BatchManager:
    """Sequential batch protection on its own thread; one document at a time, bounded memory."""

    def __init__(self, workspace: Workspace, error: Callable[[str, tuple], dict],
                 *, clock: Callable[[], float] = time.monotonic) -> None:
        self._workspace = workspace
        self._error = error
        self._clock = clock
        self._lock = threading.Lock()
        self._batches: dict[str, Batch] = {}
        self._workers: set[threading.Thread] = set()

    def expire(self) -> None:
        with self._lock:
            now = self._clock()
            for key in [key for key, batch in self._batches.items()
                        if batch.state != "running" and now - batch.touched >= BATCH_SECONDS]:
                del self._batches[key]

    def running(self) -> bool:
        """Whether a file is being processed, also for a batch removed a moment ago."""
        with self._lock:
            return bool(self._workers)

    def stop(self) -> None:
        """Cancel every batch and wait for its thread, before the process ends."""
        with self._lock:
            workers = list(self._workers)
            for batch in self._batches.values():
                batch.cancel = True
        for worker in workers:
            worker.join()

    def create(self, mode: str, reversible: bool, profile: str | None, language: str, *, pending_intake: bool = False) -> Batch:
        if mode not in ("protect", "inspect") or type(reversible) is not bool:
            raise ProtectionError("INPUT_INVALID")
        self.expire()
        with self._lock:
            if len(self._batches) >= MAX_BATCHES:
                # The oldest finished batch gives way; a running one never does.
                idle = [key for key, batch in self._batches.items() if batch.state != "running" and not batch.pending_intake]
                if not idle:
                    raise ProtectionError("APP_BUSY")
                del self._batches[min(idle, key=lambda key: self._batches[key].touched)]
            batch = Batch(uuid4().hex, mode, reversible, profile, language, touched=self._clock(),
                          pending_intake=pending_intake, lock=self._lock)
            self._batches[batch.batch_id] = batch
            return batch

    def get(self, batch_id: str) -> Batch:
        self.expire()
        with self._lock:
            batch = self._batches.get(batch_id)
            if batch is None:
                raise ProtectionError("BATCH_NOT_FOUND")
            batch.touched = self._clock()
            return batch

    def add(self, batch_id: str, name: str, relative: str, blob: bytes) -> BatchItem:
        batch = self.get(batch_id)
        folder = safe_relative(relative)[:-1] if relative else ()
        parts = safe_relative(name)
        if not parts or type(blob) is not bytes:
            raise ProtectionError("INPUT_INVALID")
        name = parts[-1]
        with self._lock:
            if batch.state not in ("collecting", "done", "cancelled"):
                raise ProtectionError("APP_BUSY")
            if len(batch.items) >= MAX_BATCH_FILES or batch.bytes + len(blob) > MAX_BATCH_BYTES:
                raise ProtectionError("BATCH_LIMIT")
            item = BatchItem(uuid4().hex[:16], name, folder, len(blob), blob,
                             digest=hashlib.sha256(blob).hexdigest())
            try:
                detect_format(name, blob)
            except ProtectionError as error:
                item.status, item.error, item.blob = "rejected", self._error(error.code, ()), None
            else:
                # The same content added twice is listed once more, never processed twice (BUG-020).
                first = next((other for other in batch.items.values()
                              if other.digest == item.digest and other.blob is not None), None)
                if first is not None:
                    item.status, item.error, item.blob = "duplicate", self._error("BATCH_DUPLICATE", ()), None
                    item.duplicate_of = "/".join((*first.folder, first.name))
            batch.append(item)
            batch.bytes += len(blob) if item.blob is not None else 0
            if batch.state != "collecting":
                batch.state = "collecting"
            return item

    def configure(self, batch_id: str, mode: object, reversible: object) -> None:
        """Change what a list will do before it runs; processed items keep their results."""
        if mode not in ("protect", "inspect") or type(reversible) is not bool:
            raise ProtectionError("INPUT_INVALID")
        batch = self.get(batch_id)
        with self._lock:
            if batch.state == "running":
                raise ProtectionError("APP_BUSY")
            if mode != batch.mode:
                # Results of the other mode no longer answer the question; their files run again.
                for item in batch.items.values():
                    if item.blob is not None and item.status != "rejected":
                        item.status, item.error, item.summary, item.output, item.reviewed = "queued", None, None, None, False
            batch.mode, batch.reversible = mode, reversible

    def reject(self, batch_id: str, name: str, relative: str, error: dict) -> None:
        """List a file that could not be read, so the report names it."""
        batch = self.get(batch_id)
        folder = safe_relative(relative)[:-1] if relative else ()
        with self._lock:
            if batch.state == "running":
                raise ProtectionError("APP_BUSY")
            if len(batch.items) >= MAX_BATCH_FILES:
                raise ProtectionError("BATCH_LIMIT")
            item = BatchItem(uuid4().hex[:16], (safe_relative(name) or ("?",))[-1], folder, 0, None, "rejected", error)
            batch.append(item)
            if batch.state != "collecting":
                batch.state = "collecting"

    def start(self, batch_id: str, *, retry: bool = False) -> None:
        batch = self.get(batch_id)
        with self._lock:
            if batch.state == "running":
                raise ProtectionError("APP_BUSY")
            if retry:
                for item in batch.items.values():
                    if item.status in ("failed", "cancelled") and item.blob is not None:
                        item.status, item.error = "queued", None
            queued = [item for item in batch.items.values() if item.status == "queued"]
            if not queued:
                raise ProtectionError("BATCH_EMPTY")
            worker = threading.Thread(target=self._run, args=(batch, queued), name="privacyguard-batch", daemon=True)
            previous = batch.state
            batch.state, batch.cancel, batch.progress = "running", False, 0.0
            self._workers.add(worker)
            try:
                worker.start()
            except RuntimeError:  # The system has no thread to give; the list stays as it was.
                batch.state = previous
                self._workers.discard(worker)
                raise ProtectionError("APP_BUSY") from None

    def cancel(self, batch_id: str) -> None:
        batch = self.get(batch_id)
        with self._lock:
            batch.cancel = True

    def remove_items(self, batch_id: str, item_ids: list[str]) -> None:
        """Take files out of a list. A file being processed is stopped and its result discarded; the
        others keep their results. Nothing on the computer is deleted."""
        batch = self.get(batch_id)
        with self._lock:
            missing = [item_id for item_id in item_ids if item_id not in batch.items]
            if missing:
                raise ProtectionError("BATCH_NOT_FOUND")
            for item_id in dict.fromkeys(item_ids):
                item = batch.items[item_id]
                if item.status == "running":
                    item.removed = True  # The batch thread drops it at the next progress step.
                    continue
                self._forget(batch, item)

    @staticmethod
    def _forget(batch: Batch, item: BatchItem) -> None:
        del batch.items[item.item_id]
        if item.blob is not None:
            batch.bytes -= item.size
        item.blob = item.output = None
        if not batch.items and batch.state != "running":
            batch.state = "collecting"

    def remove(self, batch_id: str) -> None:
        with self._lock:
            batch = self._batches.get(batch_id)
            if batch is None:
                return
            if batch.state == "running":
                batch.cancel = True
            del self._batches[batch_id]

    def _run(self, batch: Batch, queued: list[BatchItem]) -> None:
        try:
            self._process_all(batch, queued)
        finally:
            with self._lock:
                for rest in queued:
                    if rest.removed and rest.item_id in batch.items:
                        self._forget(batch, rest)
                batch.current = None
                batch.progress = 1.0
                batch.state = "cancelled" if batch.cancel else "done"
                batch.touched = self._clock()
                self._workers.discard(threading.current_thread())

    def _process_all(self, batch: Batch, queued: list[BatchItem]) -> None:
        total = len(queued)
        for index, item in enumerate(queued):
            with self._lock:
                if item.item_id not in batch.items:
                    continue  # Taken out of the list before its turn.
                if batch.cancel:
                    for rest in queued[index:]:
                        rest.status = "cancelled"
                    break
                item.status, batch.current = "running", item.item_id

            def progress(_stage: str, value: float, index=index, item=item) -> None:
                with self._lock:
                    if batch.cancel or item.removed:
                        raise Cancelled
                    batch.progress = (index + max(0.0, min(1.0, value))) / total

            try:
                self._process(batch, item, progress)
            except Cancelled:
                with self._lock:
                    item.status = "cancelled"
            except ProtectionError as error:
                with self._lock:
                    item.status, item.error = "failed", self._error(error.code, error.details)
            except Exception:
                with self._lock:
                    item.status, item.error = "failed", self._error("INTERNAL", ())
            finally:
                with self._lock:
                    if item.removed and item.item_id in batch.items:
                        self._forget(batch, item)

    def _process(self, batch: Batch, item: BatchItem, progress) -> None:
        workspace = self._workspace
        session = workspace.analyze(item.name, item.blob, progress=lambda stage, value: progress(stage, value * 0.6),
                                    profile=batch.profile)
        try:
            counts: dict[str, int] = {}
            for entry in session.items.values():
                counts[entry.entity_type] = counts.get(entry.entity_type, 0) + len(entry.occurrences)
            summary = {"categories": counts, "findings": sum(counts.values()), "complete": session.complete,
                       "issues": list(session.issues), "low": sum(1 for entry in session.items.values()
                                                                  if entry.confidence == "low")}
            if batch.mode == "inspect":
                with self._lock:
                    item.summary, item.status = summary, "inspected"
                return
            # Batch protection applies the organization defaults: every finding is hidden except the
            # categories the profile offers readable (optional); a person can review any file afterwards.
            kept = frozenset(entry.item_id for entry in session.items.values()
                             if entry.default_keep and not entry.locked)
            step = lambda stage, value: progress(stage, 0.6 + value * 0.4)  # noqa: E731
            output, fallback = protect_or_text(workspace, session, kept=kept, reversible=batch.reversible,
                                               progress=step, language=batch.language)
            if fallback:
                summary["fallback"] = fallback
            summary.update(_outcome(output))
            with self._lock:
                item.output, item.summary = output, summary
                item.status = "text" if output.summary["text_only"] else "done"
        finally:
            workspace.close(session.session_id)

    def attach(self, batch_id: str, item_id: str, output: Output) -> None:
        """Replace an item's result with one the person reviewed in the window."""
        batch = self.get(batch_id)
        with self._lock:
            item = batch.items.get(item_id)
            if item is None or batch.state == "running":
                raise ProtectionError("BATCH_NOT_FOUND")
            item.output, item.reviewed = output, True
            item.status = "text" if output.summary["text_only"] else "done"
            item.error = None
            # A new summary: a view of the previous one may still be on its way to the window.
            item.summary = {**(item.summary or {}), **_outcome(output), "categories": output.summary.get("categories", {})}

    def original(self, batch_id: str, item_id: str) -> tuple[str, bytes]:
        batch = self.get(batch_id)
        with self._lock:
            item = batch.items.get(item_id)
            if item is None or item.blob is None:
                raise ProtectionError("BATCH_NOT_FOUND")
            return item.name, item.blob

    def output(self, batch_id: str, item_id: str) -> Output:
        batch = self.get(batch_id)
        with self._lock:
            item = batch.items.get(item_id)
            if item is None or item.output is None:
                raise ProtectionError("BATCH_NOT_FOUND")
            return item.output

    def archive(self, batch_id: str, report_name: str, header: list[str], status_text: dict[str, str],
                yes_no: tuple[str, str] = ("+", "-"), categories: dict[str, str] | None = None) -> Output:
        """A ZIP of the verified results under neutral references, with a content-free report."""
        batch = self.get(batch_id)
        with self._lock:
            if batch.state == "running":
                raise ProtectionError("APP_BUSY")
            items = [replace(item) for item in batch.items.values()]
        stream = io.BytesIO()
        rows = []
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for item in items:
                entry = ""
                if item.output is not None:
                    suffix = Path(item.output.name).suffix.lower()
                    if suffix not in SUPPORTED_EXTENSIONS:
                        raise ProtectionError("OUTPUT_UNVERIFIED")
                    entry = item.reference + suffix
                    archive.writestr(entry, item.output.content)
                summary = item.summary or {}
                names = categories or {}
                found = sorted(summary.get("categories", {}).items(), key=lambda pair: names.get(pair[0], pair[0]))
                rows.append([item.reference, status_text.get(item.status, item.status), entry,
                             summary.get("findings", ""), summary.get("total", ""), summary.get("kept", ""),
                             "" if not summary else yes_no[0] if summary.get("complete") else yes_no[1],
                             "" if not summary or item.status == "inspected" else
                             yes_no[0] if summary.get("reversible") else yes_no[1],
                             "; ".join(f"{names.get(key, key)}: {value}" for key, value in found),
                             (item.error or {}).get("title", "")])
            text = io.StringIO()
            writer = csv.writer(text, delimiter=";", lineterminator="\r\n")
            writer.writerow(header)
            for row in rows:
                # A cell that a spreadsheet would run as a formula starts with an apostrophe (CSV injection).
                writer.writerow(["'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r")
                                 else value for value in row])
            archive.writestr(report_name, ("﻿" + text.getvalue()).encode("utf-8"))
        return Output("PrivacyGuard.zip", "application/zip", stream.getvalue(), {})


# Explorer intake -------------------------------------------------------------------------------

@dataclass(repr=False)
class IntakeEntry:
    intake_id: str
    kind: str
    """single, batch or restore."""
    name: str
    created: float
    blob: bytes | None = field(default=None, repr=False)
    batch: str | None = None
    mode: str = "protect"
    skipped: int = 0


def collect_paths(paths: list[str]) -> tuple[list[tuple[str, str, Path]], list[tuple[str, str]], int]:
    """Supported files under the given files and folders as (name, relative path, path), the other files
    as (name, relative path) so a batch can list them with their reason, and the number skipped."""
    found, other, skipped, visited = [], [], 0, 0
    for raw in paths:
        root = Path(raw)
        if not root.is_absolute():
            raise ProtectionError("INPUT_INVALID")
        if root.is_file():
            found.append((writable_name(root.name), writable_name(root.name), root))
            continue
        if not root.is_dir():
            skipped += 1
            continue
        for directory, folders, files in os.walk(root, followlinks=False):
            # A folder with few documents among very many other files (a whole disk or profile) is
            # refused instead of holding the window while it is listed (QA-1.22).
            visited += len(files) + len(folders)
            if visited > MAX_WALK_ENTRIES:
                raise ProtectionError("BATCH_LIMIT")
            depth = len(Path(directory).relative_to(root).parts)
            folders[:] = sorted(folder for folder in folders if depth < 15 and not os.path.islink(
                os.path.join(directory, folder)))
            for name in sorted(files):
                path = Path(directory) / name
                name = writable_name(name)
                if path.suffix.lower() in SUPPORTED_EXTENSIONS and not name.startswith("~$"):
                    found.append((name, writable_name(str(Path(root.name) / path.relative_to(root))), path))
                else:
                    skipped += 1
                    if not name.startswith("~$") and len(other) < MAX_BATCH_FILES:
                        other.append((name, writable_name(str(Path(root.name) / path.relative_to(root)))))
                if len(found) > MAX_BATCH_FILES:
                    raise ProtectionError("BATCH_LIMIT")
    return found, other, skipped


class Intake:
    """Files handed over by Explorer, Send To or a second launch, waiting for the window."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, IntakeEntry] = {}

    def expire(self) -> None:
        with self._lock:
            now = time.monotonic()
            for key in [key for key, entry in self._entries.items() if now - entry.created >= INTAKE_SECONDS]:
                del self._entries[key]

    def put(self, entry: IntakeEntry) -> None:
        self.expire()
        with self._lock:
            if len(self._entries) >= MAX_INTAKE:
                raise ProtectionError("APP_BUSY")
            self._entries[entry.intake_id] = entry

    def pending(self) -> list[dict]:
        self.expire()
        with self._lock:
            return [{"id": entry.intake_id, "kind": entry.kind, "name": entry.name, "batch": entry.batch,
                     "mode": entry.mode, "skipped": entry.skipped} for entry in self._entries.values()]

    def count(self) -> int:
        with self._lock:
            return len(self._entries)

    @contextmanager
    def take(self, intake_id: str):
        """Consume only after admission. Concurrent callers cannot open the same entry twice."""
        self.expire()
        with self._lock:
            entry = self._entries.get(intake_id)
            if entry is None:
                raise ProtectionError("JOB_NOT_FOUND")
            yield entry
            del self._entries[intake_id]


def read_file(path: Path) -> bytes:
    try:
        size = path.stat().st_size
        if size > MAX_INPUT:
            raise ProtectionError("RESOURCE_LIMIT")
        with open(path, "rb") as handle:
            # Bound allocation by the observed file, even for very small batch inputs.
            data = handle.read(size + 1)
    except OSError:
        raise ProtectionError("FILE_UNREADABLE") from None
    if len(data) > MAX_INPUT:
        raise ProtectionError("RESOURCE_LIMIT")
    if len(data) != size:
        raise ProtectionError("FILE_UNREADABLE")
    return data


# Administrator draft --------------------------------------------------------------------------

class DraftStore:
    """The administrator's plain source policy, sealed for this Windows account."""

    def __init__(self, path: Path, seal: Callable[[bytes], bytes], unseal: Callable[[bytes], bytes]) -> None:
        self._path, self._seal, self._unseal = Path(path), seal, unseal
        self._lock = threading.RLock()

    def editing(self) -> threading.RLock:
        """Hold this while loading, changing and saving the draft, so no other change is lost."""
        return self._lock

    def load(self) -> dict:
        with self._lock:
            try:
                raw = self._unseal(self._path.read_bytes())
                return json.loads(raw.decode("utf-8"))
            except FileNotFoundError:
                return template_source()
            except (OSError, ValueError):
                raise ProtectionError("ORG_DRAFT_UNAVAILABLE") from None

    def save(self, source: dict) -> dict:
        try:
            compile_source(source)
        except PolicyError as error:
            # The administrator's own draft names a field to correct, not a damaged installed policy.
            raise ProtectionError("ORG_DRAFT_INVALID" if error.code == "ORG_POLICY_INVALID" else error.code) from None
        raw = json.dumps(source, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_DRAFT_BYTES:
            raise ProtectionError("ORG_POLICY_DICTIONARY_TOO_LARGE")
        with self._lock:
            try:
                replace_file(self._path, self._seal(raw))
            except OSError:
                raise ProtectionError("ORG_DRAFT_UNAVAILABLE") from None
        return source

    def reset(self) -> dict:
        with self._lock:
            try:
                self._path.unlink(missing_ok=True)
            except OSError:
                raise ProtectionError("ORG_DRAFT_UNAVAILABLE") from None
        return template_source()


def import_source(raw: bytes) -> dict:
    """Read an administrator source or a deployable policy for editing."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError, RecursionError):
        raise ProtectionError("ORG_POLICY_INVALID") from None
    try:
        if type(data) is dict and data.get("schema") == "privacyguard.policy.v1":
            return source_from_policy(raw)
        compile_source(data)
        return data
    except PolicyError as error:
        raise ProtectionError(error.code) from None


def parse_terms(text: str, category: str, forms: bool) -> tuple[list[dict], int]:
    """Bulk dictionary lines: `term` or `term;CATEGORY` (also tab or comma separated)."""
    if type(text) is not str or len(text) > MAX_DRAFT_BYTES or category not in CATEGORIES or type(forms) is not bool:
        raise ProtectionError("INPUT_INVALID")
    terms, invalid = [], 0
    from ..corporate import DictionaryError, term_words

    for line in text.splitlines():
        line = line.strip().lstrip("﻿")
        if not line or line.startswith("#"):
            continue
        term, own = line, category
        for separator in (";", "\t"):
            if separator in line:
                head, _, tail = line.rpartition(separator)
                if tail.strip().upper() in CATEGORIES:
                    term, own = head.strip(), tail.strip().upper()
                break
        try:
            term_words(term)
        except DictionaryError:
            invalid += 1
            continue
        terms.append({"term": term, "category": own, "forms": forms})
    return terms, invalid
