"""PrivacyGuard product service: analyse, review, protect, verify, restore.

`Workspace` is the stable programming interface used by the desktop application.
Documents are extracted in an isolated worker, detection runs through the Presidio
registry, protected text is rendered by Presidio Anonymizer, reversible values are
kept in the local Vault, and every written file is extracted again and compared
before it is returned. Any failure raises `ProtectionError` with a stable code and
no document content.
"""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig, RecognizerResult

from ._sandbox import Sandbox
from .categories import CATEGORIES, describe, rule_hint
from .document_ir import MAX_INPUT, MAX_ITEMS, DocumentFormat, DocumentIR, ElementType, IngestionError, Issue, ValueKind
from .ingestion import (
    DocumentAnalysis, ReviewedSpan, ReviewError, analyze_document, apply_review, ingest_document, write_document,
)
from .policies import Action, Profile
from .tokenization import Text, TokenRef
from .validation import Validation
from .vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError


__all__ = ["Item", "Output", "ProtectionError", "Session", "Workspace", "detect_format"]

Progress = Callable[[str, float], None]
RESTORE_DAYS = 365
SESSION_SECONDS = 30 * 60
PREVIEW_PAGE = 2000
_COMPARE_LIMIT = 400
_COMPARE_CHARS = 4000
_EXTENSIONS = {
    ".pdf": DocumentFormat.PDF, ".docx": DocumentFormat.DOCX, ".xlsx": DocumentFormat.XLSX,
    ".pptx": DocumentFormat.PPTX, ".csv": DocumentFormat.CSV, ".txt": DocumentFormat.TEXT,
}
_OFFICE = frozenset({DocumentFormat.DOCX, DocumentFormat.XLSX, DocumentFormat.PPTX})
_IMAGES = frozenset({".png", ".jpg", ".jpeg", ".jfif", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic",
                     ".heif"})
_MEDIA = {
    DocumentFormat.PDF: "application/pdf",
    DocumentFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    DocumentFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    DocumentFormat.PPTX: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    DocumentFormat.CSV: "text/csv; charset=utf-8",
    DocumentFormat.TEXT: "text/plain; charset=utf-8",
}
_CONTENT = frozenset({
    ElementType.PDF_BLOCK, ElementType.WORD_PARAGRAPH, ElementType.WORD_HEADING,
    ElementType.CELL, ElementType.COMMENT, ElementType.HEADER, ElementType.FOOTER,
})
# Author fields, comment authors, descriptive metadata and the folder a workbook was saved from
# are cleared from Office files even when nothing was detected in them.
_PML = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_SML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_MODERN = "{http://schemas.microsoft.com/office/powerpoint/2018/8/main}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_CP = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
_EP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
_AUTHOR_FIELDS = frozenset({
    f"{_DC}creator", f"{_DC}title", f"{_DC}subject", f"{_DC}description",
    f"{_CP}lastModifiedBy", f"{_CP}keywords",
    f"{_EP}Company", f"{_EP}Manager", f"{_EP}Template",
    "{http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac}absPath@url",
    f"{_SML}author",
    f"{_PML}cmAuthor@name", f"{_PML}cmAuthor@initials",
    *(f"{_MODERN}author@{name}" for name in ("name", "initials", "userId", "providerId")),
})
# A stored formula result may repeat values protected elsewhere; it is removed and recalculated.
_CACHE = "formula_cache"
_TAGS = "|".join(sorted({re.escape(item.tag) for item in CATEGORIES.values()}, key=len, reverse=True))
LABEL = re.compile(rf"\[({_TAGS})-([1-9][0-9]{{0,5}})(?:#([0-9a-f]{{4}}))?\]")
# Values never contain NUL: decoders reject control characters and XML forbids it.
_SEPARATOR = "\x00"
_PRODUCER = re.compile(r"MuPDF [0-9.]{1,16}")
_CONFIDENCE = {
    Validation.CHECKSUM_VALID: "high", Validation.STRUCTURE_VALID: "high",
    Validation.CONTEXTUAL: "medium", Validation.FORMAT_ONLY: "medium",
}


class ProtectionError(Exception):
    """A stable, content-free code; `messages.explain` turns it into plain language."""

    def __init__(self, code: str, details: tuple[str, ...] = ()) -> None:
        self.code = code
        self.details = details
        super().__init__(code)


@dataclass(slots=True)
class Item:
    """All occurrences of one value in one category."""

    item_id: str
    entity_type: str
    value: str = field(repr=False)
    confidence: str
    locked: bool
    occurrences: list[tuple[tuple[str, ...], int, int]] = field(default_factory=list, repr=False)
    manual: bool = False
    source: str = "detector"
    """`detector`, `column` (suggested by a table header and confirmed by review) or `manual`."""
    hint: str = ""
    """Optional plain-Russian explanation for commercial clauses or amounts."""

    @property
    def label(self) -> str:
        return describe(self.entity_type).label


@dataclass(slots=True)
class Session:
    session_id: str
    name: str
    format: DocumentFormat
    blob: bytes = field(repr=False)
    options: dict
    document: DocumentIR = field(repr=False)
    analysis: DocumentAnalysis = field(repr=False)
    items: dict[str, Item] = field(repr=False)
    issues: tuple[str, ...]
    notes: tuple[str, ...]
    touched: float

    @property
    def complete(self) -> bool:
        return self.document.complete


@dataclass(frozen=True, slots=True)
class Output:
    name: str
    media_type: str
    content: bytes = field(repr=False)
    summary: dict
    record_id: str | None = None


def detect_format(name: str, blob: bytes) -> DocumentFormat:
    suffix = Path(name).suffix.lower()
    if suffix in _IMAGES:
        raise ProtectionError("IMAGE_UNSUPPORTED")
    if suffix not in _EXTENSIONS:
        raise ProtectionError("FILE_TYPE_UNSUPPORTED")
    format = _EXTENSIONS[suffix]
    if not blob:
        raise ProtectionError("INPUT_INVALID")
    if len(blob) > MAX_INPUT:
        raise ProtectionError("RESOURCE_LIMIT")
    signature = {DocumentFormat.PDF: b"%PDF-", **dict.fromkeys(_OFFICE, b"PK\x03\x04")}
    if format in signature and not blob.startswith(signature[format]):
        if blob.startswith(b"\xd0\xcf\x11\xe0"):
            raise ProtectionError("OFFICE_ENCRYPTED_OR_LEGACY")
        raise ProtectionError("FORMAT_INVALID")
    return format


def _content(element) -> bool:
    return element.element_type in _CONTENT or (
        element.locator.path[0] in ("table", "body") and element.element_type is not ElementType.METADATA
    ) or element.locator.path[-1].startswith(("paragraph.", "cell."))


class _History:
    """Restore records. Names and label maps are encrypted for the Windows account."""

    def __init__(self, path: Path, seal: Callable[[bytes], bytes], unseal: Callable[[bytes], bytes]) -> None:
        self._path, self._seal, self._unseal = path, seal, unseal
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, created INTEGER NOT NULL,"
                       " expires INTEGER NOT NULL, output_sha TEXT NOT NULL, payload BLOB NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS records_by_output ON records(output_sha, created)")

    @contextmanager
    def _connect(self):
        # sqlite3's own context manager commits but never closes; Windows keeps open files locked.
        try:
            db = sqlite3.connect(self._path, timeout=5, isolation_level="IMMEDIATE")
            try:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("PRAGMA synchronous=EXTRA")
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA temp_store=MEMORY")
                with db:
                    yield db
            finally:
                db.close()
        except sqlite3.Error:
            raise ProtectionError("VAULT_UNAVAILABLE") from None

    def add(self, record_id: str, created: int, expires: int, output_sha: str, payload: dict) -> None:
        try:
            sealed = self._seal(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        except OSError:
            raise ProtectionError("VAULT_UNAVAILABLE") from None
        with self._connect() as db:
            db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?)", (record_id, created, expires, output_sha, sealed))

    def get(self, record_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM records WHERE id=?", (record_id,)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(self._unseal(row[0]))
        except (OSError, ValueError):
            raise ProtectionError("VAULT_UNAVAILABLE") from None

    def by_output(self, digest: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT id FROM records WHERE output_sha=? ORDER BY created DESC, rowid DESC LIMIT 1",
                             (digest,)).fetchone()
        return None if row is None else row[0]

    def list(self) -> list[tuple[str, int, int, dict]]:
        with self._connect() as db:
            rows = db.execute("SELECT id, created, expires, payload FROM records ORDER BY created DESC").fetchall()
        result = []
        for record_id, created, expires, payload in rows:
            try:
                result.append((record_id, created, expires, json.loads(self._unseal(payload))))
            except (OSError, ValueError):
                result.append((record_id, created, expires, {"name": "", "unavailable": True}))
        return result

    def remove(self, record_id: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM records WHERE id=?", (record_id,))


def _windows_seal() -> tuple[Callable[[bytes], bytes], Callable[[bytes], bytes]]:
    from .vault_keys import _dpapi

    entropy = b"PrivacyGuard history v1"
    return (lambda data: _dpapi(data, entropy, protect=True)), (lambda data: _dpapi(data, entropy, protect=False))


class Workspace:
    """One local user's PrivacyGuard data directory and isolated document worker."""

    def __init__(self, home: Path, sandbox: Sandbox, *, key_store=None, sealer=None,
                 clock: Callable[[], float] = time.time, session_limit: int | None = None) -> None:
        self._home = Path(home)
        self._sandbox = sandbox
        self._clock = clock
        self._session_limit = session_limit
        self._lock = threading.RLock()
        self._sessions: dict[str, Session] = {}
        self._anonymizer = AnonymizerEngine()
        vault_dir = self._home / "vault"
        keys_dir = vault_dir / "keys"
        keys_dir.mkdir(parents=True, exist_ok=True)
        if key_store is None:
            from .vault_keys import WindowsKeyStore

            key_store = WindowsKeyStore(keys_dir)
        authority_path, data_path = vault_dir / "authority.db", vault_dir / "data.db"
        self._authority = VaultAuthority(authority_path, data_path, key_store)
        try:
            if authority_path.exists() and data_path.exists():
                self._authority.verify_data()
            elif not authority_path.exists() and not data_path.exists():
                self._authority.initialize()
            else:
                raise VaultError("VAULT_UNAVAILABLE")
            self._authority.purge_expired()
        except (VaultError, OSError) as error:
            raise ProtectionError(getattr(error, "code", "VAULT_UNAVAILABLE")) from None
        self._vault = Vault(authority_path, data_path, key_store)
        seal, unseal = sealer if sealer is not None else _windows_seal()
        self._history = _History(self._home / "history.db", seal, unseal)

    # Analysis -----------------------------------------------------------------

    def analyze(self, name: str, blob: bytes, *, progress: Progress | None = None) -> Session:
        progress = progress or (lambda _stage, _value: None)
        format = detect_format(name, blob)
        progress("Открываем документ в защищённой среде", 0.05)
        document, options, notes = self._ingest(blob, format)
        progress("Ищем конфиденциальные данные", 0.2)
        total = max(1, len(document.elements))
        done = [0]

        def checkpoint() -> None:
            done[0] += 1
            step = 25 if total <= 500 else 100
            if done[0] % step == 0 or done[0] == total:
                progress("Ищем конфиденциальные данные", 0.2 + 0.75 * done[0] / total)

        analysis = analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
                                    checkpoint=checkpoint)
        if analysis.action is Action.BLOCK and analysis.reasons != ("COVERAGE_INCOMPLETE",):
            raise ProtectionError(analysis.reasons[0] if analysis.reasons else "POLICY_BLOCKED")
        items = self._items(document, analysis)
        _column_hints(document, items)
        issues = tuple(sorted({code for _, code in document.coverage.unsupported}))
        session = Session(uuid4().hex, Path(name).name, format, blob, options, document, analysis, items,
                          issues, notes, self._clock())
        with self._lock:
            self._expire()
            if self._session_limit is not None and len(self._sessions) >= self._session_limit:
                raise ProtectionError("APP_BUSY")
            self._sessions[session.session_id] = session
        progress("Готово", 1.0)
        return session

    def analyze_text(self, text: str, *, progress: Progress | None = None) -> Session:
        if type(text) is not str or not text.strip():
            raise ProtectionError("INPUT_INVALID")
        try:
            blob = text.encode("utf-8")
        except UnicodeError:
            raise ProtectionError("INPUT_INVALID") from None
        return self.analyze("Текст.txt", blob, progress=progress)

    def _ingest(self, blob: bytes, format: DocumentFormat) -> tuple[DocumentIR, dict, tuple[str, ...]]:
        attempts: list[dict] = [{}]
        if format in (DocumentFormat.CSV, DocumentFormat.TEXT):
            attempts = [{"encoding": None}, {"encoding": "cp1251"}]
        notes: list[str] = []
        last = "FORMAT_INVALID"
        for options in attempts:
            options = dict(options)
            if format is DocumentFormat.CSV:
                options["first_row_header"] = True
            try:
                return ingest_document(blob, format, sandbox=self._sandbox, **options), options, tuple(notes)
            except IngestionError as error:
                last = error.code.value
                if error.code is Issue.CSV_DIALECT_AMBIGUOUS:
                    options["delimiter"] = _likely_delimiter(blob, options.get("encoding"))
                    try:
                        document = ingest_document(blob, format, sandbox=self._sandbox, **options)
                        notes.append("DELIMITER_GUESSED")
                        return document, options, tuple(notes)
                    except IngestionError as retry:
                        last = retry.code.value
                if error.code is not Issue.ENCODING_INVALID:
                    break
                notes.append("ENCODING_CP1251")
        raise ProtectionError(last)

    @staticmethod
    def _items(document: DocumentIR, analysis: DocumentAnalysis) -> dict[str, Item]:
        items: dict[tuple[str, str], Item] = {}
        for element, (path, decision) in zip(document.elements, analysis.decisions, strict=True):
            if path[-1] == _CACHE:
                continue  # A stored formula result is removed as a whole; it is not reviewed.
            for span in decision.spans:
                finding = span.finding
                value = element.segment.text[finding.start:finding.end]
                key = (finding.entity_type, value)
                confidence = "low" if finding.requires_mask else _CONFIDENCE.get(finding.validation, "low")
                locked = any(describe(item.entity_type).locked for item in finding.evidence)
                item = items.get(key)
                hint = rule_hint(finding.rule_id)
                if item is None:
                    item = items[key] = Item(
                        f"i{len(items) + 1}", finding.entity_type, value, confidence, locked, hint=hint
                    )
                else:
                    item.locked = item.locked or locked
                    if not item.hint and hint:
                        item.hint = hint
                    if ("low", "medium", "high").index(confidence) > ("low", "medium", "high").index(item.confidence):
                        item.confidence = confidence
                item.occurrences.append((path, finding.start, finding.end))
        return {item.item_id: item for item in items.values()}

    def session(self, session_id: str) -> Session:
        with self._lock:
            self._expire()
            session = self._sessions.get(session_id)
            if session is None:
                raise ProtectionError("SESSION_EXPIRED")
            session.touched = self._clock()
            return session

    def close(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def expire_sessions(self) -> None:
        """Release idle sessions while the window is open, even without a review request."""
        with self._lock:
            self._expire()

    def _expire(self) -> None:
        limit = self._clock() - SESSION_SECONDS
        for key in [key for key, value in self._sessions.items() if value.touched <= limit]:
            del self._sessions[key]

    def review_items(self, session: Session) -> tuple[Item, ...]:
        with self._lock:
            return tuple(session.items.values())

    def add_manual(self, session_id: str, text: str, entity_type: str) -> Item:
        """Mark every exact occurrence of a text fragment the detector missed."""
        if (type(text) is not str or not text.strip() or len(text) > 500
                or type(entity_type) is not str or entity_type not in CATEGORIES):
            raise ProtectionError("REVIEW_INVALID")
        with self._lock:
            return self._add_manual(self.session(session_id), text.strip(), entity_type)

    @staticmethod
    def _add_manual(session: Session, text: str, entity_type: str) -> Item:
        taken = {}
        available = MAX_ITEMS
        for item in session.items.values():
            if item.manual:
                available -= len(item.occurrences)
            for path, start, end in item.occurrences:
                taken.setdefault(path, []).append((start, end))
        occurrences, found = [], False
        for element in session.document.elements:
            path, value = element.locator.path, element.segment.text
            position = value.find(text)
            if position < 0:
                continue
            found = True
            blocked = sorted(taken.get(path, ()))
            index = 0
            while position >= 0:
                end = position + len(text)
                while index < len(blocked) and blocked[index][1] <= position:
                    index += 1
                if index == len(blocked) or blocked[index][0] >= end:
                    if len(occurrences) >= available:
                        raise ProtectionError("RESOURCE_LIMIT")
                    occurrences.append((path, position, end))
                position = value.find(text, end)
        if not occurrences:
            raise ProtectionError("REVIEW_OVERLAP" if found else "MANUAL_NOT_FOUND")
        item = Item(f"m{uuid4().hex[:10]}", entity_type, text, "high", False, occurrences, manual=True,
                    source="manual")
        session.items[item.item_id] = item
        return item

    def remove_manual(self, session_id: str, item_id: str) -> None:
        with self._lock:
            session = self.session(session_id)
            if item_id in session.items and session.items[item_id].manual:
                del session.items[item_id]

    def preview(self, session_id: str, *, offset: int = 0, limit: int = PREVIEW_PAGE) -> dict:
        """One page of readable elements with highlighted ranges, in document order."""
        session = self.session(session_id)
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 0 < limit <= PREVIEW_PAGE:
            raise ProtectionError("REVIEW_INVALID")
        marks: dict[tuple[str, ...], list] = {}
        for item in self.review_items(session):
            for path, start, end in item.occurrences:
                marks.setdefault(path, []).append((start, end, item.item_id))
        result, seen = [], 0
        for element in session.document.elements:
            path = element.locator.path
            if not element.segment.text or (not _content(element) and path not in marks):
                continue
            seen += 1
            if seen <= offset:
                continue
            if len(result) >= limit:
                return {"elements": result, "next": offset + limit}
            # A whole-cell column suggestion is drawn over the findings inside it (longest first).
            entry = {"text": element.segment.text,
                     "marks": sorted(marks.get(path, ()), key=lambda mark: (mark[0], -mark[1], mark[2])),
                     "hidden": element.locator.hidden, "where": _where(path, session.format, element)}
            if element.kind is ValueKind.FORMULA:
                entry["formula"] = True
            if len(path) >= 2 and path[-1].startswith("cell.") and path[-2].startswith("row."):
                entry["table"] = "/".join(path[:-2])
                entry["row"] = int(path[-2].split(".", 1)[1])
                entry["col"] = int(path[-1].split(".", 1)[1])
            result.append(entry)
        return {"elements": result, "next": None}

    # Protection ---------------------------------------------------------------

    def protect(self, session_id: str, *, kept: frozenset[str] = frozenset(), reversible: bool = True,
                text_only: bool = False, progress: Progress | None = None) -> Output:
        progress = progress or (lambda _stage, _value: None)
        with self._lock:
            session = self.session(session_id)
            items = dict(session.items)
        if not session.complete:
            text_only = True
        reversible = reversible and session.complete and session.format is not DocumentFormat.PDF
        unknown = kept - items.keys()
        if unknown:
            raise ProtectionError("REVIEW_INVALID")
        if any(items[item_id].locked for item_id in kept):
            raise ProtectionError("REVIEW_LOCKED")
        keep = {(path, start, end) for item_id in kept if items[item_id].source == "detector"
                for path, start, end in items[item_id].occurrences}
        # A confirmed column suggestion covers its whole cell and replaces the findings inside it.
        cells = {path: (start, end) for item in items.values() if item.source == "column" and item.item_id not in kept
                 for path, start, end in item.occurrences}
        keep |= {(path, start, end) for item in items.values() if item.source == "detector" and not item.locked
                 for path, start, end in item.occurrences
                 if path in cells and cells[path][0] <= start and end <= cells[path][1]}
        keep = frozenset(keep)
        added = tuple(ReviewedSpan(path, start, end, item.entity_type)
                      for item in items.values() if item.source != "detector" and item.item_id not in kept
                      for path, start, end in item.occurrences)
        progress("Применяем выбранную защиту", 0.1)
        try:
            reviewed = apply_review(session.analysis, keep=keep, added=added, partial=not session.complete)
        except ReviewError as error:
            raise ProtectionError(error.code) from None
        suffix = self._label_suffix(session)
        record = None
        with ExitStack() as rollback:
            if reversible:
                progress("Сохраняем ключи восстановления", 0.25)
                record, labels = self._tokenize(session, reviewed, suffix, rollback)
                if not record["labels"]:
                    # No restorable values: keep neither a scope nor a history entry.
                    self._drop(Scope(*record["scope"]), record["epoch"], strict=True)
                    record = None
            else:
                labels = self._plain_labels(session, reviewed, suffix)
            output = self._protect_output(session, items, kept, reviewed, labels, record is not None, text_only, progress)
            if record is not None:
                self._history.add(record["id"], record["created"], record["expires"],
                                  hashlib.sha256(output.content).hexdigest(), record)
                output = Output(output.name, output.media_type, output.content, output.summary, record["id"])
            rollback.pop_all()
        progress("Готово", 1.0)
        return output

    def _protect_output(self, session: Session, items: dict[str, Item], kept: frozenset[str],
                        reviewed: DocumentAnalysis, labels: dict, reversible: bool,
                        text_only: bool, progress: Progress) -> Output:
        edits, expected = self._render(session, reviewed, labels)
        summary = self._summary(session, items, kept, reviewed, reversible, text_only)
        # Labels are never empty, so an empty replacement is a cleared author or metadata field.
        summary["metadata_cleared"] = not text_only and any(
            not label for path, spans in edits.items() if path[-1] != _CACHE for _, _, label in spans)
        summary["formulas_recalculated"] = not text_only and any(path[-1] == _CACHE for path in edits)
        summary["changes"] = _comparison(session, edits, expected)
        if text_only:
            content = self._text_export(session, expected).encode("utf-8")
            name = _output_name(session.name, ".txt")
            return Output(name, _MEDIA[DocumentFormat.TEXT], content, summary)
        content = session.blob
        try:
            if edits or session.format is DocumentFormat.PDF or any(
                    entry.kind == "thumbnail" for entry in session.document.coverage.inventory):
                progress("Записываем защищённый документ", 0.45)
                content = write_document(session.blob, session.format, edits, sandbox=self._sandbox,
                                         **_write_options(session.options))
            progress("Проверяем результат", 0.7)
            self._verify(session, content, expected)
        except IngestionError as error:
            raise ProtectionError(error.code.value) from None
        return Output(_output_name(session.name, None), _MEDIA[session.format], content, summary)

    @staticmethod
    def _label_suffix(session: Session) -> str:
        if any(LABEL.search(element.segment.text) for element in session.document.elements):
            return "#" + secrets.token_hex(2)
        return ""

    @staticmethod
    def _plain_labels(session: Session, reviewed: DocumentAnalysis, suffix: str) -> dict:
        labels = _Labels(suffix)
        return {(path, span.finding.start, span.finding.end): labels.get(
                    (span.finding.entity_type, element.segment.text[span.finding.start:span.finding.end]),
                    span.finding.entity_type)
                for element, (path, decision) in zip(session.document.elements, reviewed.decisions, strict=True)
                for span in decision.spans}

    def _tokenize(self, session: Session, reviewed: DocumentAnalysis, suffix: str,
                  rollback: ExitStack) -> tuple[dict, dict]:
        now = int(self._clock())
        record_id = uuid4().hex
        document = session.document
        scope = Scope("local", "owner", record_id, document.document_id, document.document_version)
        expires = now + RESTORE_DAYS * 86_400
        with self._lock:
            try:
                epoch = self._authority.enroll(scope, Permission.TOKENIZE | Permission.RESTORE, expires_at=expires)
                rollback.callback(self._drop, scope, epoch)
                context = TrustedContext("local", "owner", record_id, epoch)
                # Changing rights would invalidate the projection, so the scope keeps its
                # enrolment; deleting the record tombstones it.
                projection = self._vault.tokenize(scope, context, reviewed)
            except VaultError as error:
                raise ProtectionError(error.code) from None
        labels = _Labels(suffix)
        refs: dict[str, list] = {}
        result = {}
        for element, sanitized, (path, decision) in zip(document.elements, projection.elements,
                                                        reviewed.decisions, strict=True):
            fragments = [item for item in sanitized.fragments if item.kind == "REF" or item.kind == "MASK"]
            if len(fragments) != len(decision.spans):
                raise ProtectionError("OUTPUT_UNVERIFIED")
            for span, fragment in zip(decision.spans, fragments):
                finding = span.finding
                if fragment.kind == "MASK":
                    label = labels.new(finding.entity_type)
                else:
                    label = labels.get(fragment.ref_id, fragment.category)
                    refs.setdefault(label, [fragment.ref_id, fragment.category, fragment.value_kind.value])
                result[(path, finding.start, finding.end)] = label
        record = {
            "id": record_id, "created": now, "expires": expires, "name": session.name,
            "format": session.format.value, "options": session.options, "projection": projection.projection_id,
            "scope": [scope.tenant_id, scope.owner_user_id, scope.session_id, scope.document_id,
                      scope.document_version],
            "epoch": epoch, "labels": refs,
        }
        return record, result

    def _drop(self, scope: Scope, epoch: int, *, strict: bool = False) -> None:
        """Tombstone a record's Vault scope. Best effort after a failed write; strict for deletion."""
        with self._lock:
            try:
                self._authority.delete(scope, epoch)
            except VaultError as error:
                if strict:
                    raise ProtectionError(error.code) from None

    def _render(self, session: Session, reviewed: DocumentAnalysis, labels: dict) -> tuple[dict, dict]:
        """Presidio Anonymizer produces each protected value; the writer applies the same spans."""
        edits: dict[tuple[str, ...], tuple[tuple[int, int, str], ...]] = {}
        expected: dict[tuple[str, ...], str] = {}
        for element, (path, decision) in zip(session.document.elements, reviewed.decisions, strict=True):
            text = element.segment.text
            spans = tuple((span.finding.start, span.finding.end, labels[(path, span.finding.start, span.finding.end)])
                          for span in decision.spans if span.action is not Action.ALLOW)
            if session.format in _OFFICE and text and (
                    element.lexical in _AUTHOR_FIELDS or path[-1] == _CACHE):
                spans = ((0, len(text), ""),)
            elif session.format is DocumentFormat.PDF and element.locator.bbox is None and text and (
                    any(part.startswith("metadata.") for part in path) or path[-1] == "producer"):
                spans = ((0, len(text), ""),)
            if not spans:
                expected[path] = text
                continue
            results = [RecognizerResult(f"PG{index}", start, end, 1.0)
                       for index, (start, end, _) in enumerate(spans)]
            # Presidio "replace" substitutes its own placeholder for an empty value; "redact" removes text.
            operators = {f"PG{index}": OperatorConfig("replace", {"new_value": label}) if label
                         else OperatorConfig("redact") for index, (_, _, label) in enumerate(spans)}
            rendered = self._anonymizer.anonymize(text=text, analyzer_results=results, operators=operators).text
            if rendered != _apply(text, spans):
                raise ProtectionError("OUTPUT_UNVERIFIED")
            edits[path] = spans
            expected[path] = rendered
        return edits, expected

    def _verify(self, session: Session, content: bytes, expected: dict) -> None:
        written = ingest_document(content, session.format, sandbox=self._sandbox, **session.options)
        if not written.complete or any(item.kind in ("thumbnail", "structure") for item in written.coverage.inventory):
            # A preview picture or PDF structure tree of the original is never released.
            raise IngestionError(Issue.OUTPUT_UNVERIFIED)
        if session.format is DocumentFormat.PDF:
            self._verify_pdf(session, written, expected)
            return
        actual = {element.locator.path: element for element in written.elements}
        # A cleared author field becomes an empty XML element, which carries no value; a stored
        # formula result is removed with its element.
        cleared = {path for path, text in expected.items() if text == "" and path not in actual}
        if actual.keys() != expected.keys() - cleared or any(
                element.lexical not in _AUTHOR_FIELDS and element.locator.path[-1] != _CACHE
                for element in session.document.elements if element.locator.path in cleared):
            raise IngestionError(Issue.OUTPUT_UNVERIFIED)
        for element in session.document.elements:
            path = element.locator.path
            if path in cleared:
                continue
            result = actual[path]
            if result.segment.text != expected[path]:
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)
            if result.kind is not element.kind and not (
                    element.kind is ValueKind.NUMBER and result.kind is ValueKind.TEXT
                    and expected[path] != element.segment.text):
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)

    @staticmethod
    def _verify_pdf(session: Session, written: DocumentIR, expected: dict) -> None:
        pages = {element.locator.path[0] for element in session.document.elements if element.locator.bbox}
        after = {element.locator.path[0] for element in written.elements if element.locator.bbox}
        if not after <= pages:
            raise IngestionError(Issue.OUTPUT_UNVERIFIED)
        text_by_page: dict[str, str] = {}
        for element in written.elements:
            if element.locator.bbox is None and element.segment.text and not (
                    element.locator.path[-1] == "producer" and _PRODUCER.fullmatch(element.segment.text)):
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)  # Metadata must be gone.
            text_by_page[element.locator.path[0]] = (text_by_page.get(element.locator.path[0], "")
                                                     + "".join(element.segment.text.split()))
        kept_by_page: dict[str, str] = {}
        for element in session.document.elements:
            if element.locator.bbox is not None:
                page = element.locator.path[0]
                kept_by_page[page] = kept_by_page.get(page, "") + "".join(
                    LABEL.sub("", expected[element.locator.path]).split())
        # Verify by exact occurrence count per page (not mere substring membership):
        # if a redacted string also appears once kept (or inside a longer kept word),
        # the post-redaction count MUST NOT exceed the expected kept count.
        for element in session.document.elements:
            path = element.locator.path
            if element.locator.bbox is None or expected[path] == element.segment.text:
                continue
            page = path[0]
            page_after = text_by_page.get(page, "")
            page_kept = kept_by_page.get(page, "")
            for span in _changed(element.segment.text, expected[path]):
                needle = "".join(span.split())
                if needle and page_after.count(needle) > page_kept.count(needle):
                    raise IngestionError(Issue.OUTPUT_UNVERIFIED)

    @staticmethod
    def _summary(session: Session, items: dict[str, Item], kept_ids: frozenset[str], reviewed: DocumentAnalysis,
                 reversible: bool, text_only: bool) -> dict:
        counts: dict[str, int] = {}
        for path, decision in reviewed.decisions:
            for span in decision.spans if path[-1] != _CACHE else ():
                label = describe(span.finding.entity_type).label
                counts[label] = counts.get(label, 0) + 1
        # Only what the person chose to keep; findings covered by a confirmed column suggestion are hidden.
        kept = sum(len(items[item_id].occurrences) for item_id in kept_ids)
        return {
            "protected": counts, "total": sum(counts.values()), "kept": max(0, kept),
            "reversible": reversible, "text_only": text_only, "complete": session.complete,
            "issues": list(session.issues),
        }

    @staticmethod
    def _text_export(session: Session, expected: dict) -> str:
        lines = []
        for element in session.document.elements:
            if _content(element):
                value = expected[element.locator.path]
                if value.strip():
                    lines.append(value)
        header = ("PrivacyGuard: проверенная текстовая версия документа. Форматирование и непроверенные части"
                  " (картинки, вложения, внедрённые объекты) в неё не входят.")
        return header + "\n\n" + "\n".join(lines) + "\n"

    # Restoration --------------------------------------------------------------

    def history(self) -> list[dict]:
        now = int(self._clock())
        return [{
            "id": record_id, "created": created, "expires": expires, "name": payload.get("name", ""),
            "format": payload.get("format", ""), "count": len(payload.get("labels", {})),
            "active": expires > now and not payload.get("unavailable"),
        } for record_id, created, expires, payload in self._history.list()]

    def forget(self, record_id: str) -> None:
        record = self._history.get(record_id)
        if record is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        # SR-14: the record disappears only after its scope is tombstoned.
        self._drop(Scope(*record["scope"]), record["epoch"], strict=True)
        self._history.remove(record_id)

    def find_record(self, blob: bytes) -> str | None:
        return self._history.by_output(hashlib.sha256(blob).hexdigest())

    def _values(self, record: dict, labels: set[str]) -> dict[str, str]:
        scope = Scope(*record["scope"])
        context = TrustedContext(scope.tenant_id, scope.owner_user_id, scope.session_id, record["epoch"])
        known = sorted(label for label in labels if label in record["labels"])
        if not known:
            return {}
        # One Vault transaction for all labels: the projection is loaded and checked once.
        fragments: list = []
        for label in known:
            ref = record["labels"][label]
            fragments += [TokenRef(ref[0], ref[1], ValueKind(ref[2])), Text(_SEPARATOR)]
        with self._lock:
            try:
                joined = self._vault.restore_fragments(scope, context, record["projection"], tuple(fragments))
            except VaultError as error:
                raise ProtectionError(error.code) from None
        parts = joined.split(_SEPARATOR)
        if len(parts) != len(known) + 1 or parts[-1]:
            raise ProtectionError("OUTPUT_UNVERIFIED")
        return dict(zip(known, parts[:-1]))

    def restore_text(self, text: str, record_id: str) -> tuple[str, int]:
        record = self._history.get(record_id) if type(record_id) is str else None
        if record is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        if type(text) is not str or len(text) > MAX_INPUT:
            raise ProtectionError("INPUT_INVALID")
        found = {match[0] for match in LABEL.finditer(text)}
        if not found:
            raise ProtectionError("RESTORE_NO_LABELS")
        values = self._values(record, found)
        restored = LABEL.sub(lambda match: values.get(match[0], match[0]), text)
        return restored, sum(1 for match in LABEL.finditer(text) if match[0] in values)

    def restore(self, name: str, blob: bytes, *, record_id: str | None = None,
                progress: Progress | None = None) -> Output:
        progress = progress or (lambda _stage, _value: None)
        format = detect_format(name, blob)
        record_id = record_id or self.find_record(blob)
        record = self._history.get(record_id) if record_id else None
        if record is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        if format is DocumentFormat.PDF:
            raise ProtectionError("RESTORE_PDF")
        options = record.get("options", {})
        progress("Открываем документ в защищённой среде", 0.1)
        try:
            document = ingest_document(blob, format, sandbox=self._sandbox, **options)
        except IngestionError as error:
            raise ProtectionError(error.code.value) from None
        if not document.complete:
            raise ProtectionError("COVERAGE_INCOMPLETE")
        found = {match[0] for element in document.elements for match in LABEL.finditer(element.segment.text)
                 if element.locator.path[-1] != _CACHE}
        if not found:
            raise ProtectionError("RESTORE_NO_LABELS")
        progress("Восстанавливаем значения", 0.3)
        values = self._values(record, found)
        edits, expected = {}, {}
        for element in document.elements:
            text, path = element.segment.text, element.locator.path
            if path[-1] == _CACHE:
                # A result Excel stored after the protected copy was opened is recalculated as well.
                if text:
                    edits[path] = ((0, len(text), ""),)
                else:
                    expected[path] = text
                continue
            spans = tuple((match.start(), match.end(), values[match[0]])
                          for match in LABEL.finditer(text) if match[0] in values)
            expected[path] = LABEL.sub(lambda match: values.get(match[0], match[0]), text)
            if spans:
                edits[path] = spans
        if not any(path[-1] != _CACHE for path in edits):
            raise ProtectionError("RESTORE_NO_LABELS")
        progress("Записываем документ", 0.5)
        try:
            content = write_document(blob, format, edits, sandbox=self._sandbox, **_write_options(options))
            progress("Проверяем результат", 0.75)
            written = ingest_document(content, format, sandbox=self._sandbox, **options)
        except IngestionError as error:
            raise ProtectionError(error.code.value) from None
        actual = {element.locator.path: element.segment.text for element in written.elements}
        if not written.complete or actual != expected or any(
                item.kind == "thumbnail" for item in written.coverage.inventory):
            raise ProtectionError("OUTPUT_UNVERIFIED")
        progress("Готово", 1.0)
        summary = {"restored": sum(len(spans) for path, spans in edits.items() if path[-1] != _CACHE),
                   "missing": len(found - values.keys())}
        return Output(_restored_name(name), _MEDIA[format], content, summary, record_id)


class _Labels:
    """Allocate readable labels such as [ИМЯ-1]: one per distinct key, numbered per tag."""

    def __init__(self, suffix: str) -> None:
        self._suffix = suffix
        self._counters: dict[str, int] = {}
        self._by_key: dict[object, str] = {}

    def new(self, entity_type: str) -> str:
        tag = describe(entity_type).tag
        self._counters[tag] = self._counters.get(tag, 0) + 1
        return f"[{tag}-{self._counters[tag]}{self._suffix}]"

    def get(self, key: object, entity_type: str) -> str:
        label = self._by_key.get(key)
        if label is None:
            label = self._by_key[key] = self.new(entity_type)
        return label


def _column_hints(document: DocumentIR, items: dict[str, Item]) -> None:
    """Suggest whole cells under a recognised header (ФИО, Телефон, ИИН…) for review.

    A header from an untrusted file never changes the policy by itself; the suggestion
    becomes protection only through the person's review, like a manual mark.
    """
    from .detection import DetectionContext
    from .detection_context import context_entities

    # Cells with findings keep them, unless every finding is a part of the cell of the column's own
    # unlocked category (for example only the surname of a full name): then the whole cell is
    # still suggested and, if confirmed, replaces those findings (Workspace.protect).
    found: dict[tuple, list[tuple[Item, int, int]]] = {}
    for item in items.values():
        for path, start, end in item.occurrences:
            found.setdefault(path, []).append((item, start, end))
    header_row: dict[tuple, int] = {}
    headers: dict[tuple, str] = {}
    all_cells = []
    for element in document.elements:
        path = element.locator.path
        if len(path) < 2 or not path[-1].startswith("cell.") or not path[-2].startswith("row."):
            continue
        table, row, column = path[:-2], int(path[-2][4:]), path[-1]
        text = element.segment.text.strip()
        if 1 <= row <= 10 and (table not in header_row or header_row[table] == row):
            try:
                entities = context_entities(DetectionContext(header=text)) if 0 < len(text) <= 120 else ()
            except ValueError:
                entities = ()
            if len(entities) == 1:
                header_row[table] = row
                headers[(table, column)] = entities[0]
                continue
        if text and element.kind in (ValueKind.TEXT, ValueKind.NUMBER):
            all_cells.append((table, row, column, element))
    cells = [(table, column, element) for table, row, column, element in all_cells
             if row > header_row.get(table, 1)]
    grouped: dict[tuple[str, str], Item] = {}
    for table, column, element in cells:
        entity = headers.get((table, column))
        if entity is None:
            continue
        value = element.segment.text
        start = len(value) - len(value.lstrip())
        end = len(value.rstrip())
        inside = found.get(element.locator.path, ())
        if any(item.locked or item.entity_type != entity or (s, e) == (start, end) for item, s, e in inside):
            continue
        key = (entity, value[start:end])
        item = grouped.get(key)
        if item is None:
            item = grouped[key] = Item(f"c{len(items) + len(grouped) + 1}", entity, value[start:end], "medium",
                                       False, source="column")
        item.occurrences.append((element.locator.path, start, end))
    # Excel keeps cell text once in a shared-string table: a suggestion covers that entry and every
    # cell showing the same text, so the original never stays in the file.
    shared = {element.segment.text for element in document.elements
              if len(element.locator.path) == 2 and element.locator.path[-1].startswith("string.")}
    if shared and grouped:
        same: dict[str, list[tuple]] = {}
        for element in document.elements:
            path = element.locator.path
            if element.kind is ValueKind.TEXT and element.segment.text in shared and (
                    path[-1].startswith("string.") or path[0] == "workbook" and path[-1].startswith("cell.")):
                same.setdefault(element.segment.text, []).append(path)
        texts = {element.locator.path: element.segment.text for element in document.elements}
        for item in grouped.values():
            for path, start, end in list(item.occurrences):
                item.occurrences.extend((other, start, end) for other in same.get(texts[path], ())
                                        if (other, start, end) not in item.occurrences)
    items.update((item.item_id, item) for item in grouped.values())


def _comparison(session: Session, edits: dict, expected: dict) -> dict:
    """Changed readable elements as before/after pairs with the replaced ranges, in document order."""
    pairs, total = [], 0
    for element in session.document.elements:
        path = element.locator.path
        after = expected[path]
        if not _content(element) or after == element.segment.text:
            continue
        total += 1
        if len(pairs) < _COMPARE_LIMIT:
            before = element.segment.text[:_COMPARE_CHARS]
            pairs.append({"where": _where(path, session.format, element), "before": before,
                          "after": after[:_COMPARE_CHARS],
                          "removed": [[start, min(end, len(before))] for start, end, _ in edits.get(path, ())
                                      if start < len(before)]})
    return {"items": pairs, "total": total}


def _apply(text: str, spans: tuple[tuple[int, int, str], ...]) -> str:
    parts, cursor = [], 0
    for start, end, label in spans:
        parts += [text[cursor:start], label]
        cursor = end
    return "".join(parts) + text[cursor:]


def _changed(original: str, protected: str) -> list[str]:
    """Original fragments that the protected text replaced with labels."""
    pieces = LABEL.split(protected)
    literals = [pieces[index] for index in range(0, len(pieces), 4)]
    result, cursor = [], 0
    for index, literal in enumerate(literals):
        position = original.find(literal, cursor) if literal else (len(original) if index == len(literals) - 1
                                                                    else cursor)
        if position < 0:
            return [original]
        if index:
            result.append(original[cursor:position])
        cursor = position + len(literal)
    return [item for item in result if item]


def _likely_delimiter(blob: bytes, encoding: str | None) -> str:
    try:
        head = blob[:65536].decode(encoding or "utf-8", errors="ignore").splitlines()[0]
    except IndexError:
        return ","
    return max((",", ";", "\t", "|"), key=head.count)


def _write_options(options: dict) -> dict:
    return {key: value for key, value in options.items() if key in ("encoding", "delimiter", "first_row_header")}


def _output_name(name: str, suffix: str | None) -> str:
    path = Path(name)
    return f"{path.stem} (защищено){suffix or path.suffix}"


def _restored_name(name: str) -> str:
    path = Path(name)
    stem = path.stem.replace(" (защищено)", "")
    return f"{stem} (восстановлено){path.suffix}"


def _where(path: tuple[str, ...], format: DocumentFormat, element) -> str:
    """A short human location such as «Страница 2» or «Строка 5, столбец 3»."""
    numbers = {part.split(".", 1)[0]: part.split(".", 1)[1] for part in path if "." in part}
    if format is DocumentFormat.PDF and "page" in numbers:
        return f"Страница {numbers['page']}"
    if format is DocumentFormat.PPTX:
        if "slide" in numbers:
            slide = numbers["slide"]
            return (f"Заметки к слайду {slide}" if "notes" in path else
                    f"Примечание к слайду {slide}" if "comments" in numbers else f"Слайд {slide}")
        if any(part.split(".", 1)[0] in ("slide_master", "slide_layout", "notes_master", "handout_master")
               for part in path):
            return "Образец слайдов"
    if "row" in numbers and "cell" in numbers:
        return f"Строка {numbers['row']}, столбец {numbers['cell']}"
    if format is DocumentFormat.TEXT and "paragraph" in numbers:
        return f"Строка {numbers['paragraph']}"
    if element.element_type is ElementType.COMMENT:
        return "Примечание"
    if element.element_type is ElementType.METADATA:
        return "Свойства документа"
    return ""


def default_home() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "PrivacyGuard" / "data"
    if os.name != "nt":
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            return Path(xdg) / "PrivacyGuard" / "data"
        return Path.home() / ".local" / "share" / "PrivacyGuard" / "data"
    raise ProtectionError("VAULT_UNAVAILABLE")
