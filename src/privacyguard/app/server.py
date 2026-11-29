"""Loopback-only HTTP server for the PrivacyGuard window.

Security properties:
- binds 127.0.0.1 on a random port and accepts only that Host;
- every API call carries a per-launch 256-bit token in a header, never in a URL
  the server sees (the window reads it from the URL fragment);
- cross-origin requests are rejected; responses are never cached;
- logs contain no paths, names or document content;
- documents and results live only in memory and expire.
"""

import hmac
import json
import mimetypes
import secrets
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import unquote
from uuid import uuid4

from .. import __version__
from ..categories import CATEGORIES
from ..document_ir import MAX_INPUT
from ..messages import describe_issue, explain
from ..protection import Output, ProtectionError, Session, Workspace


_STATIC = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/favicon.svg": "favicon.svg"}
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
        "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
_DOWNLOAD_SECONDS = 15 * 60
# A finished job whose result the window never fetched is dropped after this time.
_JOB_SECONDS = 15 * 60
_IDLE_SECONDS = 90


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


@dataclass
class _Download:
    output: Output = field(repr=False)
    created: float


class AppState:
    def __init__(self, workspace: Workspace | None, sandbox_label: str, startup_error: str | None = None) -> None:
        self.workspace = workspace
        self.sandbox_label = sandbox_label
        self.startup_error = startup_error
        self.token = secrets.token_urlsafe(32)
        self.jobs: dict[str, _Job] = {}
        self.downloads: dict[str, _Download] = {}
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="privacyguard-job")
        self.last_ping = time.monotonic()
        self.pinged = False

    def expire(self) -> None:
        """Drop results and downloads nobody fetched in time: they may hold document content."""
        now = time.monotonic()
        with self.lock:
            for key in [key for key, item in self.downloads.items() if now - item.created > _DOWNLOAD_SECONDS]:
                del self.downloads[key]
            for key in [key for key, job in self.jobs.items()
                        if job.state != "running" and now - job.finished > _JOB_SECONDS]:
                del self.jobs[key]

    def download(self, download_id: str) -> Output | None:
        self.expire()
        with self.lock:
            item = self.downloads.get(download_id)
        return None if item is None else item.output

    def submit(self, work) -> str:
        job_id = uuid4().hex
        job = _Job()
        self.expire()
        with self.lock:
            self.jobs[job_id] = job

        def progress(stage: str, value: float) -> None:
            job.stage, job.progress = stage, max(job.progress, min(1.0, value))

        def run() -> None:
            try:
                job.result = work(progress)
                job.finished, job.state = time.monotonic(), "done"
            except ProtectionError as error:
                job.error = _error(error.code, error.details)
                job.finished, job.state = time.monotonic(), "failed"
            except Exception:
                # Never echo exception text: it may quote document content.
                job.error = _error("INTERNAL")
                job.finished, job.state = time.monotonic(), "failed"
                if __debug__ and _DEBUG:
                    traceback.print_exc()

        self.executor.submit(run)
        return job_id

    def keep(self, output: Output) -> dict:
        download_id = uuid4().hex
        self.expire()
        with self.lock:
            self.downloads[download_id] = _Download(output, time.monotonic())
        return {"download": download_id, "name": output.name, "size": len(output.content),
                "summary": output.summary, "record": output.record_id}


_DEBUG = False


def _session_view(session: Session) -> dict:
    items = sorted(session.items.values(), key=lambda item: (list(CATEGORIES).index(item.entity_type)
                                                             if item.entity_type in CATEGORIES else 99,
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

    def _host_ok(self) -> bool:
        allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if self.headers.get("Host") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{host}" for host in allowed}

    def _authorized(self) -> bool:
        token = self.headers.get("X-PrivacyGuard-Token", "")
        return hmac.compare_digest(token.encode(), self.state.token.encode())

    def _body(self, limit: int) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return None
        if not 0 <= length <= limit:
            return None
        return self.rfile.read(length)

    def _query(self) -> dict[str, str]:
        from urllib.parse import parse_qsl

        try:
            return dict(parse_qsl(self.path.partition("?")[2], max_num_fields=8))
        except ValueError:
            return {"offset": "invalid"}

    def _json_body(self) -> dict | None:
        raw = self._body(MAX_INPUT * 2)
        try:
            value = json.loads(raw) if raw else None
        except (ValueError, UnicodeError):
            return None
        return value if type(value) is dict else None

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
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
            self._fail(403, "FORBIDDEN")
            return
        self._api(method, self.path.split("?", 1)[0])

    def do_POST(self) -> None:  # noqa: N802
        self._mutation("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._mutation("DELETE")

    def _static(self, name: str) -> None:
        data = resources.files("privacyguard.app").joinpath("static", name).read_bytes()
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/javascript", "image/svg+xml"):
            kind += "; charset=utf-8"
        self._headers(200, kind, len(data))
        self.wfile.write(data)

    def _api(self, method: str, path: str) -> None:
        state = self.state
        parts = path.strip("/").split("/")[1:]
        state.last_ping = time.monotonic()
        state.pinged = True
        route = (method, *parts[:1])
        try:
            if route == ("GET", "status"):
                self._json(200, self._status())
            elif route == ("POST", "ping"):
                self._ping()
            elif route == ("GET", "categories"):
                self._json(200, [{"id": item.entity_type, "label": item.label, "description": item.description}
                                 for item in CATEGORIES.values()])
            elif state.workspace is None:
                self._fail(503, state.startup_error or "SANDBOX_UNAVAILABLE")
            elif route == ("POST", "analyze"):
                self._analyze()
            elif route == ("POST", "analyze-text"):
                body = self._json_body()
                text = body.get("text") if body else None
                if type(text) is not str:
                    self._fail(400, "INPUT_INVALID")
                    return
                workspace = state.workspace
                self._json(202, {"job": state.submit(
                    lambda progress: _session_view(workspace.analyze_text(text, progress=progress)))})
            elif route == ("GET", "jobs") and len(parts) == 2:
                self._job(parts[1])
            elif route[:2] == ("GET", "sessions") and len(parts) == 3 and parts[2] == "preview":
                offset = self._query().get("offset", "0")
                if not offset.isdecimal() or len(offset) > 7:
                    self._fail(400, "REVIEW_INVALID")
                    return
                self._json(200, state.workspace.preview(parts[1], offset=int(offset)))
            elif route[:2] == ("POST", "sessions") and len(parts) == 3:
                self._session_action(parts[1], parts[2])
            elif route == ("POST", "restore"):
                self._restore()
            elif route == ("POST", "restore-text"):
                body = self._json_body() or {}
                record = body.get("record")
                if type(record) is not str or not 0 < len(record) <= 64:
                    self._fail(400, "RESTORE_NOT_FOUND")
                    return
                text, count = state.workspace.restore_text(body.get("text"), record)
                self._json(200, {"text": text, "count": count})
            elif route == ("GET", "history"):
                self._json(200, {"records": state.workspace.history()})
            elif route == ("DELETE", "history") and len(parts) == 2:
                state.workspace.forget(parts[1])
                self._json(200, {"ok": True})
            elif route == ("GET", "downloads") and len(parts) == 2:
                self._download(parts[1])
            elif route == ("POST", "selfcheck"):
                from ..doctor import run_checks

                workspace = state.workspace
                self._json(202, {"job": state.submit(lambda progress: {"checks": run_checks(workspace)})})
            else:
                self._fail(404, "NOT_FOUND")
        except ProtectionError as error:
            self._json(400, {"error": _error(error.code, error.details)})

    def _ping(self) -> None:
        """Keep-alive. With `session`, the window reports that the person is still reviewing it.

        Review choices live in the window, so an active review would otherwise reach the
        30-minute idle limit without a single request. The window sends the session only
        after real keyboard or mouse activity; an unattended window still expires.
        """
        body = self._json_body() or {}
        session_id = body.get("session")
        if session_id is None or self.state.workspace is None:
            self._json(200, {"ok": True})
            return
        if type(session_id) is not str or not 0 < len(session_id) <= 64:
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

    def _analyze(self) -> None:
        name = unquote(self.headers.get("X-File-Name", ""))[:255]
        blob = self._body(MAX_INPUT)
        if blob is None:
            self._fail(413, "RESOURCE_LIMIT")
            return
        workspace = self.state.workspace
        self._json(202, {"job": self.state.submit(
            lambda progress: _session_view(workspace.analyze(name, blob, progress=progress)))})

    def _session_action(self, session_id: str, action: str) -> None:
        state, workspace = self.state, self.state.workspace
        body = self._json_body() or {}
        if action == "protect":
            kept = body.get("kept", [])
            if type(kept) is not list or any(type(item) is not str for item in kept):
                self._fail(400, "REVIEW_INVALID")
                return
            reversible, text_only = body.get("reversible") is True, body.get("text_only") is True
            workspace.session(session_id)
            self._json(202, {"job": state.submit(lambda progress: state.keep(workspace.protect(
                session_id, kept=frozenset(kept), reversible=reversible, text_only=text_only,
                progress=progress)))})
        elif action == "manual":
            text, category = body.get("text"), body.get("category")
            item = workspace.add_manual(session_id, text, category)
            self._json(200, {"session": _session_view(workspace.session(session_id)), "added": item.item_id})
        elif action == "unmark":
            workspace.remove_manual(session_id, str(body.get("item", "")))
            self._json(200, {"session": _session_view(workspace.session(session_id))})
        elif action == "close":
            workspace.close(session_id)
            self._json(200, {"ok": True})
        else:
            self._fail(404, "NOT_FOUND")

    def _restore(self) -> None:
        name = unquote(self.headers.get("X-File-Name", ""))[:255]
        record = self.headers.get("X-Record") or None
        if record is not None and len(record) > 64:
            self._fail(400, "RESTORE_NOT_FOUND")
            return
        blob = self._body(MAX_INPUT)
        if blob is None:
            self._fail(413, "RESOURCE_LIMIT")
            return
        state, workspace = self.state, self.state.workspace
        self._json(202, {"job": state.submit(lambda progress: state.keep(
            workspace.restore(name, blob, record_id=record, progress=progress)))})

    def _job(self, job_id: str) -> None:
        job = self.state.jobs.get(job_id)
        if job is None:
            self._fail(404, "NOT_FOUND")
            return
        body = {"state": job.state, "stage": job.stage, "progress": round(job.progress, 3)}
        if job.state == "done":
            body["result"] = job.result
        if job.state == "failed":
            body["error"] = job.error
        if job.state != "running":
            with self.state.lock:
                self.state.jobs.pop(job_id, None)
        self._json(200, body)

    def _download(self, download_id: str) -> None:
        output = self.state.download(download_id)
        if output is None:
            self._fail(404, "SESSION_EXPIRED")
            return
        from urllib.parse import quote

        disposition = f"attachment; filename=\"protected{_suffix(output.name)}\"; filename*=UTF-8''{quote(output.name)}"
        self._headers(200, output.media_type, len(output.content), {"Content-Disposition": disposition})
        self.wfile.write(output.content)


def _suffix(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:] if dot >= 0 else ""


def make_server(state: AppState, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    server.daemon_threads = True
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
            quiet = time.monotonic() - state.last_ping
            if (state.pinged and quiet > idle) or (not state.pinged and time.monotonic() - started > 600):
                with state.lock:
                    running = any(job.state == "running" for job in state.jobs.values())
                if not running:
                    break
    finally:
        server.shutdown()
        state.executor.shutdown(wait=False, cancel_futures=True)
