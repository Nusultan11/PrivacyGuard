"""Loopback-only HTTP server for the PrivacyGuard window.

Security properties:
- binds 127.0.0.1 on a random port and accepts only that Host;
- every API call carries a per-launch 256-bit token in a header, never in a URL
  the server sees (the window reads it from the URL fragment);
- cross-origin requests are rejected; responses are never cached;
- logs contain no paths, names or document content;
- documents and results live only in memory and expire;
- the window writes its settings (theme, language, profile) and, for an administrator, the sealed
  policy draft and an applied personal policy; never document data.
"""

import hmac
import json
import mimetypes
import os
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote
from uuid import uuid4

from .. import __version__
from ..audit import AuditError, Query
from ..categories import CATEGORIES, REVIEW_ONLY, localized, rule_hint
from ..document_ir import MAX_INPUT
from ..messages import LANGUAGES, describe_issue, explain
from ..protection import Item, Output, ProtectionError, Session, Workspace, detect_format
from . import enterprise


_STATIC = {"/": "index.html", "/app.js": "app.js", "/i18n.js": "i18n.js", "/app.css": "app.css",
           "/favicon.svg": "favicon.svg"}
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
        "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
_DOWNLOAD_SECONDS = 15 * 60
# A finished job whose result the window never fetched is dropped after this time.
_JOB_SECONDS = 15 * 60
_IDLE_SECONDS = 90
_MAX_JOBS = 8
_MAX_DOWNLOADS = 8
_MAX_CONNECTIONS = 16
_CONNECTION_SECONDS = 30
_RESOURCE_ID_LENGTH = 64
_THEMES = ("system", "light", "dark")
_SETTINGS_BYTES = 4096


class _Cancelled(Exception):
    """Raised from a progress callback after the person cancelled the job."""


def _identifier(value: object) -> bool:
    return type(value) is str and 0 < len(value) <= _RESOURCE_ID_LENGTH and value.isascii() and value.isalnum()


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _error(code: str, details: tuple[str, ...] = (), language: str = "ru") -> dict:
    texts = {}
    for each in LANGUAGES:
        explanation = explain(code, each)
        texts[each] = {"title": explanation.title, "detail": explanation.detail, "action": explanation.action,
                       "items": [describe_issue(item, each) for item in details]}
    # Every language at once, so a shown error follows a language switch (PG-QA-14).
    return {"code": code, **texts[language if language in texts else "ru"], "languages": texts}


# Progress texts come from Workspace in Russian; the window shows them in its own language.
_STAGES = {
    "Открываем документ в защищённой среде": "open", "Ищем конфиденциальные данные": "detect",
    "Применяем выбранную защиту": "apply", "Сохраняем ключи восстановления": "keys",
    "Записываем защищённый документ": "write", "Записываем документ": "write", "Проверяем результат": "verify",
    "Восстанавливаем значения": "restore", "Готово": "done", "Подготовка": "prepare",
}


def _default_language() -> str:
    """Kazakh or English when Windows itself speaks it; Russian otherwise."""
    if os.name != "nt":
        return "ru"
    try:
        import ctypes

        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
    except (AttributeError, OSError):
        return "ru"
    return {0x3F: "kk", 0x09: "en"}.get(primary, "ru")


@dataclass
class _Job:
    stage: str = "Подготовка"
    progress: float = 0.0
    state: str = "running"
    result: dict | None = field(default=None, repr=False)
    error: dict | None = None
    finished: float = 0.0
    discard: object = field(default=None, repr=False)
    """Releases what a finished result holds (an open session) when nobody will fetch it."""
    cancelled: bool = False


@dataclass
class _Download:
    output: Output = field(repr=False)
    created: float


def _load_settings(path: Path | None) -> dict:
    """Read the window settings; anything unreadable or unknown falls back to the default."""
    settings = {"theme": "system", "language": _default_language(), "profile": None}
    if path is None:
        return settings
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _SETTINGS_BYTES else None
    except (OSError, ValueError):
        return settings
    if type(data) is dict and data.get("theme") in _THEMES:
        settings["theme"] = data["theme"]
    if type(data) is dict and data.get("language") in LANGUAGES:
        settings["language"] = data["language"]
    if type(data) is dict and _identifier_or_none(data.get("profile")):
        settings["profile"] = data["profile"]
    return settings


def _identifier_or_none(value: object) -> bool:
    return value is None or (type(value) is str and 0 < len(value) <= 32 and value.isascii()
                             and all(char.isalnum() or char == "_" for char in value))


class AppState:
    def __init__(self, workspace: Workspace | None, sandbox_label: str, startup_error: str | None = None,
                 settings_path: Path | None = None, *, home: Path | None = None, draft_sealer=None) -> None:
        self.workspace = workspace
        self.sandbox_label = sandbox_label
        self.startup_error = startup_error
        self.settings_path = settings_path
        self.settings = _load_settings(settings_path)
        self.home = Path(home) if home is not None else getattr(workspace, "_home", None)
        self.batches = None if workspace is None else enterprise.BatchManager(workspace, self.error)
        self.intake = enterprise.Intake()
        self.draft = None
        if self.home is not None and (draft_sealer is not None or os.name == "nt"):
            if draft_sealer is None:
                from ..vault_keys import dpapi_sealer

                draft_sealer = dpapi_sealer(b"PrivacyGuard policy draft v1")
            seal, unseal = draft_sealer
            self.draft = enterprise.DraftStore(self.home / "organization" / "draft.sealed", seal, unseal)
        self.token = secrets.token_urlsafe(32)
        self.jobs: dict[str, _Job] = {}
        # A review opened from a batch item replaces that item's result; any other review stands
        # alone, whatever batch the window showed before (BUG-021).
        self.review_targets: dict[str, tuple[str, str]] = {}
        self.downloads: dict[str, _Download] = {}
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="privacyguard-job")
        self.last_ping = time.monotonic()
        self.pinged = False
        self.accepting = True

    @property
    def language(self) -> str:
        return self.settings.get("language", "ru")

    def error(self, code: str, details: tuple = ()) -> dict:
        return _error(code, details, self.language)

    def expire(self) -> None:
        """Drop expired content even when the window makes no requests."""
        if self.workspace is not None:
            self.workspace.expire_sessions()
        if self.batches is not None:
            self.batches.expire()
        self.intake.expire()
        with self.lock:
            self._expire_results()

    def _expire_results(self) -> None:
        now = time.monotonic()
        for key in [key for key, item in self.downloads.items() if now - item.created >= _DOWNLOAD_SECONDS]:
            del self.downloads[key]
        for key in [key for key, job in self.jobs.items()
                    if job.state != "running" and now - job.finished >= _JOB_SECONDS]:
            del self.jobs[key]

    def download(self, download_id: str) -> Output | None:
        with self.lock:
            self._expire_results()
            item = self.downloads.get(download_id)
        return None if item is None else item.output

    def save_settings(self, changes: dict) -> dict:
        """Persist the window settings atomically next to the user's data (no document content)."""
        with self.lock:
            settings = {**self.settings, **changes}
            if self.settings_path is not None:
                temporary = self.settings_path.with_name(self.settings_path.name + ".tmp")
                try:
                    self.settings_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary.write_text(json.dumps(settings), encoding="utf-8", newline="\n")
                    os.replace(temporary, self.settings_path)
                except OSError:
                    raise ProtectionError("SETTINGS_UNAVAILABLE") from None
            self.settings = settings
            return dict(settings)

    def submit(self, work, *, discard=None) -> str:
        """Run `work(progress)` on a job thread. With `discard` the job can be cancelled."""
        job_id = uuid4().hex
        job = _Job(discard=discard)

        def progress(stage: str, value: float) -> None:
            with self.lock:
                if job.cancelled:
                    raise _Cancelled
                job.stage, job.progress = stage, max(job.progress, min(1.0, value))

        def run() -> None:
            result = error_body = None
            try:
                result = work(progress)
            except _Cancelled:
                error_body = self.error("JOB_NOT_FOUND")
            except ProtectionError as error:
                error_body = self.error(error.code, error.details)
            except Exception:
                error_body = self.error("INTERNAL")
            with self.lock:
                job.result, job.error, job.finished = result, error_body, time.monotonic()
                job.state = "failed" if error_body is not None else "done"
                abandoned = job.cancelled
                if abandoned:
                    self.jobs.pop(job_id, None)
            if abandoned and result is not None:
                discard(result)

        with self.lock:
            self._expire_results()
            if not self.accepting or len(self.jobs) >= _MAX_JOBS:
                raise ProtectionError("APP_BUSY")
            self.jobs[job_id] = job
            try:
                self.executor.submit(run)
            except RuntimeError:
                del self.jobs[job_id]
                raise ProtectionError("APP_BUSY") from None
        return job_id

    def cancel(self, job_id: str) -> None:
        """Stop waiting for a cancellable job; its result, if any, is released, never shown."""
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ProtectionError("JOB_NOT_FOUND")
            if job.discard is None:
                raise ProtectionError("INPUT_INVALID")
            job.cancelled = True
            finished = job.state != "running"
            if finished:
                del self.jobs[job_id]
        if finished and job.result is not None:
            job.discard(job.result)

    def add_intake(self, mode: object, paths: object) -> dict:
        """Queue files or folders for the window: one file opens for review, several form a batch."""
        if mode not in ("protect", "inspect", "restore") or type(paths) is not list or not 0 < len(paths) <= 64 or any(
                type(path) is not str or not 0 < len(path) <= 4096 for path in paths):
            raise ProtectionError("INPUT_INVALID")
        if self.batches is None:
            raise ProtectionError(self.startup_error or "SANDBOX_UNAVAILABLE")
        found, other, skipped = enterprise.collect_paths(paths)
        if not found:
            # Gone since Explorer handed it over (moved, deleted, a disconnected drive): not its type (QA-1.22).
            raise ProtectionError("FILE_TYPE_UNSUPPORTED" if any(Path(path).exists() for path in paths)
                                  else "FILE_UNREADABLE")
        now = time.monotonic()
        if len(found) == 1 and len(paths) == 1 and Path(paths[0]).is_file() and mode != "inspect":
            name, _, path = found[0]
            self.intake.put(enterprise.IntakeEntry(uuid4().hex, "restore" if mode == "restore" else "single",
                                                   name, now, enterprise.read_file(path), mode=mode))
        else:
            if mode == "restore":
                raise ProtectionError("INPUT_INVALID")
            batch = self.batches.create(mode, True, self.settings.get("profile"), self.language)
            for name, relative, path in found:
                try:
                    self.batches.add(batch.batch_id, name, relative, enterprise.read_file(path))
                except ProtectionError as error:
                    if error.code == "BATCH_LIMIT":
                        raise
                    self.batches.reject(batch.batch_id, name, relative, self.error(error.code))
            # Files of other types stay in the list and the report with their reason (PG-QA-18).
            for name, relative in other:
                try:
                    self.batches.reject(batch.batch_id, name, relative, self.error(_unsupported(name)))
                except ProtectionError:
                    break  # The list is full; the count of skipped files still reaches the window.
            label = Path(paths[0]).name if len(paths) == 1 else str(len(found))
            self.intake.put(enterprise.IntakeEntry(uuid4().hex, "batch", label, now, batch=batch.batch_id,
                                                   mode=mode, skipped=skipped))
        return {"ok": True, "files": len(found), "skipped": skipped}

    def keep(self, output: Output) -> dict:
        download_id = uuid4().hex
        with self.lock:
            self._expire_results()
            if len(self.downloads) >= _MAX_DOWNLOADS:
                del self.downloads[next(iter(self.downloads))]
            self.downloads[download_id] = _Download(output, time.monotonic())
        return {"download": download_id, "name": output.name, "size": len(output.content),
                "summary": output.summary, "record": output.record_id}


_CATEGORY_ORDER = {category: index for index, category in enumerate(CATEGORIES)}


def _reason(item: Item) -> str:
    """Why an item was found, as a key the window explains in plain words (never a rule name)."""
    rule = item.rule
    if item.source in ("column", "manual"):
        return item.source
    if rule.startswith("corp.dict."):
        return "dictionary"
    if rule.startswith("corp.pattern."):
        return "pattern"
    if rule.startswith("ner."):
        return "model"
    if rule.startswith("doc.repeat"):
        return "repeat"
    if rule.startswith(("context.", "field.")) or ".label" in rule:
        return "label"
    if rule.startswith("prose."):
        return "grammar"
    return "checksum" if item.confidence == "high" else "format"


def _session_view(session: Session, items: tuple[Item, ...], language: str = "ru") -> dict:
    items = sorted(items, key=lambda item: (_CATEGORY_ORDER.get(item.entity_type, 99),
                                            item.occurrences[0] if item.occurrences else ()))
    profile = session.profile
    return {
        "session": session.session_id, "name": session.name, "format": session.format.value,
        "complete": session.complete, "issues": [describe_issue(code, language) for code in session.issues],
        "notes": list(session.notes),
        "items": [{"id": item.item_id, "category": item.entity_type, "label": localized(item.entity_type, language)[0],
                   "value": item.value, "count": len(item.occurrences), "confidence": item.confidence,
                   "locked": item.locked, "mandatory": item.locked and not CATEGORIES.get(
                       item.entity_type, CATEGORIES["SENSITIVE_OTHER"]).locked,
                   "manual": item.manual, "source": item.source, "default_keep": item.default_keep,
                   "reason": _reason(item), "hint": rule_hint(item.rule, language) or (
                       item.hint if language == "ru" else "")} for item in items],
        "reversible_available": (session.complete and session.format.value != "pdf"
                                 and (profile is None or profile.reversible)),
        "reversible_policy": profile is None or profile.reversible,
        "profile": None if profile is None else {"id": profile.profile_id, "name": profile.name(language),
                                                 "retention_days": profile.retention_days},
    }


def _organization_view(state: "AppState") -> dict:
    language = state.language
    workspace = state.workspace
    active = workspace.policy if workspace is not None else None
    policy = active.policy if active is not None else None
    view = {"error": None if active is None or active.error is None else state.error(active.error),
            "managed": bool(active and active.managed_path), "local_allowed": bool(active and active.local_allowed)}
    if policy is None:
        return view
    selected = policy.profile(state.settings.get("profile"))
    view.update({
        "source": policy.source, "id": policy.policy_id, "name": policy.name, "version": policy.version,
        "digest": policy.digest[:16], "allow_choice": policy.allow_profile_choice, "selected": selected.profile_id,
        "dictionary_entries": policy.dictionary_entries, "patterns": policy.pattern_count,
        "audit_days": policy.audit_days,
        "restore": {"mode": policy.restore_mode, "group": policy.restore_group_name or policy.restore_group,
                    "allowed": workspace.restore_allowed()},
        "profiles": [{"id": profile.profile_id, "name": profile.name(language), "reversible": profile.reversible,
                      "retention_days": profile.retention_days, "mandatory": sorted(profile.mandatory),
                      "optional": sorted(profile.optional)}
                     for profile in policy.profiles.values()
                     if policy.allow_profile_choice or profile.profile_id == policy.default_profile],
    })
    return view


class _Handler(BaseHTTPRequestHandler):
    server_version = "PrivacyGuard"
    sys_version = ""
    state: AppState
    port: int

    def log_message(self, format, *args) -> None:  # noqa: A002
        """No request log: paths can carry identifiers and the console is not private."""

    # Infrastructure -------------------------------------------------------------

    def _headers(self, status: int, content_type: str, length: int, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _CSP)
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _json(self, status: int, body: object) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def _fail(self, status: int, code: str) -> None:
        self._json(status, {"error": self.state.error(code)})

    def send_error(self, code, message=None, explain=None) -> None:
        self.close_connection = True
        self._fail(code, "INPUT_INVALID")

    def _host_ok(self) -> bool:
        allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        hosts = self.headers.get_all("Host", [])
        if self.headers.defects or len(hosts) != 1 or hosts[0] not in allowed:
            return False
        origins = self.headers.get_all("Origin", [])
        return origins in ([], [f"http://{hosts[0]}"])

    def _authorized(self) -> bool:
        tokens = self.headers.get_all("X-PrivacyGuard-Token", [])
        return len(tokens) == 1 and hmac.compare_digest(tokens[0].encode(), self.state.token.encode())

    def _body_length(self) -> int:
        if "Transfer-Encoding" in self.headers:
            raise ProtectionError("INPUT_INVALID")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            return 0
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal() or len(lengths[0]) > 9:
            raise ProtectionError("INPUT_INVALID")
        return int(lengths[0])

    def _body(self, limit: int) -> bytes:
        if self.body_length > limit:
            raise ProtectionError("RESOURCE_LIMIT")
        raw = self.rfile.read(self.body_length)
        if len(raw) != self.body_length:
            raise ProtectionError("INPUT_INVALID")
        return raw

    def _json_body(self, *fields: str, code: str = "INPUT_INVALID", limit: int = MAX_INPUT * 2) -> dict:
        try:
            value = json.loads(self._body(limit).decode("utf-8"), object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError):
            raise ProtectionError(code) from None
        if type(value) is not dict or value.keys() - fields:
            raise ProtectionError(code)
        return value

    def _preview_offset(self, query: str) -> int:
        try:
            pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
        except ValueError:
            raise ProtectionError("REVIEW_INVALID") from None
        if not pairs:
            return 0
        key, value = pairs[0]
        if key != "offset" or not value.isascii() or not value.isdecimal() or len(value) > 7:
            raise ProtectionError("REVIEW_INVALID")
        return int(value)

    # Routing --------------------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            self._fail(403, "FORBIDDEN")
            return
        path = self.path.split("?", 1)[0]
        if path in _STATIC:
            self._static(_STATIC[path])
            return
        if not path.startswith("/api/") or not self._authorized():
            self._fail(404 if not path.startswith("/api/") else 401, "FORBIDDEN")
            return
        self._api("GET", path)

    def _mutation(self, method: str) -> None:
        if not self._host_ok() or not self._authorized():
            self._fail(403, "FORBIDDEN")
            return
        if self.headers.get_all("Sec-Fetch-Site", []) not in ([], ["same-origin"]):
            self._fail(403, "FORBIDDEN")
            return
        path = self.path.partition("?")[0]
        if not path.startswith("/api/"):
            self._fail(404, "NOT_FOUND")
            return
        self._api(method, path)

    def do_POST(self) -> None:  # noqa: N802
        self._mutation("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._mutation("DELETE")

    def _static(self, name: str) -> None:
        data = resources.files("privacyguard.app").joinpath("static", name).read_bytes()
        if name == "index.html":
            # The saved theme is applied before the first paint, so a dark window never flashes light.
            with self.state.lock:
                theme, language = self.state.settings["theme"], self.state.settings.get("language", "ru")
            data = data.replace(b'<html lang="ru" data-theme="system">',
                                f'<html lang="{language}" data-theme="{theme}">'.encode(), 1)
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/javascript", "image/svg+xml"):
            kind += "; charset=utf-8"
        self._headers(200, kind, len(data))
        self.wfile.write(data)

    def _query(self, query: str, allowed: tuple[str, ...]) -> dict:
        try:
            pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=bool(query),
                              max_num_fields=len(allowed))
        except ValueError:
            raise ProtectionError("INPUT_INVALID") from None
        fields = dict(pairs)
        if len(fields) != len(pairs) or fields.keys() - set(allowed) or any(
                not value.isascii() or len(value) > 16 for value in fields.values()):
            raise ProtectionError("INPUT_INVALID")
        return fields

    def _audit_query(self, fields: dict) -> Query:
        def number(name: str) -> int | None:
            value = fields.get(name)
            if value is None or value == "":
                return None
            if not value.isdecimal() or len(value) > 11:
                raise ProtectionError("INPUT_INVALID")
            return int(value)

        event, outcome = fields.get("event") or None, fields.get("outcome") or None
        return Query(number("from"), number("to"), event, outcome)

    def _api(self, method: str, path: str) -> None:
        state = self.state
        route = (method, *path.removeprefix("/api/").split("/"))
        query = self.path.partition("?")[2]
        try:
            self.body_length = self._body_length()
            if method != "POST":
                self._require_empty_body()
            if query and not (route[:2] == ("GET", "sessions") and route[-1] == "preview") and route[:2] != (
                    "GET", "audit"):
                raise ProtectionError("INPUT_INVALID")
            with state.lock:
                if not state.accepting:
                    raise ProtectionError("APP_BUSY")
                state.last_ping = time.monotonic()
                state.pinged = True
            workspace = state.workspace
            language = state.language
            match route:
                case ("GET", "status"):
                    self._json(200, self._status())
                case ("POST", "ping"):
                    self._ping()
                case ("GET", "categories"):
                    self._json(200, [{"id": item.entity_type, "label": localized(item.entity_type, language)[0],
                                      "description": localized(item.entity_type, language)[1], "locked": item.locked,
                                      "tag": item.tag, "selectable": item.entity_type not in REVIEW_ONLY}
                                     for item in CATEGORIES.values()])
                case ("GET", "settings"):
                    with state.lock:
                        self._json(200, dict(state.settings))
                case ("POST", "settings"):
                    self._settings()
                case ("POST", "jobs", job_id, "cancel") if _identifier(job_id):
                    self._require_empty_body()
                    state.cancel(job_id)
                    self._json(200, {"ok": True})
                case ("GET", "organization"):
                    self._json(200, _organization_view(state))
                case _ if workspace is None:
                    self._fail(503, state.startup_error or "SANDBOX_UNAVAILABLE")
                case ("POST", "analyze"):
                    self._analyze(self._filename(), self._body(MAX_INPUT))
                case ("POST", "analyze-text"):
                    text = self._json_body("text").get("text")
                    if type(text) is not str or not text.strip():
                        raise ProtectionError("INPUT_INVALID")
                    self._analyze(_PASTED.get(language, _PASTED["ru"]), _text_bytes(text))
                case ("GET", "jobs", job_id) if _identifier(job_id):
                    self._job(job_id)
                case ("GET", "sessions", session_id, "preview") if _identifier(session_id):
                    self._json(200, workspace.preview(session_id, offset=self._preview_offset(query)))
                case ("POST", "sessions", session_id, action) if _identifier(session_id):
                    self._session_action(session_id, action)
                case ("POST", "restore"):
                    self._restore()
                case ("POST", "restore-text"):
                    body = self._json_body("record", "text", "confirm")
                    record = body.get("record")
                    confirm = body.get("confirm", False)
                    # No record: the labels' own marker names it (PG-QA-06).
                    if (record is not None and not _identifier(record)) or type(confirm) is not bool:
                        raise ProtectionError("RESTORE_NOT_FOUND")
                    _text_bytes(body.get("text"))
                    text, count, left = workspace.restore_text_left(body["text"], record, confirmed=confirm)
                    self._json(200, {"text": text, "count": count, "left": left})
                case ("GET", "history"):
                    self._json(200, {"records": workspace.history(), "restore_allowed": workspace.restore_allowed()})
                case ("DELETE", "history", record_id) if _identifier(record_id):
                    workspace.forget(record_id)
                    self._json(200, {"ok": True})
                case ("POST", "history", record_id, "revoke") if _identifier(record_id):
                    self._require_empty_body()
                    workspace.revoke(record_id)
                    self._json(200, {"ok": True})
                case ("GET", "downloads", download_id) if _identifier(download_id):
                    self._download(download_id)
                case ("POST", "selfcheck"):
                    from ..doctor import localized_checks, run_checks

                    self._require_empty_body()

                    def selfcheck(progress) -> dict:
                        checks = localized_checks(run_checks(workspace, language=None))
                        # Every language at once: a language switch re-renders the results (PG-QA-14).
                        return {"checks": checks[language], "languages": checks}

                    self._json(202, {"job": state.submit(selfcheck)})
                case ("GET", "audit", *rest) if rest in ([], ["report"], ["verify"]):
                    self._audit_get(rest, query)
                case ("POST", "audit", "export"):
                    fields = self._json_body("from", "to", "event", "outcome", limit=1024)
                    if any(value is not None and type(value) is not str for value in fields.values()):
                        raise ProtectionError("INPUT_INVALID")
                    content = self._audit_log().export_csv(self._audit_query(
                        {key: value for key, value in fields.items() if value is not None}))
                    self._json(200, state.keep(Output("PrivacyGuard-audit.csv", "text/csv; charset=utf-8",
                                                      content, {})))
                case ("POST", "batch"):
                    body = self._json_body("mode", "reversible", limit=256)
                    batch = state.batches.create(body.get("mode", "protect"), body.get("reversible", True),
                                                 state.settings.get("profile"), language)
                    self._json(200, batch.view())
                case ("GET", "batch", batch_id) if _identifier(batch_id):
                    self._json(200, state.batches.get(batch_id).view())
                case ("DELETE", "batch", batch_id) if _identifier(batch_id):
                    state.batches.remove(batch_id)
                    self._json(200, {"ok": True})
                case ("POST", "batch", batch_id, action) if _identifier(batch_id):
                    self._batch_action(batch_id, action)
                case ("POST", "batch", batch_id, "items", item_id, action) if (
                        _identifier(batch_id) and _identifier(item_id)):
                    self._batch_item(batch_id, item_id, action)
                case ("GET", "intake"):
                    self._json(200, {"entries": state.intake.pending()})
                case ("POST", "intake"):
                    self._intake_add()
                case ("POST", "intake", intake_id, "open") if _identifier(intake_id):
                    self._require_empty_body()
                    self._intake_open(intake_id)
                case ("GET", "admin"):
                    self._admin_view()
                case ("POST", "admin", action):
                    self._admin_action(action)
                case _:
                    self._fail(404, "NOT_FOUND")
        except ProtectionError as error:
            status = {"APP_BUSY": 503, "RESOURCE_LIMIT": 413, "JOB_NOT_FOUND": 404, "BATCH_NOT_FOUND": 404,
                      "SETTINGS_UNAVAILABLE": 500, "RESTORE_FORBIDDEN": 403, "ORG_POLICY_MANAGED": 403,
                      "BATCH_LIMIT": 413}.get(error.code, 400)
            self._json(status, {"error": state.error(error.code, error.details)})
        except AuditError as error:
            self._json(500 if error.code == "AUDIT_UNAVAILABLE" else 400, {"error": state.error(
                "AUDIT_UNAVAILABLE" if error.code == "AUDIT_UNAVAILABLE" else "INPUT_INVALID")})
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    # Settings and organization ---------------------------------------------------

    def _settings(self) -> None:
        state = self.state
        body = self._json_body("theme", "language", "profile", limit=512)
        changes = {}
        if "theme" in body:
            if body["theme"] not in _THEMES:
                raise ProtectionError("INPUT_INVALID")
            changes["theme"] = body["theme"]
        if "language" in body:
            if body["language"] not in LANGUAGES:
                raise ProtectionError("INPUT_INVALID")
            changes["language"] = body["language"]
        if "profile" in body:
            profile = body["profile"]
            policy = state.workspace.policy.policy if state.workspace is not None else None
            # A person chooses only among profiles the organization lets them choose (D-36).
            if not _identifier_or_none(profile) or policy is None or (
                    profile is not None and (profile not in policy.profiles or (
                        not policy.allow_profile_choice and profile != policy.default_profile))):
                raise ProtectionError("INPUT_INVALID")
            changes["profile"] = profile
        if not changes:
            raise ProtectionError("INPUT_INVALID")
        self._json(200, state.save_settings(changes))

    def _audit_log(self):
        log = self.state.workspace.audit
        if log is None:
            raise ProtectionError("AUDIT_UNAVAILABLE")
        return log

    def _audit_get(self, rest: list[str], query: str) -> None:
        log = self._audit_log()
        if rest == ["verify"]:
            self._json(200, {**log.verify(), "write_failures": self.state.workspace.audit_failures})
            return
        fields = self._query(query, ("from", "to", "event", "outcome", "offset") if not rest else ("from", "to"))
        selection = self._audit_query(fields)
        if rest == ["report"]:
            self._json(200, log.report(selection))
            return
        offset = fields.get("offset", "0")
        if not offset.isdecimal() or len(offset) > 9:
            raise ProtectionError("INPUT_INVALID")
        self._json(200, log.entries(selection, offset=int(offset), limit=100))

    def _require_empty_body(self) -> None:
        if self.body_length:
            raise ProtectionError("INPUT_INVALID")

    def _ping(self) -> None:
        """Keep-alive. With `session`, the window reports that the person is still reviewing it.

        Review choices live in the window, so an active review would otherwise reach the
        30-minute idle limit without a single request. The window sends the session only
        after real keyboard or mouse activity; an unattended window still expires.
        """
        body = self._json_body("session", limit=1024) if self.body_length else {}
        session_id = body.get("session")
        intake = self.state.intake.count()
        if session_id is None or self.state.workspace is None:
            self._json(200, {"ok": True, "intake": intake})
            return
        if not _identifier(session_id):
            self._fail(400, "INPUT_INVALID")
            return
        try:
            self.state.workspace.session(session_id)
        except ProtectionError as error:
            self._json(200, {"ok": True, "session": "expired", "error": self.state.error(error.code),
                             "intake": intake})
            return
        self._json(200, {"ok": True, "session": "active", "intake": intake})

    def _status(self) -> dict:
        workspace = self.state.workspace
        error = None
        if workspace is None:
            error = self.state.error(self.state.startup_error or "SANDBOX_UNAVAILABLE")
        elif workspace.policy.error:
            error = self.state.error(workspace.policy.error)
        return {"version": __version__, "ready": workspace is not None and workspace.policy.policy is not None,
                "sandbox": self.state.sandbox_label, "local": True, "language": self.state.language,
                "error": error}

    def _filename(self) -> str:
        names = self.headers.get_all("X-File-Name", [])
        if len(names) != 1 or len(names[0]) > 4096:
            raise ProtectionError("INPUT_INVALID")
        try:
            name = unquote(names[0], errors="strict")
        except UnicodeError:
            raise ProtectionError("INPUT_INVALID") from None
        if not 0 < len(name) <= 255 or any(ord(char) < 32 for char in name):
            raise ProtectionError("INPUT_INVALID")
        return name

    def _relative_path(self) -> str:
        names = self.headers.get_all("X-Relative-Path", [])
        if len(names) > 1:
            raise ProtectionError("INPUT_INVALID")
        try:
            return unquote(names[0], errors="strict") if names else ""
        except UnicodeError:
            raise ProtectionError("INPUT_INVALID") from None

    def _analyze(self, name: str, blob: bytes) -> None:
        if not blob:
            raise ProtectionError("INPUT_INVALID")
        self._json(202, {"job": self._analysis_job(name, blob)})

    def _analysis_job(self, name: str, blob: bytes, target: tuple[str, str] | None = None) -> str:
        state = self.state
        workspace, profile, language = state.workspace, state.settings.get("profile"), state.language

        def work(progress):
            session = workspace.analyze(name, blob, progress=progress, profile=profile)
            if target is not None:
                with state.lock:
                    # Bounded like the sessions themselves: only targets of open sessions are kept.
                    for key in [key for key in state.review_targets if not workspace.has_session(key)]:
                        del state.review_targets[key]
                    state.review_targets[session.session_id] = target
            view = _session_view(session, workspace.effective_items(session), language)
            view["batch"] = list(target) if target is not None else None
            return view

        # A cancelled analysis that still finishes closes its session instead of showing it.
        return state.submit(work, discard=lambda view: workspace.close(view["session"]))

    def _session_action(self, session_id: str, action: str) -> None:
        state, workspace = self.state, self.state.workspace
        if action == "protect":
            body = self._json_body("kept", "reversible", "text_only", code="REVIEW_INVALID", limit=MAX_INPUT)
            kept = body.get("kept", [])
            reversible, text_only = body.get("reversible", False), body.get("text_only", False)
            if (type(kept) is not list or any(not _identifier(item) for item in kept)
                    or type(reversible) is not bool or type(text_only) is not bool):
                raise ProtectionError("REVIEW_INVALID")
            workspace.session(session_id)
            language = state.language
            with state.lock:
                target = state.review_targets.get(session_id)

            def work(progress):
                output = workspace.protect(session_id, kept=frozenset(kept), reversible=reversible,
                                           text_only=text_only, progress=progress, language=language)
                result = state.keep(output)
                if target is not None:
                    # A file opened from a batch replaces that file's automatic result (D-38). If the
                    # batch or the file is gone, the reviewed result is still delivered on its own.
                    try:
                        state.batches.attach(target[0], target[1], output)
                        result["batch"] = "attached"
                    except ProtectionError:
                        result["batch"] = "gone"
                return result

            self._json(202, {"job": state.submit(work)})
        elif action == "manual":
            body = self._json_body("text", "category", code="REVIEW_INVALID", limit=8192)
            text, category = body.get("text"), body.get("category")
            if type(category) is not str or len(category) > 64:
                raise ProtectionError("REVIEW_INVALID")
            item = workspace.add_manual(session_id, text, category)
            self._edited(session_id, item)
        elif action == "mark":
            # A range chosen in the document: a word, a corrected boundary, a split or merged finding.
            body = self._json_body("spans", "category", "everywhere", code="REVIEW_INVALID", limit=65536)
            category, spans, everywhere = body.get("category"), body.get("spans"), body.get("everywhere", False)
            if type(category) is not str or len(category) > 64:
                raise ProtectionError("REVIEW_INVALID")
            item = workspace.mark(session_id, category, spans, everywhere=everywhere)
            self._edited(session_id, item)
        elif action == "unmark":
            body = self._json_body("item", code="REVIEW_INVALID", limit=1024)
            if not _identifier(body.get("item")):
                raise ProtectionError("REVIEW_INVALID")
            session = workspace.session(session_id)
            removed = session.items.get(body["item"])
            workspace.remove_manual(session_id, body["item"])
            index = {element.locator.path: number for number, element in enumerate(session.document.elements)}
            # The removed edit's ranges let the window undo the removal.
            self._json(200, {"session": _session_view(session, workspace.effective_items(session), state.language),
                             **({"category": removed.entity_type, "spans": [[index[path], start, end] for path, start, end
                                                                            in removed.occurrences]}
                                if removed is not None and removed.manual else {})})
        elif action == "close":
            self._require_empty_body()
            workspace.close(session_id)
            self._json(200, {"ok": True})
        else:
            self._fail(404, "NOT_FOUND")

    def _edited(self, session_id: str, item: Item) -> None:
        """The refreshed review after a manual edit, with the edit's own ranges for undo and redo."""
        workspace = self.state.workspace
        session = workspace.session(session_id)
        index = {element.locator.path: number for number, element in enumerate(session.document.elements)}
        self._json(200, {"session": _session_view(session, workspace.effective_items(session), self.state.language),
                         "added": item.item_id, "category": item.entity_type,
                         "spans": [[index[path], start, end] for path, start, end in item.occurrences]})

    def _restore(self) -> None:
        name = self._filename()
        records = self.headers.get_all("X-Record", [])
        if records and (len(records) != 1 or not _identifier(records[0])):
            raise ProtectionError("RESTORE_NOT_FOUND")
        record = records[0] if records else None
        confirms = self.headers.get_all("X-Confirm-Record", [])
        if confirms not in ([], ["1"]):
            raise ProtectionError("INPUT_INVALID")
        blob = self._body(MAX_INPUT)
        if not blob:
            raise ProtectionError("INPUT_INVALID")
        self._json(202, {"job": self._restore_job(name, blob, record, confirmed=bool(confirms))})

    def _restore_job(self, name: str, blob: bytes, record: str | None, *, confirmed: bool = False) -> str:
        state, workspace, language = self.state, self.state.workspace, self.state.language
        return state.submit(lambda progress: state.keep(
            workspace.restore(name, blob, record_id=record, progress=progress, language=language,
                              confirmed=confirmed)))

    # Batches, intake and administration -------------------------------------------

    _STATUS_KEYS = ("queued", "running", "done", "text", "inspected", "failed", "rejected", "cancelled", "duplicate")

    def _batch_action(self, batch_id: str, action: str) -> None:
        state = self.state
        batches = state.batches
        if action == "files":
            item = batches.add(batch_id, self._filename(), self._relative_path(), self._body(MAX_INPUT))
            self._json(200, item.view())
        elif action == "skipped":
            # A file the window did not send (type or size): listed with its reason and in the report (PG-QA-18).
            reasons = self.headers.get_all("X-Skip-Reason", [])
            if reasons not in (["type"], ["size"]):
                raise ProtectionError("INPUT_INVALID")
            self._require_empty_body()
            name, relative = self._filename(), self._relative_path()
            code = "RESOURCE_LIMIT" if reasons == ["size"] else _unsupported(name)
            batches.reject(batch_id, name, relative, self.state.error(code))
            self._json(200, batches.get(batch_id).view())
        elif action == "configure":
            body = self._json_body("mode", "reversible", limit=256)
            batches.configure(batch_id, body.get("mode"), body.get("reversible"))
            self._json(200, batches.get(batch_id).view())
        elif action in ("start", "retry"):
            self._require_empty_body()
            batches.start(batch_id, retry=action == "retry")
            self._json(200, batches.get(batch_id).view())
        elif action == "cancel":
            self._require_empty_body()
            batches.cancel(batch_id)
            self._json(200, {"ok": True})
        elif action == "remove":
            # Selected files leave the list; files on the computer are never touched (BUG-020).
            body = self._json_body("items", limit=16384)
            items = body.get("items")
            if type(items) is not list or not 0 < len(items) <= 300 or not all(_identifier(item) for item in items):
                raise ProtectionError("INPUT_INVALID")
            batches.remove_items(batch_id, items)
            self._json(200, batches.get(batch_id).view())
        elif action == "export":
            self._require_empty_body()
            texts = _BATCH_TEXT.get(state.language, _BATCH_TEXT["ru"])
            output = batches.archive(batch_id, texts["report"], texts["header"],
                                     dict(zip(self._STATUS_KEYS, texts["status"])), texts["yes_no"],
                                     {category: localized(category, state.language)[0] for category in CATEGORIES})
            self._json(200, state.keep(output))
        else:
            self._fail(404, "NOT_FOUND")

    def _batch_item(self, batch_id: str, item_id: str, action: str) -> None:
        state = self.state
        self._require_empty_body()
        if action == "download":
            self._json(200, state.keep(state.batches.output(batch_id, item_id)))
        elif action == "review":
            name, blob = state.batches.original(batch_id, item_id)
            self._json(202, {"job": self._analysis_job(name, blob, (batch_id, item_id))})
        else:
            self._fail(404, "NOT_FOUND")

    def _intake_add(self) -> None:
        """Files handed over by Explorer, Send To or a second launch (D-38). Paths are read here."""
        body = self._json_body("mode", "paths", limit=256 * 1024)
        self._json(200, self.state.add_intake(body.get("mode"), body.get("paths")))

    def _intake_open(self, intake_id: str) -> None:
        entry = self.state.intake.take(intake_id)
        if entry.kind == "single":
            self._json(202, {"job": self._analysis_job(entry.name, entry.blob), "kind": "single"})
        elif entry.kind == "restore":
            self._json(202, {"job": self._restore_job(entry.name, entry.blob, None), "kind": "restore"})
        else:
            self._json(200, {"kind": "batch", "batch": self.state.batches.get(entry.batch).view()})

    def _draft(self):
        if self.state.draft is None:
            raise ProtectionError("ORG_DRAFT_UNAVAILABLE")
        return self.state.draft

    def _admin_view(self) -> None:
        state = self.state
        active = state.workspace.policy
        self._json(200, {"draft": self._draft().load(), "organization": _organization_view(state),
                         "can_apply_local": active.managed_path is None and active.local_allowed,
                         "managed_path": active.managed_path, "machine": os.name == "nt"})

    def _admin_action(self, action: str) -> None:
        from ..organization import (
            PolicyError, compile_source, load_active_policy, local_policy_path, resolve_group, write_policy,
        )

        state = self.state
        draft = self._draft()
        workspace = state.workspace
        try:
            if action == "draft":
                source = self._json_body(*_SOURCE_KEYS, limit=enterprise.MAX_DRAFT_BYTES)
                self._json(200, {"draft": draft.save(source)})
            elif action == "reset":
                self._require_empty_body()
                self._json(200, {"draft": draft.reset()})
            elif action == "terms":
                body = self._json_body("text", "category", "forms", limit=enterprise.MAX_DRAFT_BYTES)
                terms, invalid = enterprise.parse_terms(body.get("text"), body.get("category"),
                                                        body.get("forms", False))
                source = draft.load()
                existing = {(item["term"].casefold(), item["category"]) for item in source["dictionary"]["terms"]}
                added = [term for term in terms if (term["term"].casefold(), term["category"]) not in existing]
                unique = {(term["term"].casefold(), term["category"]): term for term in added}
                source["dictionary"]["terms"].extend(unique.values())
                draft.save(source)
                self._json(200, {"draft": source, "added": len(unique), "skipped": len(terms) - len(unique),
                                 "invalid": invalid})
            elif action == "test":
                text = self._json_body("text", limit=64 * 1024).get("text")
                if type(text) is not str or not text.strip() or len(text) > 20_000:
                    raise ProtectionError("INPUT_INVALID")
                self._json(200, {"findings": _test_policy(compile_source(draft.load()), text, state.language)})
            elif action == "import":
                self._json(200, {"draft": draft.save(enterprise.import_source(self._body(MAX_INPUT * 2)))})
            elif action == "export":
                kind = self._json_body("kind", limit=128).get("kind")
                source = draft.load()
                if kind == "deploy":
                    document = compile_source(source)
                    content = json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8")
                    name = f"privacyguard-policy-{document['policy_id']}-v{document['version']}.json"
                elif kind == "source":
                    content = json.dumps(source, ensure_ascii=False, indent=1).encode("utf-8")
                    name = f"privacyguard-policy-source-{source.get('policy_id', 'draft')}.json"
                else:
                    raise ProtectionError("INPUT_INVALID")
                self._json(200, state.keep(Output(name, "application/json", content, {})))
            elif action == "apply":
                self._require_empty_body()
                active = workspace.policy
                if active.managed_path is not None or not active.local_allowed:
                    raise ProtectionError("ORG_POLICY_MANAGED")
                source = draft.load()
                current = active.policy
                if current is not None and current.source == "local" and current.policy_id == source["policy_id"]:
                    source["version"] = max(int(source["version"]), current.version + 1)
                    draft.save(source)
                write_policy(local_policy_path(state.home), compile_source(source))
                workspace.set_policy(load_active_policy(state.home))
                self._json(200, _organization_view(state))
            elif action == "remove-local":
                self._require_empty_body()
                active = workspace.policy
                if active.managed_path is not None:
                    raise ProtectionError("ORG_POLICY_MANAGED")
                local_policy_path(state.home).unlink(missing_ok=True)
                workspace.set_policy(load_active_policy(state.home))
                self._json(200, _organization_view(state))
            elif action == "install":
                self._require_empty_body()
                document = compile_source(draft.load())
                self._json(202, {"job": state.submit(lambda progress: _install_machine_policy(
                    state, document, progress))})
            elif action == "group":
                name = self._json_body("name", limit=1024).get("name")
                self._json(200, {"sid": resolve_group(name)})
            else:
                self._fail(404, "NOT_FOUND")
        except PolicyError as error:
            # A draft the administrator is editing is not a damaged installed policy: name the field.
            code = error.code
            if code == "ORG_POLICY_INVALID" and action in ("draft", "terms", "test", "export", "apply", "install"):
                code = "ORG_DRAFT_INVALID"
            raise ProtectionError(code) from None
        except OSError:
            raise ProtectionError("ORG_DRAFT_UNAVAILABLE") from None

    def _job(self, job_id: str) -> None:
        state = self.state
        body = None
        with state.lock:
            state._expire_results()
            job = state.jobs.get(job_id)
            if job is not None:
                body = {"state": job.state, "stage": job.stage, "stage_code": _STAGES.get(job.stage, ""),
                        "progress": round(job.progress, 3)}
                if job.state == "done":
                    body["result"] = job.result
                if job.state == "failed":
                    body["error"] = job.error
                if job.state != "running":
                    del state.jobs[job_id]
        if body is None:
            self._fail(404, "NOT_FOUND")
            return
        self._json(200, body)

    def _download(self, download_id: str) -> None:
        output = self.state.download(download_id)
        if output is None:
            self._fail(404, "SESSION_EXPIRED")
            return
        disposition = f"attachment; filename=\"protected{_suffix(output.name)}\"; filename*=UTF-8''{quote(output.name)}"
        self._headers(200, output.media_type, len(output.content), {"Content-Disposition": disposition})
        self.wfile.write(output.content)


_PASTED = {"ru": "Текст.txt", "kk": "Мәтін.txt", "en": "Text.txt"}
_SOURCE_KEYS = ("schema", "policy_id", "name", "version", "default_profile", "allow_profile_choice", "profiles",
                "restore", "retention", "patterns", "dictionary")
_BATCH_TEXT = {
    "ru": {"report": "PrivacyGuard-отчёт.csv",
           "header": ["Файл", "Итог", "Результат", "Найдено", "Скрыто", "Оставлено", "Проверен полностью",
                      "С возвратом", "Категории", "Причина"],
           "status": ["В очереди", "Обрабатывается", "Защищён", "Сохранён проверенный текст", "Проверен", "Ошибка",
                      "Не поддерживается", "Отменён", "Повтор"], "yes_no": ("да", "нет")},
    "kk": {"report": "PrivacyGuard-есеп.csv",
           "header": ["Файл", "Нәтиже", "Шыққан файл", "Табылды", "Жасырылды", "Қалдырылды", "Толық тексерілді",
                      "Қайтарумен", "Санаттар", "Себебі"],
           "status": ["Кезекте", "Өңделуде", "Қорғалды", "Тексерілген мәтін сақталды", "Тексерілді", "Қате",
                      "Қолдау көрсетілмейді", "Тоқтатылды", "Қайталану"], "yes_no": ("иә", "жоқ")},
    "en": {"report": "PrivacyGuard-report.csv",
           "header": ["File", "Outcome", "Result", "Found", "Hidden", "Kept", "Fully checked", "Restorable",
                      "Categories", "Reason"],
           "status": ["Queued", "Processing", "Protected", "Verified text saved", "Checked", "Failed",
                      "Not supported", "Cancelled", "Repeat"], "yes_no": ("yes", "no")},
}


def _test_policy(document: dict, text: str, language: str) -> list[dict]:
    """Run the draft's dictionaries and patterns with the built-in rules on a sample typed by the administrator."""
    from ..detection import DetectionError, Detector
    from ..organization import parse_policy
    from ..segments import Segment

    policy = parse_policy(json.dumps(document, ensure_ascii=False).encode("utf-8"), "local")
    try:
        detector = Detector(ner_model=None, corporate=policy.corporate)
        findings = detector.detect(Segment("admin-test", text))
    except DetectionError as error:
        raise ProtectionError(error.code) from None
    return [{"start": finding.start, "end": finding.end, "value": text[finding.start:finding.end],
             "category": finding.entity_type, "label": localized(finding.entity_type, language)[0],
             "source": "dictionary" if finding.rule_id.startswith("corp.dict.") else
             "pattern" if finding.rule_id.startswith("corp.pattern.") else "builtin"} for finding in findings]


def _install_machine_policy(state: "AppState", document: dict, progress) -> dict:
    """Install the policy for every account of this computer through an elevated helper (UAC)."""
    from ..organization import load_active_policy
    from .. import admin

    progress("Подготовка", 0.1)
    code = admin.install_elevated(document)
    if code != 0:
        raise ProtectionError("ORG_ELEVATION_DECLINED" if code == 1223 else "ORG_POLICY_UNAVAILABLE")
    state.workspace.set_policy(load_active_policy(state.home))
    progress("Готово", 1.0)
    return _organization_view(state)


def _unsupported(name: str) -> str:
    """Why the window cannot take a file of this name: its type, else an invalid input (PG-QA-18)."""
    try:
        detect_format(name, b"")
    except ProtectionError as error:
        return error.code
    return "INPUT_INVALID"


def _suffix(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:] if dot >= 0 else ""


def _text_bytes(value: object) -> bytes:
    if type(value) is not str:
        raise ProtectionError("INPUT_INVALID")
    try:
        data = value.encode("utf-8")
    except UnicodeError:
        raise ProtectionError("INPUT_INVALID") from None
    if len(data) > MAX_INPUT:
        raise ProtectionError("RESOURCE_LIMIT")
    return data


class _WindowServer(ThreadingHTTPServer):
    """Limit concurrent handlers and close connections that exceed their I/O deadline."""

    def __init__(self, port: int) -> None:
        self._connections: dict[socket.socket, float] = {}
        self._lock = threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)

    def process_request(self, request, client_address) -> None:
        with self._lock:
            if len(self._connections) >= _MAX_CONNECTIONS:
                self.shutdown_request(request)
                return
            self._connections[request] = time.monotonic() + _CONNECTION_SECONDS
        try:
            super().process_request(request, client_address)
        except Exception:
            with self._lock:
                del self._connections[request]
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._lock:
                del self._connections[request]

    def service_actions(self) -> None:
        now = time.monotonic()
        with self._lock:
            for request, deadline in self._connections.items():
                if now >= deadline:
                    try:
                        request.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

    def handle_error(self, request, client_address) -> None:
        """Transport failures must never log request or document data."""


def make_server(state: AppState, port: int = 0) -> ThreadingHTTPServer:
    server = _WindowServer(port)
    # Every read and write waits at most this long. Without it a connection that sends nothing holds
    # its handler thread even after `service_actions` shuts it down (a blocked recv is not woken on
    # Windows), and sixteen such connections from any local process locked the window (QA-1.22).
    handler = type("Handler", (_Handler,), {"state": state, "port": server.server_address[1],
                                            "timeout": _CONNECTION_SECONDS})
    server.RequestHandlerClass = handler
    return server


def serve_until_idle(server: ThreadingHTTPServer, state: AppState, *, idle: float = _IDLE_SECONDS) -> None:
    """Stop after the window has been closed for `idle` seconds."""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    started = time.monotonic()
    try:
        while True:
            time.sleep(2)
            state.expire()
            now = time.monotonic()
            with state.lock:
                inactive = now - state.last_ping > idle if state.pinged else now - started > 600
                if inactive and not any(job.state == "running" for job in state.jobs.values()):
                    state.accepting = False
                    break
    finally:
        with state.lock:
            state.accepting = False
        server.shutdown()
        server.server_close()
        state.executor.shutdown(wait=True)
