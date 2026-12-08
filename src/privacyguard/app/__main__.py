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
import urllib.request
from pathlib import Path

from .launch import find_sandbox, focus_window, open_window
from .server import AppState, make_server, serve_until_idle

INSTANCE = "instance.json"


def _handoff(home: Path, mode: str, paths: list[str]) -> bool:
    """Give the files to a running window; False when none answers."""
    try:
        data = json.loads((home / INSTANCE).read_text(encoding="utf-8"))
        port, token = int(data["port"]), str(data["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    body = json.dumps({"mode": mode, "paths": paths}).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/intake", data=body, method="POST", headers={
        "X-PrivacyGuard-Token": token, "Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=30) as response:
            if response.status != 200:
                return False
    except OSError:
        return False
    focus_window()
    return True


class _StartLock:
    """One starting window per Windows account: Explorer runs a verb once per selected file, so the
    first launch starts the window and the others wait, then hand their files to it."""

    def __init__(self) -> None:
        self._handle = None

    def acquire(self, seconds: float) -> bool:
        if os.name != "nt":
            return True
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.CreateMutexW.restype = ctypes.c_void_p
        self._handle = kernel.CreateMutexW(None, False, r"Local\PrivacyGuard.Start")
        if not self._handle:
            return True
        return kernel.WaitForSingleObject(ctypes.c_void_p(self._handle), int(seconds * 1000)) in (0, 0x80)

    def release(self) -> None:
        if self._handle:
            import ctypes

            ctypes.windll.kernel32.ReleaseMutex(ctypes.c_void_p(self._handle))
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            self._handle = None


def _publish_instance(home: Path, port: int, token: str) -> Path:
    path = home / INSTANCE
    temporary = path.with_name(INSTANCE + ".tmp")
    temporary.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid()}), encoding="utf-8")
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
    from ..protection import ProtectionError, Workspace, default_home

    paths = [str(Path(path).resolve()) for path in args.paths] if args.intake else []
    workspace, label, error, home = None, "none", None, args.home
    try:
        home = home or default_home()
    except ProtectionError:
        home = None
    if home is not None and paths and _handoff(home, args.intake, paths):
        return 0
    start = _StartLock()
    if paths and start.acquire(30) and home is not None and _handoff(home, args.intake, paths):
        start.release()  # Another launch finished starting the window while this one waited.
        return 0
    try:
        if home is None:
            raise ProtectionError("VAULT_UNAVAILABLE")
        sandbox, label = find_sandbox()
        workspace = Workspace(home, sandbox, session_limit=8)
    except LookupError:
        error = "SANDBOX_UNAVAILABLE"
    except ProtectionError as failure:
        error = failure.code
    except Exception:
        error = "VAULT_UNAVAILABLE"
    state = AppState(workspace, label, error, None if home is None else home / "settings.json", home=home)
    if paths and workspace is not None:
        try:
            state.add_intake(args.intake, paths)
        except ProtectionError:
            pass  # The window opens anyway; the person can choose the files again.
    server = make_server(state, args.port)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/#{state.token}"
    instance = None
    if home is not None and workspace is not None:
        try:
            instance = _publish_instance(home, port, state.token)
        except OSError:
            instance = None
    start.release()
    try:
        if args.no_window:
            if sys.stdout is not None:
                print(url, flush=True)
        else:
            base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard"
            open_window(url, base / "window")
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
