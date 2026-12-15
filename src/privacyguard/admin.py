"""Administrator command line: install, show or remove the managed policy; content-free diagnostics.

    python -m privacyguard.admin install-policy --file policy.json [--sha256 HEX]   (elevated)
    python -m privacyguard.admin remove-policy                                       (elevated)
    python -m privacyguard.admin validate --file policy.json
    python -m privacyguard.admin show-policy
    python -m privacyguard.admin diagnostics [--output report.json]

`install-policy` writes `%ProgramData%\\PrivacyGuard\\policy.json` with a protected DACL (SYSTEM and
Administrators full control, Users read) so that the employees' PrivacyGuard trusts it
(`organization.trusted_location`). Intune, Configuration Manager or Group Policy scripts call the same
command as SYSTEM. Exit codes: 0 done, 1 refused or failed, 2 invalid policy, 5 not elevated.
"""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__
from .organization import PolicyError, default_managed_path, load_active_policy, parse_policy, trusted_location

EXIT_OK, EXIT_FAILED, EXIT_INVALID, EXIT_NOT_ELEVATED = 0, 1, 2, 5


def _elevated() -> bool:
    if os.name != "nt":
        return False
    import ctypes

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _protect_folder(folder: Path) -> None:
    """SYSTEM and Administrators full control, Users read and execute, set on the folder alone and
    inherited by its files; owned by Administrators.

    Before 1.22.1 one icacls call combined /grant:r with /setowner, which icacls refuses (exit 87), and
    its /T applied the inheritable grants to policy.json itself: a file takes no (OI)(CI) entry, so the
    file was left with an empty DACL that nobody, administrators included, could read."""
    commands = [[str(folder), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F",
                 "*S-1-5-32-545:(OI)(CI)RX"]]
    if any(folder.iterdir()):
        commands.append([str(folder / "*"), "/reset", "/T"])  # Files and folders inside inherit the folder's.
    commands.append([str(folder), "/setowner", "*S-1-5-32-544", "/T"])
    for arguments in commands:
        result = subprocess.run(["icacls.exe", *arguments, "/C", "/Q"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if result.returncode != 0:
            raise OSError("ACL")


def install_policy(raw: bytes, target: Path, *, secure: bool = True) -> dict:
    """Validate and atomically publish a deployable policy; returns its summary."""
    policy = parse_policy(raw, "managed")
    target.parent.mkdir(parents=True, exist_ok=True)
    if secure:
        _protect_folder(target.parent)
    temporary = target.with_name(target.name + ".new")
    with open(temporary, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
    if secure:
        _protect_folder(target.parent)
        if not trusted_location(target):
            raise OSError("UNTRUSTED")
    return {"policy_id": policy.policy_id, "version": policy.version, "digest": policy.digest,
            "profiles": list(policy.profiles), "dictionary_entries": policy.dictionary_entries,
            "patterns": policy.pattern_count}


def install_elevated(document: dict) -> int:
    """Ask Windows (UAC) to run `install-policy` for this document; returns the helper's exit code."""
    if os.name != "nt":
        return EXIT_FAILED
    import ctypes
    from ctypes import wintypes

    raw = json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8")
    parse_policy(raw, "managed")
    # The deployable document holds digests, never plain dictionary terms.
    handle, name = tempfile.mkstemp(prefix="PrivacyGuard-policy-", suffix=".json")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(raw)

        class ShellExecuteInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                        ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                        ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                        ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                        ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

        python = Path(sys.executable).with_name("python.exe")
        parameters = subprocess.list2cmdline(["-I", "-m", "privacyguard.admin", "install-policy", "--file", name,
                                              "--sha256", hashlib.sha256(raw).hexdigest()])
        info = ShellExecuteInfo(cbSize=ctypes.sizeof(ShellExecuteInfo), fMask=0x40, lpVerb="runas",
                                lpFile=str(python), lpParameters=parameters, nShow=0)
        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
            return ctypes.GetLastError() or EXIT_FAILED
        kernel = ctypes.windll.kernel32
        try:
            if kernel.WaitForSingleObject(info.hProcess, 180_000) != 0:
                return EXIT_FAILED
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            return code.value
        finally:
            kernel.CloseHandle(info.hProcess)
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass


def diagnostics(home: Path | None = None) -> dict:
    """Content-free state for support: versions, readiness, policy identity, counts. No names or values."""
    from .doctor import run_checks
    from .protection import default_home

    home = home or default_home()
    active = load_active_policy(home)
    policy = active.policy
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "version": __version__,
        "python": platform.python_version(), "windows": platform.version(), "elevated": _elevated(),
        "program": str(Path(sys.executable).resolve().parent.parent),
        "policy": None if policy is None else {"source": policy.source, "id": policy.policy_id,
                                               "version": policy.version, "digest": policy.digest,
                                               "profiles": list(policy.profiles),
                                               "dictionary_entries": policy.dictionary_entries,
                                               "patterns": policy.pattern_count},
        "policy_error": active.error, "managed_path": active.managed_path, "local_policy_allowed": active.local_allowed,
        "checks": [{"name": item["name"], "ok": item["ok"]} for item in run_checks(home=home, language="en")],
    }
    audit = home / "audit.db"
    if audit.exists():
        from .audit import AuditLog

        log = AuditLog(audit)
        report["audit"] = {**log.verify(), "report": log.report()}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="privacyguard.admin", description="PrivacyGuard administration")
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("install-policy")
    install.add_argument("--file", type=Path, required=True)
    install.add_argument("--sha256")
    commands.add_parser("remove-policy")
    validate = commands.add_parser("validate")
    validate.add_argument("--file", type=Path, required=True)
    commands.add_parser("show-policy")
    diag = commands.add_parser("diagnostics")
    diag.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if os.name == "nt" and sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "validate":
            policy = parse_policy(args.file.read_bytes(), "managed")
            print(json.dumps({"policy_id": policy.policy_id, "version": policy.version, "digest": policy.digest,
                              "profiles": list(policy.profiles)}, ensure_ascii=False))
            return EXIT_OK
        if args.command == "show-policy":
            active = load_active_policy(Path(tempfile.gettempdir()))
            print(json.dumps({"managed_path": active.managed_path, "error": active.error,
                              "policy": None if active.policy is None else {
                                  "id": active.policy.policy_id, "version": active.policy.version,
                                  "source": active.policy.source}}, ensure_ascii=False))
            return EXIT_OK if active.error is None else EXIT_FAILED
        if args.command == "diagnostics":
            data = json.dumps(diagnostics(), ensure_ascii=False, indent=1)
            if args.output:
                args.output.write_text(data, encoding="utf-8")
            else:
                print(data)
            return EXIT_OK
        target = default_managed_path()
        if target is None:
            return EXIT_FAILED
        if not _elevated():
            print("Run as administrator.", file=sys.stderr)
            return EXIT_NOT_ELEVATED
        if args.command == "remove-policy":
            target.unlink(missing_ok=True)
            return EXIT_OK
        raw = args.file.read_bytes()
        if args.sha256 and hashlib.sha256(raw).hexdigest() != args.sha256.lower():
            return EXIT_INVALID
        print(json.dumps(install_policy(raw, target), ensure_ascii=False))
        return EXIT_OK
    except PolicyError as error:
        print(error.code, file=sys.stderr)
        return EXIT_INVALID
    except OSError:
        print("ORG_POLICY_INSTALL_FAILED", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
