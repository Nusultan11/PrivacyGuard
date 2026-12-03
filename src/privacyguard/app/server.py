"""Loopback-only HTTP server for the PrivacyGuard window.

Security properties:
- binds 127.0.0.1 on a random port and accepts only that Host;
- every API call carries a per-launch 256-bit token in a header, never in a URL
  the server sees (the window reads it from the URL fragment);
- cross-origin requests are rejected; responses are never cached;
- logs contain no paths, names or document content;
- documents and results live only in memory and expire;
- the only file the window writes is its theme choice (no document data).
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
from ..categories import CATEGORIES
from ..document_ir import MAX_INPUT
from ..messages import describe_issue, explain
from ..protection import Item, Output, ProtectionError, Session, Workspace


_STATIC = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/favicon.svg": "favicon.svg"}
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


def _error(code: str, details: tuple[str, ...] = ()) -> dict:
    explanation = explain(code)
    return {"code": code, "title": explanation.title, "detail": explanation.detail, "action": explanation.action,
            "items": [describe_issue(item) for item in details]}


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
    settings = {"theme": "system"}
    if path is None:
        return settings
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _SETTINGS_BYTES else None
    except (OSError, ValueError):
        return settings
    if type(data) is dict and data.get("theme") in _THEMES:
        settings["theme"] = data["theme"]
    return settings


class AppState:
    def __init__(self, workspace: Workspace | None, sandbox_label: str, startup_error: str | None = None,
                 settings_path: Path | None = None) -> None:
        self.workspace = workspace
        self.sandbox_label = sandbox_label
        self.startup_error = startup_error
        self.settings_path = settings_path
        self.settings = _load_settings(settings_path)
        self.token = secrets.token_urlsafe(32)
        self.jobs: dict[str, _Job] = {}
        self.downloads: dict[str, _Download] = {}
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="privacyguard-job")
        self.last_ping = time.monotonic()
        self.pinged = False
        self.accepting = True

    def expire(self) -> None:
        """Drop expired content even when the window makes no requests."""
        if self.workspace is not None:
            self.workspace.expire_sessions()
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
            except ProtectionError as error:
                error_body = _error(error.code, error.details)
            except Exception:
                error_body = _error("INTERNAL")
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


def _session_view(session: Session, items: tuple[Item, ...]) -> dict:
    items = sorted(items, key=lambda item: (_CATEGORY_ORDER.get(item.entity_type, 99),
                                            item.occurrences[0] if item.occurrences else ()))
    return {
        "session": session.session_id, "name": session.name, "format": session.format.value,
        "complete": session.complete, "issues": [describe_issue(code) for code in session.issues],
        "notes": list(session.notes),
        "items": [{"id": item.item_id, "category": item.entity_type, "label": item.label, "value": item.value,
                   "count": len(item.occurrences), "confidence": item.confidence, "locked": item.locked,
                   "manual": item.manual, "source": item.source, "hint": item.hint} for item in items],
        "reversible_available": session.complete and session.format.value != "pdf",
    }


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
        self._json(status, {"error": _error(code)})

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
                theme = self.state.settings["theme"]
            data = data.replace(b'data-theme="system"', f'data-theme="{theme}"'.encode(), 1)
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/javascript", "image/svg+xml"):
            kind += "; charset=utf-8"
        self._headers(200, kind, len(data))
        self.wfile.write(data)

    def _api(self, method: str, path: str) -> None:
        state = self.state
        route = (method, *path.removeprefix("/api/").split("/"))
        query = self.path.partition("?")[2]
        try:
            self.body_length = self._body_length()
            if method != "POST":
                self._require_empty_body()
            if query and not (route[:2] == ("GET", "sessions") and route[-1] == "preview"):
                raise ProtectionError("INPUT_INVALID")
            with state.lock:
                if not state.accepting:
                    raise ProtectionError("APP_BUSY")
                state.last_ping = time.monotonic()
                state.pinged = True
            workspace = state.workspace
            match route:
                case ("GET", "status"):
                    self._json(200, self._status())
                case ("POST", "ping"):
                    self._ping()
                case ("GET", "categories"):
                    self._json(200, [{"id": item.entity_type, "label": item.label,
                                     "description": item.description, "locked": item.locked}
                                     for item in CATEGORIES.values()])
                case ("GET", "settings"):
                    with state.lock:
                        self._json(200, dict(state.settings))
                case ("POST", "settings"):
                    theme = self._json_body("theme", limit=256).get("theme")
                    if theme not in _THEMES:
                        raise ProtectionError("INPUT_INVALID")
                    self._json(200, state.save_settings({"theme": theme}))
                case ("POST", "jobs", job_id, "cancel") if _identifier(job_id):
                    self._require_empty_body()
                    state.cancel(job_id)
                    self._json(200, {"ok": True})
                case _ if workspace is None:
                    self._fail(503, state.startup_error or "SANDBOX_UNAVAILABLE")
                case ("POST", "analyze"):
                    self._analyze(self._filename(), self._body(MAX_INPUT))
                case ("POST", "analyze-text"):
                    text = self._json_body("text").get("text")
                    if type(text) is not str or not text.strip():
                        raise ProtectionError("INPUT_INVALID")
                    self._analyze("Текст.txt", _text_bytes(text))
                case ("GET", "jobs", job_id) if _identifier(job_id):
                    self._job(job_id)
                case ("GET", "sessions", session_id, "preview") if _identifier(session_id):
                    self._json(200, workspace.preview(session_id, offset=self._preview_offset(query)))
                case ("POST", "sessions", session_id, action) if _identifier(session_id):
                    self._session_action(session_id, action)
                case ("POST", "restore"):
                    self._restore()
                case ("POST", "restore-text"):
                    body = self._json_body("record", "text")
                    record = body.get("record")
                    if not _identifier(record):
                        raise ProtectionError("RESTORE_NOT_FOUND")
                    _text_bytes(body.get("text"))
                    text, count = workspace.restore_text(body["text"], record)
                    self._json(200, {"text": text, "count": count})
                case ("GET", "history"):
                    self._json(200, {"records": workspace.history()})
                case ("DELETE", "history", record_id) if _identifier(record_id):
                    workspace.forget(record_id)
                    self._json(200, {"ok": True})
                case ("GET", "downloads", download_id) if _identifier(download_id):
                    self._download(download_id)
                case ("POST", "selfcheck"):
                    from ..doctor import run_checks

                    self._require_empty_body()
                    self._json(202, {"job": state.submit(lambda progress: {"checks": run_checks(workspace)})})
                case _:
                    self._fail(404, "NOT_FOUND")
        except ProtectionError as error:
            status = {"APP_BUSY": 503, "RESOURCE_LIMIT": 413, "JOB_NOT_FOUND": 404,
                      "SETTINGS_UNAVAILABLE": 500}.get(error.code, 400)
            self._json(status, {"error": _error(error.code, error.details)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True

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
        if session_id is None or self.state.workspace is None:
            self._json(200, {"ok": True})
            return
        if not _identifier(session_id):
            self._fail(400, "INPUT_INVALID")
            return
        try:
            self.state.workspace.session(session_id)
        except ProtectionError as error:
            self._json(200, {"ok": True, "session": "expired", "error": _error(error.code)})
            return
        self._json(200, {"ok": True, "session": "active"})

    def _status(self) -> dict:
        return {"version": __version__, "ready": self.state.workspace is not None,
                "sandbox": self.state.sandbox_label, "local": True,
                "error": None if self.state.workspace is not None else _error(
                    self.state.startup_error or "SANDBOX_UNAVAILABLE")}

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

    def _analyze(self, name: str, blob: bytes) -> None:
        if not blob:
            raise ProtectionError("INPUT_INVALID")
        workspace = self.state.workspace

        def work(progress):
            session = workspace.analyze(name, blob, progress=progress)
            return _session_view(session, workspace.review_items(session))

        # A cancelled analysis that still finishes closes its session instead of showing it.
        self._json(202, {"job": self.state.submit(work, discard=lambda view: workspace.close(view["session"]))})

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
            self._json(202, {"job": state.submit(lambda progress: state.keep(workspace.protect(
                session_id, kept=frozenset(kept), reversible=reversible, text_only=text_only,
                progress=progress)))})
        elif action == "manual":
            body = self._json_body("text", "category", code="REVIEW_INVALID", limit=8192)
            text, category = body.get("text"), body.get("category")
            if type(category) is not str or len(category) > 64:
                raise ProtectionError("REVIEW_INVALID")
            item = workspace.add_manual(session_id, text, category)
            session = workspace.session(session_id)
            self._json(200, {"session": _session_view(session, workspace.review_items(session)), "added": item.item_id})
        elif action == "unmark":
            body = self._json_body("item", code="REVIEW_INVALID", limit=1024)
            if not _identifier(body.get("item")):
                raise ProtectionError("REVIEW_INVALID")
            workspace.remove_manual(session_id, body["item"])
            session = workspace.session(session_id)
            self._json(200, {"session": _session_view(session, workspace.review_items(session))})
        elif action == "close":
            self._require_empty_body()
            workspace.close(session_id)
            self._json(200, {"ok": True})
        else:
            self._fail(404, "NOT_FOUND")

    def _restore(self) -> None:
        name = self._filename()
        records = self.headers.get_all("X-Record", [])
        if records and (len(records) != 1 or not _identifier(records[0])):
            raise ProtectionError("RESTORE_NOT_FOUND")
        record = records[0] if records else None
        blob = self._body(MAX_INPUT)
        if not blob:
            raise ProtectionError("INPUT_INVALID")
        state, workspace = self.state, self.state.workspace
        self._json(202, {"job": state.submit(lambda progress: state.keep(
            workspace.restore(name, blob, record_id=record, progress=progress)))})

    def _job(self, job_id: str) -> None:
        state = self.state
        body = None
        with state.lock:
            state._expire_results()
            job = state.jobs.get(job_id)
            if job is not None:
                body = {"state": job.state, "stage": job.stage, "progress": round(job.progress, 3)}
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
    handler = type("Handler", (_Handler,), {"state": state, "port": server.server_address[1]})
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
