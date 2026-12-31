"""PrivacyGuard product service: analyse, review, protect, verify, restore.

`Workspace` is the stable programming interface used by the desktop application.
Documents are extracted in an isolated worker, detection runs through the Presidio
registry, protected text is rendered by Presidio Anonymizer, reversible values are
kept in the local Vault, and every written file is extracted again and compared
before it is returned. Any failure raises `ProtectionError` with a stable code and
no document content.
"""

import hashlib
import os
import re
import secrets
import threading
import time
from bisect import bisect_left, insort
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from itertools import accumulate
from pathlib import Path
from uuid import uuid4

from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig, RecognizerResult

from . import __version__
from ._history import _History
from .errors import ProtectionError
from ._sandbox import Sandbox
from .audit import AuditError, AuditLog
from .categories import CATEGORIES, describe, rule_hint
from .document_ir import (
    MAX_INPUT, MAX_ITEMS, MAX_REPLACEMENT, DocumentFormat, DocumentIR, ElementType, IngestionError, Issue, ValueKind,
)
from .linking import link
from .ingestion import (
    DocumentAnalysis, ReviewedSpan, ReviewError, analyze_document, apply_review, ingest_document, write_document,
)
from .organization import ActivePolicy, OrgPolicy, ProtectionProfile, current_user_in_group, load_active_policy
from .policies import POLICY_VERSION, Action, PolicyEngine, Profile
from .tokenization import Text, TokenRef
from .validation import Validation
from .vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError


__all__ = ["SUPPORTED_EXTENSIONS", "Item", "Output", "ProtectionError", "Session", "Workspace", "detect_format"]

Progress = Callable[[str, float], None]
RESTORE_DAYS = 365
SESSION_SECONDS = 30 * 60
PREVIEW_PAGE = 2000
# A protection this process did not begin and that is not published after this time was interrupted.
_UNFINISHED_SECONDS = 3600
_COMPARE_LIMIT = 400
_COMPARE_CHARS = 4000
_EXTENSIONS = {
    ".pdf": DocumentFormat.PDF, ".docx": DocumentFormat.DOCX, ".xlsx": DocumentFormat.XLSX,
    ".pptx": DocumentFormat.PPTX, ".csv": DocumentFormat.CSV, ".txt": DocumentFormat.TEXT,
}
SUPPORTED_EXTENSIONS = tuple(_EXTENSIONS)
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
_WML = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"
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
    f"{_WML}comment@{_WML}author", f"{_WML}comment@{_WML}initials",
    f"{_W15}person@{_W15}author", f"{_W15}presenceInfo@{_W15}userId", f"{_W15}presenceInfo@{_W15}providerId",
})
# A stored formula result may repeat values protected elsewhere; it is removed and recalculated.
_CACHE = "formula_cache"
_TAGS = "|".join(sorted({re.escape(item.tag) for item in CATEGORIES.values()}, key=len, reverse=True))
# [ИМЯ-1], [ИМЯ-1.2] (a second spelling of the same person, 1.21) and a record marker (#3f2a19b027a1b8d2).
LABEL = re.compile(rf"\[(?P<tag>{_TAGS})-(?P<number>[1-9][0-9]{{0,5}})(?:\.(?P<variant>[2-9]|[1-9][0-9]{{1,2}}))?"
                   rf"(?:#(?P<marker>[0-9a-f]{{4}}(?:[0-9a-f]{{12}})?))?\]")
# Values never contain NUL: decoders reject control characters and XML forbids it.
_SEPARATOR = "\x00"
# At most this many distinct label-like texts of an original are kept with its record.
_LITERALS = 4096
_PRODUCER = re.compile(r"MuPDF [0-9.]{1,16}")
_CONFIDENCE = {
    Validation.CHECKSUM_VALID: "high", Validation.STRUCTURE_VALID: "high",
    Validation.CONTEXTUAL: "medium", Validation.FORMAT_ONLY: "medium",
}


_TEXT_HEADER = {
    "ru": "PrivacyGuard: проверенная текстовая версия документа. Форматирование и непроверенные части"
          " (картинки, вложения, внедрённые объекты) в неё не входят.",
    "kk": "PrivacyGuard: құжаттың тексерілген мәтіндік нұсқасы. Пішім мен тексерілмеген бөліктер"
          " (суреттер, тіркемелер, ендірілген нысандар) оған кірмейді.",
    "en": "PrivacyGuard: verified text version of the document. Formatting and unverified parts"
          " (pictures, attachments, embedded objects) are not included.",
}


def _format_code(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return _EXTENSIONS[suffix].value if suffix in _EXTENSIONS else ""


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
    rule: str = ""
    """Rule of the strongest evidence, for the review explanation (never a value)."""
    default_keep: bool = False
    """The organization profile marks the category optional: offered readable, hidden on request."""
    replaces: list[tuple[str, tuple[str, ...], int, int]] = field(default_factory=list, repr=False)
    """Occurrences of earlier items (item id, path, start, end) this manual edit replaces while it exists."""

    @property
    def label(self) -> str:
        return describe(self.entity_type).label


@dataclass(slots=True, repr=False)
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
    policy: OrgPolicy = field(repr=False, default=None)
    profile: ProtectionProfile = field(repr=False, default=None)
    mirrors: dict = field(repr=False, default=None)
    """Excel shared-string entries by text, and the cells showing that text (`_mirrors`)."""

    @property
    def complete(self) -> bool:
        return self.document.complete


@dataclass(frozen=True, slots=True, repr=False)
class Output:
    name: str
    media_type: str
    content: bytes = field(repr=False)
    summary: dict
    record_id: str | None = None


def writable_name(name: str) -> str:
    """A file name without the unpaired surrogates Windows allows, which UTF-8 cannot carry."""
    return re.sub("[\ud800-\udfff]", "_", name)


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


def _windows_seal() -> tuple[Callable[[bytes], bytes], Callable[[bytes], bytes]]:
    from .vault_keys import dpapi_sealer

    return dpapi_sealer(b"PrivacyGuard history v1")


class Workspace:
    """One local user's PrivacyGuard data directory and isolated document worker."""

    def __init__(self, home: Path, sandbox: Sandbox, *, key_store=None, sealer=None,
                 clock: Callable[[], float] = time.time, session_limit: int | None = None,
                 policy: ActivePolicy | None = None, audit: AuditLog | None | bool = True) -> None:
        self._home = Path(home)
        self._sandbox = sandbox
        self._clock = clock
        self._session_limit = session_limit
        self._lock = threading.RLock()
        # Vault transactions of large documents take seconds: they wait for each other here, never for
        # or against reviews and session expiry, which use `_lock`.
        self._vault_lock = threading.RLock()
        self._unpublished: set[str] = set()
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
            # Without a history no protected copy was ever published, so databases that hold nothing are
            # a first start that was killed. Beside a history they are damage and stay closed.
            if not (self._home / "history.db").exists():
                self._authority.discard_unused()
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
        self._active = policy if policy is not None else load_active_policy(self._home)
        self._audit = AuditLog(self._home / "audit.db", clock=clock) if audit is True else (audit or None)
        self.audit_failures = 0
        self._corporate_engines: dict[tuple[str, str], PolicyEngine] = {}
        self.enforce_retention()

    # Organization policy and audit ------------------------------------------------

    @property
    def policy(self) -> ActivePolicy:
        return self._active

    @property
    def audit(self) -> AuditLog | None:
        return self._audit

    def set_policy(self, active: ActivePolicy) -> None:
        """Apply a newly loaded policy to later operations; open sessions keep the one they began with."""
        with self._lock:
            self._active = active
        self.enforce_retention()
        self._log("policy", "ok" if active.policy is not None else "failed", code=active.error or "")

    def _require_policy(self) -> OrgPolicy:
        active = self._active
        if active.policy is None:
            raise ProtectionError(active.error or "ORG_POLICY_INVALID")
        return active.policy

    def _log(self, event: str, outcome: str = "ok", *, strict: bool = False, policy: OrgPolicy | None = None,
             **fields) -> None:
        """Write an audit entry. With `strict` a failed write stops the operation (restoration)."""
        if self._audit is None:
            return
        policy = policy if policy is not None else self._active.policy
        try:
            self._audit.record(event, outcome, app=__version__, detection=POLICY_VERSION, policy=policy, **fields)
        except AuditError:
            self.audit_failures += 1
            if strict:
                raise ProtectionError("AUDIT_UNAVAILABLE") from None

    @contextmanager
    def _audited(self, event: str, progress: Progress | None, **fields) -> Iterator[Progress]:
        """Record an operation that fails or that its caller cancels through `progress` (SR-20).

        The caller records its own success."""
        interrupted = []

        def step(stage: str, value: float) -> None:
            if progress is not None:
                try:
                    progress(stage, value)
                except Exception:
                    interrupted.append(True)
                    raise

        try:
            yield step
        except ProtectionError as error:
            self._log(event, "failed", code=error.code, **fields)
            raise
        except Exception:
            self._log(event, "cancelled" if interrupted else "failed", code="" if interrupted else "INTERNAL", **fields)
            raise

    def enforce_retention(self) -> int:
        """Revoke restoration for records past their term or the organization's retention limit."""
        policy = self._active.policy
        if policy is None:
            return 0
        limit = max(profile.retention_days for profile in policy.profiles.values())
        now = int(self._clock())
        revoked = 0
        for record_id, created, expires in self._history.due(now, limit):
            ends = min(expires, created + limit * 86_400)
            if ends > now:
                continue
            try:
                record = self._history.get(record_id)
            except ProtectionError:
                # An unreadable record names no scope. Past its own term the Vault refuses that scope and
                # removes the values itself; before it, only the record's own term can end it.
                if expires > now:
                    continue
            else:
                if record is None:
                    continue
                try:
                    self._drop(Scope(*record["scope"]), record["epoch"])
                except ProtectionError:
                    continue  # Retried at the next start; the Vault still refuses expired scopes itself.
            if self._history.set_state(record_id, "expired", ends):
                self._log("expire", policy=policy)
                revoked += 1
        self._remove_unfinished(now)
        self._history.purge_masked(now - RESTORE_DAYS * 86_400)
        if self._audit is not None:
            try:
                self._audit.purge(policy.audit_days)
            except AuditError:
                self.audit_failures += 1
        return revoked

    def _remove_unfinished(self, now: int) -> None:
        """Remove the values of protections that a killed process never published."""
        removed = False
        for record_id, scope in self._history.unfinished(now - _UNFINISHED_SECONDS, frozenset(self._unpublished)):
            if scope is None:
                self._history.finish(record_id)  # Unreadable: the Vault removes the scope when it expires.
                continue
            try:
                self._discard(record_id, Scope(*scope))
                removed = True
            except ProtectionError:
                pass  # The row stays claimed and is tried again.
        if removed:
            with self._vault_lock:
                try:
                    self._authority.purge_expired()
                except VaultError:
                    pass  # The scopes are tombstoned; the next start purges them.

    # Analysis -----------------------------------------------------------------

    def analyze(self, name: str, blob: bytes, *, progress: Progress | None = None,
                profile: str | None = None) -> Session:
        policy = self._require_policy()
        chosen = policy.profile(profile)
        with self._audited("analyze", progress, policy=policy, profile=chosen.profile_id,
                           format=_format_code(name)) as step:
            session = self._analyze(name, blob, step, policy, chosen)
        counts: dict[str, int] = {}
        for item in session.items.values():
            counts[item.entity_type] = counts.get(item.entity_type, 0) + len(item.occurrences)
        self._log("analyze", policy=policy, profile=chosen.profile_id, format=session.format.value,
                  coverage="complete" if session.complete else "partial", counts=counts)
        return session

    def _analyze(self, name: str, blob: bytes, progress: Progress, policy: OrgPolicy,
                 profile: ProtectionProfile) -> Session:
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

        engine = None
        if policy.corporate is not None:
            cache_key = (policy.source, policy.digest)
            with self._lock:
                engine = self._corporate_engines.get(cache_key)
            if engine is None:
                from .detection import DetectionError, Detector

                try:
                    built = PolicyEngine(Detector(corporate=policy.corporate))
                except DetectionError as error:
                    raise ProtectionError(error.code) from None
                with self._lock:
                    if len(self._corporate_engines) >= 4:
                        self._corporate_engines.clear()
                    engine = self._corporate_engines.setdefault(cache_key, built)
        analysis = analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
                                    checkpoint=checkpoint, engine=engine)
        if analysis.action is Action.BLOCK and (
            analysis.reasons != ("COVERAGE_INCOMPLETE",) or document.complete or not analysis.decisions
            or any(decision.action is Action.BLOCK for _, decision in analysis.decisions)
        ):
            raise ProtectionError(analysis.reasons[0] if analysis.reasons else "POLICY_BLOCKED")
        items = self._items(document, analysis)
        _column_hints(document, items)
        for item in items.values():
            # The organization profile can only strengthen: a mandatory category is never kept, an
            # optional one is offered readable and still hidden on request (D-36).
            item.locked = item.locked or item.entity_type in profile.mandatory
            item.default_keep = not item.locked and item.entity_type in profile.optional
        issues = tuple(sorted({code for _, code in document.coverage.unsupported}))
        session = Session(uuid4().hex, writable_name(Path(name).name), format, blob, options, document, analysis, items,
                          issues, notes, self._clock(), policy, profile)
        progress("Готово", 1.0)  # The last chance to cancel: afterwards the session belongs to the caller.
        with self._lock:
            self._expire()
            if self._session_limit is not None and len(self._sessions) >= self._session_limit:
                raise ProtectionError("APP_BUSY")
            self._sessions[session.session_id] = session
        return session

    def analyze_text(self, text: str, *, progress: Progress | None = None, profile: str | None = None) -> Session:
        if type(text) is not str or not text.strip():
            raise ProtectionError("INPUT_INVALID")
        try:
            blob = text.encode("utf-8")
        except UnicodeError:
            raise ProtectionError("INPUT_INVALID") from None
        return self.analyze("Текст.txt", blob, progress=progress, profile=profile)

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
                        f"i{len(items) + 1}", finding.entity_type, value, confidence, locked, hint=hint,
                        rule=finding.rule_id,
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

    def has_session(self, session_id: str) -> bool:
        with self._lock:
            self._expire()
            return session_id in self._sessions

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
        """Mark every exact occurrence of a typed text fragment.

        Typed text only adds protection: an occurrence already inside a finding is left to it, and one
        that overlaps findings grows to cover them whole and replaces them (a merge)."""
        if (type(text) is not str or not text.strip() or len(text) > 500
                or type(entity_type) is not str or entity_type not in CATEGORIES):
            raise ProtectionError("REVIEW_INVALID")
        text = text.strip()
        with self._lock:
            session = self.session(session_id)
            targets = [(element.locator.path, position, position + len(text))
                       for element in session.document.elements
                       for position in _positions(element.segment.text, text)]
            if not targets:
                raise ProtectionError("MANUAL_NOT_FOUND")
            return self._mark(session, entity_type, targets, strict=False, grow=True)

    def mark(self, session_id: str, entity_type: str, spans: object, *, everywhere: bool = False) -> Item:
        """Protect exact ranges chosen in the review: a word, part of a finding, or several findings.

        `spans` are (element index, start, end) in the preview's numbering. With `everywhere`, the one
        range also marks every other exact occurrence of its text. Findings the new range touches are
        replaced while it exists; removing it (undo) brings them back. A locked or mandatory finding
        is replaced only by a range of its own category that covers it whole.
        """
        if (type(entity_type) is not str or entity_type not in CATEGORIES or type(everywhere) is not bool
                or type(spans) not in (list, tuple) or not 0 < len(spans) <= 1000 or (everywhere and len(spans) != 1)):
            raise ProtectionError("REVIEW_INVALID")
        with self._lock:
            session = self.session(session_id)
            elements = session.document.elements
            targets = []
            for span in spans:
                if (type(span) not in (list, tuple) or len(span) != 3 or any(type(value) is not int for value in span)
                        or not 0 <= span[0] < len(elements)):
                    raise ProtectionError("REVIEW_INVALID")
                index, start, end = span
                text = elements[index].segment.text
                if not 0 <= start < end <= len(text) or end - start > 500:
                    raise ProtectionError("REVIEW_INVALID")
                # Blanks at the edges of a selection are never part of a value.
                while start < end and text[start].isspace():
                    start += 1
                while end > start and text[end - 1].isspace():
                    end -= 1
                if start == end:
                    raise ProtectionError("REVIEW_INVALID")
                targets.append((elements[index].locator.path, start, end))
            if everywhere:
                path, start, end = targets[0]
                value = next(element.segment.text for element in elements if element.locator.path == path)[start:end]
                targets = [(element.locator.path, position, position + len(value)) for element in elements
                           for position in _positions(element.segment.text, value)]
            else:
                # Excel keeps a cell's text once in the shared-string table: a range in such a cell also
                # covers that entry and every cell showing the same text, so no copy stays in the file.
                shared, cells = _mirrors(session)
                texts = {element.locator.path: element.segment.text for element in elements}
                targets = list(dict.fromkeys(
                    (other, start, end) for path, start, end in targets
                    for other in ((path,) if texts[path] not in shared else (*shared[texts[path]], *cells[texts[path]]))))
            return self._mark(session, entity_type, targets, strict=not everywhere)

    @staticmethod
    def _mark(session: Session, entity_type: str, targets: list, *, strict: bool, grow: bool = False) -> Item:
        """Add a manual item over `targets`; with `strict` every target must be accepted. With `grow` a
        target inside a finding is skipped and one overlapping findings is widened over them."""
        replaced = _replaced(session.items.values())
        active: dict[tuple[str, ...], list[tuple[Item, int, int]]] = {}
        available = MAX_ITEMS
        for item in session.items.values():
            if item.manual:
                available -= len(item.occurrences)
            for path, start, end in item.occurrences:
                if (item.item_id, path, start, end) not in replaced:
                    active.setdefault(path, []).append((item, start, end))
        findings = {path: _Ranges(entries) for path, entries in active.items()}
        taken: dict[tuple[str, ...], list[tuple[int, int]]] = {}
        nothing = _Ranges(())
        occurrences, replaces, locked, seen, refused = [], [], False, set(), None
        for path, start, end in targets:
            inside = findings.get(path, nothing)
            touched = inside.touching(start, end)
            if grow:
                if any(s <= start and end <= e for _, s, e in touched):
                    refused = refused or "REVIEW_OVERLAP"
                    continue
                while touched and (min(s for _, s, _ in touched) < start or max(e for _, _, e in touched) > end):
                    start, end = min(start, *(s for _, s, _ in touched)), max(end, *(e for _, _, e in touched))
                    touched = inside.touching(start, end)
            blocked = next((item for item, s, e in touched if item.locked and (
                s < start or end < e or item.entity_type != entity_type)), None)
            # Accepted ranges never overlap, so only the last one that starts before `end` can.
            accepted = taken.setdefault(path, [])
            before = bisect_left(accepted, (end,))
            overlap = before > 0 and accepted[before - 1][1] > start
            if blocked is not None or overlap:
                refused = "REVIEW_LOCKED" if blocked is not None else "REVIEW_OVERLAP"
                if strict:
                    raise ProtectionError(refused)
                continue
            if len(occurrences) >= available:
                raise ProtectionError("RESOURCE_LIMIT")
            occurrences.append((path, start, end))
            insort(accepted, (start, end))
            for item, s, e in touched:
                if (item.item_id, path, s, e) not in seen:
                    seen.add((item.item_id, path, s, e))
                    replaces.append((item.item_id, path, s, e))
                    locked = locked or item.locked
        if not occurrences:
            raise ProtectionError(refused or "MANUAL_NOT_FOUND")
        value = next((element.segment.text[occurrences[0][1]:occurrences[0][2]]
                      for element in session.document.elements if element.locator.path == occurrences[0][0]), "")
        # An edit of a locked finding stays locked: it can be undone, never kept readable.
        item = Item(f"m{uuid4().hex[:10]}", entity_type, value, "high", locked, occurrences, manual=True,
                    source="manual", replaces=replaces)
        session.items[item.item_id] = item
        return item

    def remove_manual(self, session_id: str, item_id: str) -> None:
        """Remove a manual edit; the findings it replaced come back (undo)."""
        with self._lock:
            session = self.session(session_id)
            if item_id in session.items and session.items[item_id].manual:
                del session.items[item_id]

    def effective_items(self, session: Session) -> tuple[Item, ...]:
        """Items with only the occurrences no manual edit replaces; fully replaced findings are left out."""
        with self._lock:
            items = tuple(session.items.values())
        replaced = _replaced(items)
        # A shared-string entry is shown and counted through the cells that display it.
        hidden = {path for paths in _mirrors(session)[0].values() for path in paths}
        result = []
        for item in items:
            occurrences = [(path, start, end) for path, start, end in item.occurrences
                           if (item.item_id, path, start, end) not in replaced and path not in hidden]
            if occurrences:
                result.append(item if len(occurrences) == len(item.occurrences) else replace(
                    item, occurrences=occurrences))
        return tuple(result)

    def preview(self, session_id: str, *, offset: int = 0, limit: int = PREVIEW_PAGE) -> dict:
        """One page of readable elements with highlighted ranges, in document order."""
        session = self.session(session_id)
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 0 < limit <= PREVIEW_PAGE:
            raise ProtectionError("REVIEW_INVALID")
        marks: dict[tuple[str, ...], list] = {}
        for item in self.effective_items(session):
            for path, start, end in item.occurrences:
                marks.setdefault(path, []).append((start, end, item.item_id))
        result, seen = [], 0
        hidden = {path for paths in _mirrors(session)[0].values() for path in paths}
        for index, element in enumerate(session.document.elements):
            path = element.locator.path
            if not element.segment.text or (not _content(element) and path not in marks) or path in hidden:
                continue
            if path not in marks and _place(path, session.format, element) == ["master"]:
                continue  # Slide masters and layouts are checked; their placeholder text is not shown.
            seen += 1
            if seen <= offset:
                continue
            if len(result) >= limit:
                return {"elements": result, "next": offset + limit}
            # A whole-cell column suggestion is drawn over the findings inside it (longest first).
            entry = {"text": element.segment.text,
                     "marks": sorted(marks.get(path, ()), key=lambda mark: (mark[0], -mark[1], mark[2])),
                     "hidden": element.locator.hidden, "where": _where(path, session.format, element),
                     "place": _place(path, session.format, element), "index": index}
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
                text_only: bool = False, progress: Progress | None = None, language: str = "ru") -> Output:
        with self._lock:
            session = self.session(session_id)
        with self._audited("protect", progress, policy=session.policy, profile=session.profile.profile_id,
                           format=session.format.value) as step:
            output = self._protect(session, kept, reversible, text_only, step, language)
        summary = output.summary
        self._log("protect", policy=session.policy, profile=session.profile.profile_id, format=session.format.value,
                  mode="text" if summary["text_only"] else "reversible" if summary["reversible"] else "final",
                  coverage="complete" if session.complete else "partial",
                  verified=None if summary["text_only"] else True, counts=summary["categories"],
                  kept=summary["kept"])
        return output

    def _protect(self, session: Session, kept: frozenset[str], reversible: bool, text_only: bool,
                 progress: Progress, language: str) -> Output:
        with self._lock:
            items = dict(session.items)
        if not session.complete:
            text_only = True
        reversible = (reversible and session.complete and session.format is not DocumentFormat.PDF
                      and session.profile.reversible)
        unknown = kept - items.keys()
        if unknown:
            raise ProtectionError("REVIEW_INVALID")
        if any(items[item_id].locked for item_id in kept):
            raise ProtectionError("REVIEW_LOCKED")
        # A manual edit kept readable is no edit: the findings it replaced stay in force.
        replaced = _replaced(item for item in items.values() if item.item_id not in kept)
        keep = {(path, start, end) for item_id in kept if items[item_id].source == "detector"
                for path, start, end in items[item_id].occurrences}
        # A confirmed column suggestion covers its whole cell and replaces the findings inside it.
        cells = {path: (start, end) for item in items.values() if item.source == "column" and item.item_id not in kept
                 for path, start, end in item.occurrences if (item.item_id, path, start, end) not in replaced}
        keep |= {(path, start, end) for item in items.values() if item.source == "detector" and not item.locked
                 for path, start, end in item.occurrences
                 if path in cells and cells[path][0] <= start and end <= cells[path][1]}
        keep = frozenset(keep)
        swapped = frozenset((path, start, end) for item_id, path, start, end in replaced
                            if item_id in items and items[item_id].source == "detector") - keep
        added = tuple(ReviewedSpan(path, start, end, item.entity_type)
                      for item in items.values() if item.source != "detector" and item.item_id not in kept
                      for path, start, end in item.occurrences if (item.item_id, path, start, end) not in replaced)
        # A finding whose replacing edit was itself replaced by a range beside it is simply left out;
        # apply_review still refuses to leave out a locked one (REVIEW_LOCKED).
        edited: dict[tuple[str, ...], list] = {}
        for other in added:
            edited.setdefault(other.path, []).append((None, other.start, other.end))
        edited = {path: _Ranges(entries) for path, entries in edited.items()}
        orphan = frozenset(span for span in swapped
                           if span[0] not in edited or not edited[span[0]].touching(span[1], span[2]))
        keep, swapped = keep | orphan, swapped - orphan
        progress("Применяем выбранную защиту", 0.1)
        try:
            reviewed = apply_review(session.analysis, keep=keep, added=added, replaced=swapped,
                                    partial=not session.complete)
        except ReviewError as error:
            raise ProtectionError(error.code) from None
        # Every copy carries a fresh marker; one protected without return is listed as such, so its
        # labels never resolve against a reversible record of the same text (BUG-008).
        suffix = self._label_suffix(session, marked=True)
        record = None
        with ExitStack() as rollback:
            if reversible:
                progress("Сохраняем ключи восстановления", 0.25)
                record, labels = self._tokenize(session, reviewed, suffix, rollback,
                                                session.profile.retention_days)
                record["marker"] = suffix[1:]
                if not record["labels"]:
                    # No restorable values: keep neither a scope nor a history entry.
                    self._discard(record["id"], Scope(*record["scope"]))
                    record = None
            else:
                labels = self._plain_labels(session, reviewed, suffix)
            output = self._protect_output(session, items, kept, reviewed, labels, record is not None, text_only,
                                          progress, language)
            progress("Готово", 1.0)  # The last chance to cancel: the next step publishes the result.
            if record is None:
                self._history.add_masked(suffix[1:], int(self._clock()))
            else:
                self._history.add(record["id"], record["created"], record["expires"],
                                  hashlib.sha256(output.content).hexdigest(), record)
                output = Output(output.name, output.media_type, output.content, output.summary, record["id"])
            rollback.pop_all()
        if record is not None:
            self._unpublished.discard(record["id"])
        return output

    def _protect_output(self, session: Session, items: dict[str, Item], kept: frozenset[str],
                        reviewed: DocumentAnalysis, labels: dict, reversible: bool,
                        text_only: bool, progress: Progress, language: str = "ru") -> Output:
        edits, expected = self._render(session, reviewed, labels)
        if reversible and not text_only and any(
                label and end - start > len(label) * MAX_REPLACEMENT
                for spans in edits.values() for start, end, label in spans):
            raise ProtectionError("RESOURCE_LIMIT")
        summary = self._summary(session, items, kept, reviewed, reversible, text_only)
        # Labels are never empty, so an empty replacement is a cleared author or metadata field.
        summary["metadata_cleared"] = not text_only and any(
            not label for path, spans in edits.items() if path[-1] != _CACHE for _, _, label in spans)
        summary["formulas_recalculated"] = not text_only and any(path[-1] == _CACHE for path in edits)
        summary["changes"] = _comparison(session, edits, expected)
        if text_only:
            content = self._text_export(session, expected, language).encode("utf-8")
            name = _output_name(DocumentFormat.TEXT, language)
            return Output(name, _MEDIA[DocumentFormat.TEXT], content, summary)
        content = session.blob
        try:
            if edits or session.format is DocumentFormat.PDF or any(
                    entry.kind == "thumbnail" for entry in session.document.coverage.inventory):
                progress("Записываем защищённый документ", 0.45)
                content = write_document(session.blob, session.format, edits, sandbox=self._sandbox,
                                         **_write_options(session.options))
            progress("Проверяем результат", 0.7)
            self._verify(session, content, expected, edits)
        except IngestionError as error:
            raise ProtectionError(error.code.value) from None
        return Output(_output_name(session.format, language), _MEDIA[session.format], content, summary)

    def _label_suffix(self, session: Session, *, marked: bool = False) -> str:
        """A reversible protection marks its labels with the record (`[ИМЯ-1#3f2a19b027a1b8d2]`), so labels of another
        document never resolve against it (PG-QA-06). The marker differs from every active record and from
        label-like text already in the document."""
        present = {match["marker"] for element in session.document.elements
                   for match in LABEL.finditer(element.segment.text)}
        if not marked and not present:
            return ""
        for _ in range(256):
            candidate = secrets.token_hex(8)
            if candidate not in present and (not marked or not self._history.contains_marker(candidate)):
                return "#" + candidate
        raise ProtectionError("APP_BUSY")

    @staticmethod
    def _plain_labels(session: Session, reviewed: DocumentAnalysis, suffix: str) -> dict:
        labels = _Labels(suffix, _entities(session.document, reviewed))
        return {(path, span.finding.start, span.finding.end): labels.get(
                    span.finding.entity_type, element.segment.text[span.finding.start:span.finding.end])
                for element, (path, decision) in zip(session.document.elements, reviewed.decisions, strict=True)
                for span in decision.spans}

    def _tokenize(self, session: Session, reviewed: DocumentAnalysis, suffix: str,
                  rollback: ExitStack, days: int = RESTORE_DAYS) -> tuple[dict, dict]:
        now = int(self._clock())
        record_id = uuid4().hex
        document = session.document
        scope = Scope("local", "owner", record_id, document.document_id, document.document_version)
        expires = now + min(days, RESTORE_DAYS) * 86_400
        # The scope is remembered before it exists, so neither a failure nor a killed process leaves its
        # values without a record that ends them (D-61).
        self._unpublished.add(record_id)
        rollback.callback(self._abandon, record_id, scope)
        self._history.begin(record_id, now, [scope.tenant_id, scope.owner_user_id, scope.session_id,
                                             scope.document_id, scope.document_version])
        with self._vault_lock:
            try:
                epoch = self._authority.enroll(scope, Permission.TOKENIZE | Permission.RESTORE, expires_at=expires)
                context = TrustedContext("local", "owner", record_id, epoch)
                # Changing rights would invalidate the projection, so the scope keeps its
                # enrolment; deleting the record tombstones it.
                projection = self._vault.tokenize(scope, context, reviewed)
            except VaultError as error:
                raise ProtectionError(error.code) from None
        labels = _Labels(suffix, _entities(document, reviewed))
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
                    label = labels.get(finding.entity_type, element.segment.text[finding.start:finding.end])
                    if refs.setdefault(label, [fragment.ref_id, fragment.category, fragment.value_kind.value])[0] != (
                            fragment.ref_id):
                        raise ProtectionError("OUTPUT_UNVERIFIED")  # One label, one original value.
                result[(path, finding.start, finding.end)] = label
        record = {
            "id": record_id, "created": now, "expires": expires, "name": session.name,
            "format": session.format.value, "options": session.options, "projection": projection.projection_id,
            "scope": [scope.tenant_id, scope.owner_user_id, scope.session_id, scope.document_id,
                      scope.document_version],
            "epoch": epoch, "labels": refs,
            "policy": [session.policy.policy_id, session.policy.version, session.profile.profile_id],
            # Label-like text the document held before protection («Подпись: [ИМЯ-1]»): it is never
            # one of this record's labels, even when the person confirms the record.
            "literals": sorted({match[0] for element in document.elements
                                for match in LABEL.finditer(element.segment.text) if not match["marker"]})[:_LITERALS],
        }
        return record, result

    def _drop(self, scope: Scope, epoch: int) -> None:
        """Tombstone a record's Vault scope."""
        with self._vault_lock:
            try:
                self._authority.delete(scope, epoch)
            except VaultError as error:
                raise ProtectionError(error.code) from None

    def _discard(self, record_id: str, scope: Scope) -> None:
        """Remove the values of a protection that is not published, then forget that it began."""
        try:
            self._drop(scope, 1)  # A scope that was never published keeps its first epoch.
        except ProtectionError as error:
            if error.code != "AUTH_SCOPE_INVALID":  # Interrupted before the scope was enrolled.
                raise
        self._history.finish(record_id)
        self._unpublished.discard(record_id)

    def _abandon(self, record_id: str, scope: Scope) -> None:
        """`_discard` after a failure whose own error is reported; a leftover is removed later."""
        self._unpublished.discard(record_id)
        try:
            self._discard(record_id, scope)
        except ProtectionError:
            pass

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
                    any(part.startswith("metadata.") for part in path) or path[-1] in ("producer", "language")):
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

    def _verify(self, session: Session, content: bytes, expected: dict, edits: dict) -> None:
        written = ingest_document(content, session.format, sandbox=self._sandbox, **session.options)
        if not written.complete or any(item.kind in ("thumbnail", "structure") for item in written.coverage.inventory):
            # A preview picture or PDF structure tree of the original is never released.
            raise IngestionError(Issue.OUTPUT_UNVERIFIED)
        if session.format is DocumentFormat.PDF:
            self._verify_pdf(session, written, edits)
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
    def _verify_pdf(session: Session, written: DocumentIR, edits: dict) -> None:
        source_pages = {item.path[0] for item in session.document.coverage.inventory if item.kind == "page"}
        written_pages = {item.path[0] for item in written.coverage.inventory if item.kind == "page"}
        if written_pages != source_pages:
            raise IngestionError(Issue.OUTPUT_UNVERIFIED)
        actual_by_page: dict[str, list[str]] = {}
        actual_boxes: dict[str, list[tuple[float, float, float, float]]] = {}
        for element in written.elements:
            if element.locator.bbox is None:
                if element.segment.text and not (
                        element.locator.path[-1] == "producer" and _PRODUCER.fullmatch(element.segment.text)):
                    raise IngestionError(Issue.OUTPUT_UNVERIFIED)  # Metadata must be gone.
                continue
            page = element.locator.path[0]
            if page not in source_pages:
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)
            compact = "".join(element.segment.text.split())
            if compact:
                actual_by_page.setdefault(page, []).append(compact)
                actual_boxes.setdefault(page, []).append(element.locator.bbox)
        expected_by_page: dict[str, list[str]] = {}
        kept_boxes: dict[str, list[tuple[float, float, float, float]]] = {}
        for element in session.document.elements:
            if element.locator.bbox is None:
                continue
            page = element.locator.path[0]
            spans = edits.get(element.locator.path, ())
            kept = _without_spans(element.segment.text, spans) if spans else element.segment.text
            compact = "".join(kept.split())
            if compact:
                expected_by_page.setdefault(page, []).append(compact)
                kept_boxes.setdefault(page, []).append(element.locator.bbox)
        # Verify exact non-whitespace text transformation on every page (no leaked fragments,
        # partial spans, misplaced content, unexpected changes, or loss of unmodified text)
        # and confirm remaining blocks stay within the geometry of kept source blocks.
        for page in source_pages:
            if "".join(actual_by_page.get(page, ())) != "".join(expected_by_page.get(page, ())):
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)
            after_boxes = actual_boxes.get(page, ())
            if not after_boxes:
                continue
            source_kept = kept_boxes.get(page, ())
            if not source_kept:
                raise IngestionError(Issue.OUTPUT_UNVERIFIED)
            min_x = min(box[0] for box in source_kept) - 1.0
            min_y = min(box[1] for box in source_kept) - 1.0
            max_x = max(box[2] for box in source_kept) + 1.0
            max_y = max(box[3] for box in source_kept) + 1.0
            for ax0, ay0, ax1, ay1 in after_boxes:
                if ax0 < min_x or ay0 < min_y or ax1 > max_x or ay1 > max_y:
                    raise IngestionError(Issue.OUTPUT_UNVERIFIED)
                if not any(ax0 <= kx1 + 1.0 and kx0 <= ax1 + 1.0 and ay0 <= ky1 + 1.0 and ky0 <= ay1 + 1.0
                           for kx0, ky0, kx1, ky1 in source_kept):
                    raise IngestionError(Issue.OUTPUT_UNVERIFIED)

    @staticmethod
    def _summary(session: Session, items: dict[str, Item], kept_ids: frozenset[str], reviewed: DocumentAnalysis,
                 reversible: bool, text_only: bool) -> dict:
        counts: dict[str, int] = {}
        categories: dict[str, int] = {}
        for path, decision in reviewed.decisions:
            for span in decision.spans if path[-1] != _CACHE else ():
                label = describe(span.finding.entity_type).label
                counts[label] = counts.get(label, 0) + 1
                categories[span.finding.entity_type] = categories.get(span.finding.entity_type, 0) + 1
        # Only what the person chose to keep; findings covered by a confirmed column suggestion are hidden.
        kept = sum(len(items[item_id].occurrences) for item_id in kept_ids)
        return {
            "protected": counts, "categories": categories, "total": sum(counts.values()), "kept": max(0, kept),
            "reversible": reversible, "text_only": text_only, "complete": session.complete,
            "issues": list(session.issues),
        }

    @staticmethod
    def _text_export(session: Session, expected: dict, language: str = "ru") -> str:
        lines = []
        for element in session.document.elements:
            if _content(element):
                value = expected[element.locator.path]
                if value.strip():
                    lines.append(value)
        header = _TEXT_HEADER.get(language, _TEXT_HEADER["ru"])
        return header + "\n\n" + "\n".join(lines) + "\n"

    # Restoration --------------------------------------------------------------

    def history(self) -> list[dict]:
        self.enforce_retention()
        now = int(self._clock())
        result = []
        for record_id, created, expires, payload, state in self._history.list():
            policy = payload.get("policy") or ["", 0, ""]
            active = state == "active" and expires > now and not payload.get("unavailable")
            result.append({
                "id": record_id, "created": created, "expires": expires, "name": payload.get("name", ""),
                "format": payload.get("format", ""), "count": len(payload.get("labels", {})),
                "active": active, "state": "active" if active else state if state != "active" else "expired",
                "policy": policy[0], "policy_version": policy[1], "profile": policy[2],
            })
        return result

    def restore_allowed(self) -> bool:
        """Restoration rights of this Windows account under the organization policy (D-36)."""
        policy = self._active.policy
        if policy is None or policy.restore_mode == "none":
            return False
        return policy.restore_mode == "all" or current_user_in_group(policy.restore_group)

    def _authorize_restore(self) -> OrgPolicy:
        policy = self._require_policy()
        if not self.restore_allowed():
            self._log("restore", "denied", code="RESTORE_FORBIDDEN", policy=policy)
            raise ProtectionError("RESTORE_FORBIDDEN")
        return policy

    def _active_record(self, record_id: str | None) -> dict:
        record = self._history.get(record_id) if type(record_id) is str and record_id else None
        if record is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        state = self._history.state(record_id)
        if state != "active" or record["expires"] <= int(self._clock()):
            self.enforce_retention()
            raise ProtectionError("AUTH_SCOPE_INVALID")
        return record

    def _end(self, record_id: str) -> bool:
        """Tombstone the scope of an active record; False when the record has already ended."""
        state = self._history.state(record_id)
        if state is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        if state != "active":
            return False  # Its scope is gone, so an unreadable record needs no scope either.
        record = self._history.get(record_id)
        if record is None:
            raise ProtectionError("RESTORE_NOT_FOUND")
        self._drop(Scope(*record["scope"]), record["epoch"])
        return True

    def forget(self, record_id: str) -> None:
        # SR-14: the record disappears only after its scope is tombstoned.
        self._end(record_id)
        self._history.remove(record_id)
        self._log("delete")

    def revoke(self, record_id: str) -> None:
        """End restoration for a record now; the record stays listed as revoked until deleted."""
        if self._end(record_id) and self._history.set_state(record_id, "revoked"):
            self._log("revoke")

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
        with self._vault_lock:
            try:
                joined = self._vault.restore_fragments(scope, context, record["projection"], tuple(fragments))
            except VaultError as error:
                raise ProtectionError(error.code) from None
        parts = joined.split(_SEPARATOR)
        if len(parts) != len(known) + 1 or parts[-1]:
            raise ProtectionError("OUTPUT_UNVERIFIED")
        return dict(zip(known, parts[:-1]))

    def _refuse_masked(self, labels: set[str]) -> None:
        """Labels of a copy protected without return never restore, whichever record is chosen."""
        markers = {LABEL.fullmatch(label)["marker"] for label in labels}
        if None not in markers and self._history.masked(markers):
            raise ProtectionError("RESTORE_IRREVERSIBLE")

    def record_for_labels(self, text: str) -> str | None:
        """The one listed record whose marker the labels in this text carry, if there is exactly one.

        A revoked or expired record is returned too, so restoration says that it ended
        (`AUTH_SCOPE_INVALID`) instead of asking the person to choose a document."""
        markers = {match["marker"] for match in LABEL.finditer(text) if match["marker"]} if type(text) is str else set()
        found = self._history.by_marker(markers) if markers else []
        return found[0] if len(found) == 1 else None

    def _bind(self, record: dict, found: set[str], *, exact: bool, confirmed: bool,
              text: set[str] | None = None) -> dict[str, str]:
        """Map labels in a text or file to this record's labels, refusing labels of another document.

        A label restores only when it carries the record's marker, or when the protected file is
        byte-identical to the released one (`exact`). Unmarked labels (records before 1.20, or a
        marker removed by editing) restore only after the person confirmed the chosen record.
        """
        marker = record.get("marker") or None
        own = record["labels"]
        literals = set(record.get("literals", ()))
        bound: dict[str, str] = {}
        unmarked: dict[str, str] = {}
        for label in found:
            match = LABEL.fullmatch(label)
            variant = f".{match['variant']}" if match["variant"] else ""
            key = label if marker is None or match["marker"] else f"[{match['tag']}-{match['number']}{variant}#{marker}]"
            if key not in own:
                continue
            elif marker is not None and match["marker"] == marker:
                bound[label] = key
            elif marker is not None and exact:
                # The released copy marks every label it wrote; an unmarked one there is the
                # document's own text («Подпись: [ИМЯ-1]») and stays as it is.
                if text is not None:
                    text.add(label)
            elif exact:
                bound[label] = key  # A record before markers: the released file itself.
            elif label not in literals:
                unmarked[label] = key
            elif text is not None:
                text.add(label)
        if unmarked and not confirmed:
            raise ProtectionError("RESTORE_RECORD_UNVERIFIED")
        bound.update(unmarked)
        if not bound:
            raise ProtectionError("RESTORE_RECORD_MISMATCH" if found else "RESTORE_NO_LABELS")
        return bound

    def restore_text(self, text: str, record_id: str | None = None, *, confirmed: bool = False) -> tuple[str, int]:
        restored, count, _ = self.restore_text_left(text, record_id, confirmed=confirmed)
        return restored, count

    def restore_text_left(self, text: str, record_id: str | None = None, *,
                          confirmed: bool = False) -> tuple[str, int, int]:
        """`restore_text` with the number of labels left unchanged, not counting the original's own
        label-like text, which was never a label of this record."""
        policy = self._authorize_restore()
        if type(text) is not str or len(text) > MAX_INPUT:
            raise ProtectionError("INPUT_INVALID")
        found = {match[0] for match in LABEL.finditer(text)}
        if not found:
            raise ProtectionError("RESTORE_NO_LABELS")
        with self._audited("restore", None, policy=policy, format="txt"):
            self._refuse_masked(found)
            record_id = record_id or self.record_for_labels(text)
            if record_id is None:
                raise ProtectionError("RESTORE_RECORD_REQUIRED")
            record = self._active_record(record_id)
            own_text: set[str] = set()
            bound = self._bind(record, found, exact=False, confirmed=confirmed, text=own_text)
            values = self._values(record, set(bound.values()))
        restored = LABEL.sub(lambda match: values.get(bound.get(match[0], ""), match[0]), text)
        count = sum(1 for match in LABEL.finditer(text) if bound.get(match[0]) in values)
        # Restoration is accountable: no value is shown unless its entry is written (D-37).
        self._log("restore", strict=True, policy=policy, format="txt", counts={"LABELS": count})
        left = sum(1 for match in LABEL.finditer(text) if bound.get(match[0]) not in values and match[0] not in own_text)
        return restored, count, left

    def restore(self, name: str, blob: bytes, *, record_id: str | None = None,
                progress: Progress | None = None, language: str = "ru", confirmed: bool = False) -> Output:
        policy = self._authorize_restore()
        name = writable_name(name)
        with self._audited("restore", progress, policy=policy, format=_format_code(name)) as step:
            output = self._restore(name, blob, record_id, step, language, confirmed)
        self._log("restore", strict=True, policy=policy, format=_format_code(name), verified=True,
                  counts={"LABELS": output.summary["restored"]})
        return output

    def _restore_source(self, blob: bytes, format: DocumentFormat, record: dict | None) -> tuple[DocumentIR, dict]:
        options = record.get("options", {}) if record is not None else {}
        try:
            document = ingest_document(blob, format, sandbox=self._sandbox, **options)
        except IngestionError as error:
            # Without a record the reading options of a table are unknown: ask for the record.
            raise ProtectionError("RESTORE_NOT_FOUND" if record is None else error.code.value) from None
        if not document.complete:
            raise ProtectionError("COVERAGE_INCOMPLETE")
        return document, options

    def _restore(self, name: str, blob: bytes, record_id: str | None, progress: Progress, language: str,
                 confirmed: bool = False) -> Output:
        format = detect_format(name, blob)
        if format is DocumentFormat.PDF:
            raise ProtectionError("RESTORE_PDF")
        released = self.find_record(blob)
        record_id = record_id or released
        record = self._active_record(record_id) if record_id else None
        progress("Открываем документ в защищённой среде", 0.1)
        document, options = self._restore_source(blob, format, record)
        found = {match[0] for element in document.elements for match in LABEL.finditer(element.segment.text)
                 if element.locator.path[-1] != _CACHE}
        if not found:
            raise ProtectionError("RESTORE_NO_LABELS")
        self._refuse_masked(found)
        if record is None:
            # An edited copy: the record is the one whose marker its labels carry.
            record_id = self.record_for_labels(" ".join(sorted(found)))
            if record_id is None:
                raise ProtectionError("RESTORE_NOT_FOUND")
            record = self._active_record(record_id)
            if record.get("options", {}) != options:
                document, options = self._restore_source(blob, format, record)
        if record.get("format") and record["format"] != format.value:
            raise ProtectionError("RESTORE_RECORD_MISMATCH")
        progress("Восстанавливаем значения", 0.3)
        own_text: set[str] = set()
        bound = self._bind(record, found, exact=released == record_id, confirmed=confirmed, text=own_text)
        restored = self._values(record, set(bound.values()))
        values = {label: restored[key] for label, key in bound.items() if key in restored}
        edits, expected = {}, {}
        restored_count = 0
        for element in document.elements:
            text, path = element.segment.text, element.locator.path
            if path[-1] == _CACHE:
                # A result Excel stored after the protected copy was opened is recalculated as well.
                if text:
                    edits[path] = ((0, len(text), ""),)
                else:
                    expected[path] = text
                continue
            spans = []
            for match in LABEL.finditer(text):
                if match[0] in values:
                    spans.extend(_restore_edits(match.start(), match.end(), values[match[0]]))
                    restored_count += 1
            expected[path] = LABEL.sub(lambda match: values.get(match[0], match[0]), text)
            if spans:
                edits[path] = tuple(spans)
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
        summary = {"restored": restored_count,
                   "missing": len(found - values.keys() - own_text)}
        return Output(_output_name(format, language, restored=True), _MEDIA[format], content, summary, record_id)


def _restore_edits(start: int, end: int, value: str):
    """Partition one label into nonempty adjacent ranges within the worker's edit limit."""
    if len(value) > (end - start) * MAX_REPLACEMENT:
        raise ProtectionError("RESOURCE_LIMIT")
    offset = 0
    while len(value) - offset > MAX_REPLACEMENT:
        yield start, start + 1, value[offset:offset + MAX_REPLACEMENT]
        start += 1
        offset += MAX_REPLACEMENT
    yield start, end, value[offset:]


class _Labels:
    """Allocate readable labels: [ИМЯ-1] for an entity, [ИМЯ-1.2] for its second spelling.

    Numbers follow the document order per tag. The same spelling always gets the same label, and two
    spellings never share one, so each label restores exactly the text it replaced.
    """

    def __init__(self, suffix: str, entities: dict[tuple[str, str], int] | None = None) -> None:
        self._suffix = suffix
        self._entities = entities or {}
        self._counters: dict[str, int] = {}
        self._numbers: dict[object, int] = {}
        self._variants: dict[object, dict[str, int]] = {}
        self._by_key: dict[tuple[str, str], str] = {}

    def new(self, entity_type: str) -> str:
        tag = describe(entity_type).tag
        self._counters[tag] = self._counters.get(tag, 0) + 1
        return f"[{tag}-{self._counters[tag]}{self._suffix}]"

    def get(self, entity_type: str, value: str) -> str:
        key = (entity_type, value)
        label = self._by_key.get(key)
        if label is not None:
            return label
        tag = describe(entity_type).tag
        entity = (tag, self._entities[key]) if key in self._entities else key
        if entity not in self._numbers:
            self._counters[tag] = self._counters.get(tag, 0) + 1
            self._numbers[entity] = self._counters[tag]
            self._variants[entity] = {}
        spellings = self._variants[entity]
        spellings[value] = len(spellings) + 1
        variant = f".{spellings[value]}" if spellings[value] > 1 else ""
        label = self._by_key[key] = f"[{tag}-{self._numbers[entity]}{variant}{self._suffix}]"
        return label


def _entities(document: DocumentIR, reviewed: DocumentAnalysis) -> dict[tuple[str, str], int]:
    """Entity groups of the protected values of one document, in document order (`linking.link`)."""
    return link([(span.finding.entity_type, element.segment.text[span.finding.start:span.finding.end])
                 for element, (path, decision) in zip(document.elements, reviewed.decisions, strict=True)
                 if path[-1] != _CACHE for span in decision.spans if span.action is not Action.ALLOW])


def _mirrors(session: Session) -> tuple[dict[str, list], dict[str, list]]:
    """Excel shared-string entries that some worksheet cell displays, by text, and those cells."""
    if session.mirrors is None:
        shared: dict[str, list] = {}
        cells: dict[str, list] = {}
        if session.format is DocumentFormat.XLSX:
            for element in session.document.elements:
                path = element.locator.path
                if len(path) == 2 and path[-1].startswith("string."):
                    shared.setdefault(element.segment.text, []).append(path)
                elif path[0] == "workbook" and path[-1].startswith("cell.") and element.kind is ValueKind.TEXT:
                    cells.setdefault(element.segment.text, []).append(path)
            shared = {text: paths for text, paths in shared.items() if text in cells}
            cells = {text: cells[text] for text in shared}
        session.mirrors = {"shared": shared, "cells": cells}
    return session.mirrors["shared"], session.mirrors["cells"]


def _positions(text: str, value: str) -> list[int]:
    """Start offsets of the non-overlapping exact occurrences of `value` in `text`."""
    found, position = [], text.find(value)
    while position >= 0 and value:
        found.append(position)
        position = text.find(value, position + len(value))
    return found


class _Ranges:
    """The (item, start, end) ranges of one element, ordered by start with the farthest end so far, so a
    query visits only the ranges near it."""

    def __init__(self, entries) -> None:
        self._entries = entries
        self._order = sorted(range(len(entries)), key=lambda index: entries[index][1])
        self._starts = [entries[index][1] for index in self._order]
        self._reach = list(accumulate((entries[index][2] for index in self._order), max))

    def touching(self, start: int, end: int) -> list:
        """Ranges that overlap [start, end), in the order they were given."""
        found, position = [], bisect_left(self._starts, end)
        while position and self._reach[position - 1] > start:
            position -= 1
            if self._entries[self._order[position]][2] > start:
                found.append(self._order[position])
        return [self._entries[index] for index in sorted(found)]


def _replaced(items) -> set[tuple[str, tuple[str, ...], int, int]]:
    """Occurrences (item id, path, start, end) replaced by the manual edits among `items`."""
    return {entry for item in items if item.manual for entry in item.replaces}


def _column_hints(document: DocumentIR, items: dict[str, Item]) -> None:
    """Suggest whole cells under a recognised header (ФИО, Телефон, ИИН…) for review.

    A header from an untrusted file never changes the policy by itself; the suggestion
    becomes protection only through the person's review, like a manual mark.
    """
    from .detection import DetectionContext
    from .detection_context import context_entities
    from .detection_ner import is_structured_stopword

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
        if is_structured_stopword(value, start, end):
            continue  # «Итого», "Total": a row label in a name column is not a name (PG-QA-10).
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
            # Expand each shared value/span only once, in first-seen order. A column
            # can reference the same shared string in every row.
            original = set(item.occurrences)
            groups = dict.fromkeys((texts[path], start, end) for path, start, end in item.occurrences)
            for value, start, end in groups:
                item.occurrences.extend((other, start, end) for other in same.get(value, ())
                                        if (other, start, end) not in original)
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
            pairs.append({"where": _where(path, session.format, element),
                          "place": _place(path, session.format, element), "before": before,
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


def _without_spans(text: str, spans: tuple[tuple[int, int, str], ...]) -> str:
    """Return `text` with all edited `(start, end, _)` ranges removed."""
    parts, cursor = [], 0
    for start, end, _ in spans:
        parts.append(text[cursor:start])
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _likely_delimiter(blob: bytes, encoding: str | None) -> str:
    try:
        head = blob[:65536].decode(encoding or "utf-8", errors="ignore").splitlines()[0]
    except IndexError:
        return ","
    return max((",", ";", "\t", "|"), key=head.count)


def _write_options(options: dict) -> dict:
    return {key: value for key, value in options.items() if key in ("encoding", "delimiter", "first_row_header")}


_PROTECTED = {"ru": " (защищено)", "kk": " (қорғалған)", "en": " (protected)"}
_RESTORED = {"ru": " (восстановлено)", "kk": " (қалпына келтірілген)", "en": " (restored)"}


def _output_name(format: DocumentFormat, language: str, *, restored: bool = False) -> str:
    """Only the verified format and localized operation cross the filename boundary."""
    markers = _RESTORED if restored else _PROTECTED
    suffix = next(ext for ext, kind in _EXTENSIONS.items() if kind == format)
    return f"PG-{uuid4().hex}{markers.get(language, markers['ru'])}{suffix}"


def _place(path: tuple[str, ...], format: DocumentFormat, element) -> list:
    """A location the window can name in any language: [kind, number…], or [] when it says nothing."""
    numbers = {part.split(".", 1)[0]: part.split(".", 1)[1] for part in path if "." in part}
    if format is DocumentFormat.PDF and "page" in numbers:
        return ["page", numbers["page"]]
    if format is DocumentFormat.PPTX:
        if "slide" in numbers:
            slide = numbers["slide"]
            return (["notes", slide] if "notes" in path else
                    ["slide_comment", slide] if "comments" in numbers else ["slide", slide])
        if any(part.split(".", 1)[0] in ("slide_master", "slide_layout", "notes_master", "handout_master")
               for part in path):
            return ["master"]
    if "row" in numbers and "cell" in numbers:
        return ["cell", numbers["row"], numbers["cell"]]
    if format is DocumentFormat.TEXT and "paragraph" in numbers:
        return ["line", numbers["paragraph"]]
    if element.element_type is ElementType.COMMENT:
        return ["comment"]
    if element.element_type is ElementType.METADATA:
        return ["properties"]
    return []


_PLACES = {
    "page": "Страница {0}", "notes": "Заметки к слайду {0}", "slide_comment": "Примечание к слайду {0}",
    "slide": "Слайд {0}", "master": "Образец слайдов", "cell": "Строка {0}, столбец {1}", "line": "Строка {0}",
    "comment": "Примечание", "properties": "Свойства документа",
}


def _where(path: tuple[str, ...], format: DocumentFormat, element) -> str:
    """A short Russian location such as «Страница 2» or «Строка 5, столбец 3» (developer API)."""
    place = _place(path, format, element)
    return _PLACES[place[0]].format(*place[1:]) if place else ""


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
