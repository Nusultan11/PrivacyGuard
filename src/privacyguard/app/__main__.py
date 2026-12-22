"""Start PrivacyGuard: `pythonw -m privacyguard.app [--intake MODE PATH...]`.

`--intake` comes from the Explorer context menu and Send To (D-38). When PrivacyGuard is already
running for this Windows account, the files are handed to that window through its loopback API
(address and launch token in `<data>\\instance.json`, readable by this account only); otherwise a new
window starts with them.
"""

import argparse
import json
import os
import sys
from contextlib import ExitStack
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .launch import _claim, find_sandbox, focus_window, folder_job_running, open_window, tell


INSTANCE = "instance.json"
_CLOSING_SECONDS = 15


def _handoff(home: Path, mode: str, paths: list[str]) -> bool | None:
    """Give the files to a running window; False when it refuses them, None when no window answers."""
    try:
        data = json.loads((home / INSTANCE).read_text(encoding="utf-8"))
        port, token = int(data["port"]), str(data["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    connection = HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        # Never follow redirects or replay an ambiguous POST.
        body = json.dumps({"mode": mode, "paths": paths}).encode() if paths else None
        connection.request("POST", "/api/intake" if paths else "/api/ping", body,
                           {"X-PrivacyGuard-Token": token, "Content-Type": "application/json"})
        with connection.getresponse() as response:
            if response.status != 200:
                return None if response.status == 503 else False  # 503: that window is closing.
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        connection.close()
    if data.get("window") and not focus_window():
        # The user can reopen during the idle grace period after closing Edge.
        _show(f"http://127.0.0.1:{port}/#{token}")
    return True


def _show(url: str) -> None:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard"
    open_window(url, base / "window")


def _publish_instance(home: Path, port: int, token: str, window: bool) -> Path:
    path = home / INSTANCE
    temporary = path.with_name(INSTANCE + ".tmp")
    temporary.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid(), "window": window}), encoding="utf-8")
    os.replace(temporary, path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="PrivacyGuard")
    parser.add_argument("--no-window", action="store_true", help="Не открывать окно, напечатать адрес")
    parser.add_argument("--port", type=int, default=0, help="Порт на 127.0.0.1 (по умолчанию случайный)")
    parser.add_argument("--home", type=Path, help="Папка данных (по умолчанию %%LOCALAPPDATA%%\\PrivacyGuard\\data)")
    parser.add_argument("--intake", choices=("protect", "inspect", "restore"),
                        help="Открыть файлы или папки из Проводника")
    parser.add_argument("paths", nargs="*", help="Файлы или папки для --intake")
    args = parser.parse_args()
    with ExitStack() as owner, ExitStack() as starting:
        return _run(args, owner, starting)


def _run(args, owner: ExitStack, starting: ExitStack) -> int:
    from ..protection import ProtectionError, Workspace, default_home

    paths = [str(Path(path).resolve()) for path in args.paths] if args.intake else []
    workspace, label, error, home = None, "none", None, args.home
    try:
        home = home or default_home()
    except ProtectionError:
        home = None
    if home is not None:
        try:
            home.mkdir(parents=True, exist_ok=True)
            if not _claim(starting, home, "startup.lock", 120):
                return 1
            if not _claim(owner, home, "server.lock"):
                given = _handoff(home, args.intake, paths)
                if given is None and folder_job_running(home):
                    from ..messages import BULK_RUNNING
                    from .server import _default_language

                    text = BULK_RUNNING[_default_language()]
                    if args.no_window:
                        print(text, flush=True)
                    else:
                        starting.close()  # The message may stay open: never block another start with it.
                        tell(text)
                    return 1
                # A window that is closing answers nobody and frees the folder within seconds.
                if given is not None or not _claim(owner, home, "server.lock", _CLOSING_SECONDS):
                    return 0 if given else 1
            (home / INSTANCE).unlink(missing_ok=True)
        except OSError:
            return 1
    from .server import AppState, make_server, serve_until_idle

    try:
        if home is None:
            raise ProtectionError("VAULT_UNAVAILABLE")
        try:
            sandbox, label = find_sandbox()
        except Exception:
            raise ProtectionError("SANDBOX_UNAVAILABLE") from None
        workspace = Workspace(home, sandbox, session_limit=8)
    except ProtectionError as failure:
        error = failure.code
    except Exception:
        error = "VAULT_UNAVAILABLE"
    state = AppState(workspace, label, error, None if home is None else home / "settings.json", home=home)
    if paths and workspace is not None:
        try:
            state.add_intake(args.intake, paths)
        except ProtectionError:
            return 1
    server = make_server(state, args.port)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/#{state.token}"
    instance = None
    if home is not None:
        try:
            instance = _publish_instance(home, port, state.token, not args.no_window)
        except OSError:
            server.server_close()
            return 1
    try:
        if args.no_window:
            if sys.stdout is not None:
                print(url, flush=True)
        else:
            _show(url)
        starting.close()
        serve_until_idle(server, state)
    finally:
        if instance is not None:
            try:
                data = json.loads(instance.read_text(encoding="utf-8"))
                if data.get("pid") == os.getpid():
                    instance.unlink()
            except (OSError, ValueError):
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
