"""Find the isolated worker, start the loopback server and open the window."""

import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from contextlib import ExitStack
from pathlib import Path

RUNTIME_MARKER = "privacyguard-runtime.json"


def find_sandbox():
    """Return (sandbox, label). Installed runtime first, then explicit developer settings."""
    from ..ingestion import ParserSandbox, WindowsSandbox

    candidates = []
    if os.environ.get("PRIVACYGUARD_RUNTIME"):
        candidates.append(Path(os.environ["PRIVACYGUARD_RUNTIME"]))
    candidates.append(Path(sys.executable).resolve().parent)
    for runtime in candidates:
        marker = runtime / RUNTIME_MARKER
        if os.name == "nt" and marker.is_file():
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                continue  # A damaged installation has no usable isolated environment.
            if type(data) is dict and data.get("sandbox") == "appcontainer" and data.get("granted") is True:
                return WindowsSandbox(runtime), "appcontainer"
    image = os.environ.get("PRIVACYGUARD_PARSER_IMAGE")
    if image:
        return ParserSandbox(image), "docker"
    raise LookupError("SANDBOX_UNAVAILABLE")


def _edge() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            path = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if path.is_file():
                return str(path)
    return shutil.which("msedge")


def open_window(url: str, profile: Path) -> None:
    edge = _edge()
    if edge:
        profile.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-sync",
                          "--disable-background-networking", "--disable-component-update",
                          "--disable-features=Translate", "--window-size=1280,860"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    else:
        webbrowser.open(url)


def focus_window() -> bool:
    """Bring an open PrivacyGuard window forward (Explorer started this process, so Windows allows it)."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    user = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _parameter):
        length = user.GetWindowTextLengthW(handle)
        if length and user.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(length + 1)
            user.GetWindowTextW(handle, title, length + 1)
            if title.value.startswith("PrivacyGuard"):
                found.append(handle)
                return False
        return True

    user.EnumWindows(visit, 0)
    if found:
        user.ShowWindow(found[0], 9)  # SW_RESTORE
        user.SetForegroundWindow(found[0])
    return bool(found)


def folder_job_running(home: Path) -> bool:
    """Whether the folder command (`bulk`) holds this data folder, possibly for hours."""
    with ExitStack() as stack:
        return not _claim(stack, home, "bulk.lock")


def tell(text: str) -> None:
    """Show a message when there is no window to show it in."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "PrivacyGuard", 0x10040)  # MB_ICONINFORMATION | MB_SETFOREGROUND


def _claim(stack: ExitStack, home: Path, name: str, timeout: float = 0) -> bool:
    """A kernel lock scoped to this data folder. Process death releases it even before publication."""
    import errno

    handle = stack.enter_context((home / name).open("a+b"))
    handle.seek(0)
    deadline = time.monotonic() + timeout
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
