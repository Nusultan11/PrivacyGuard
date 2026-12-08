"""Find the isolated worker, start the loopback server and open the window."""

import json
import os
import shutil
import subprocess
import sys
import webbrowser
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
            data = json.loads(marker.read_text(encoding="utf-8"))
            if data.get("sandbox") == "appcontainer" and data.get("granted") is True:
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


def focus_window() -> None:
    """Bring an open PrivacyGuard window forward (Explorer started this process, so Windows allows it)."""
    if os.name != "nt":
        return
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
