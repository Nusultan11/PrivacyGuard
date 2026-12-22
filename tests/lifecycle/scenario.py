"""Installed-lifecycle qualification data (ROADMAP 5 and 9), run by an installed PrivacyGuard runtime.

    runtime\\python.exe -I scenario.py create   --dir DIR [--home HOME] [--policy]
    runtime\\python.exe -I scenario.py verify   --dir DIR [--home HOME] [--version X.Y.Z] [--previous]
    runtime\\python.exe -I scenario.py smoke    --dir DIR [--home HOME]
    runtime\\python.exe -I scenario.py employee --dir DIR --expect EXPECT.json
    python scenario.py policies --dir DIR                   (source checkout on the import path)
    runtime\\python.exe -I scenario.py install-elevated --dir DIR --expect POLICY.json
    runtime\\python.exe -I scenario.py trust --dir DIR --expect PATH   (why a policy location is trusted or not)
    runtime\\python.exe -I scenario.py folder-storage --dir DIR   (DIR on a small volume of its own: it is filled up)

`create` writes representative records with one version; `verify` checks them with another (upgrade,
repair, rollback, reinstall after uninstall). `employee` runs as a standard Windows account against a
machine-scope installation and its managed policy. Every text is fictional (functional evidence only,
QR-02). Receipts written to DIR hold record identifiers, counts and codes, never values.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

TERM = "Северный Ветер"
TEXT = ("Договор поставки ДОГ-2026/14 по проекту Северный Ветер.\n"
        "Менеджер: Айгерим Сапарова\nТелефон: +7 701 555 01 19\n"
        "E-mail: aigerim.saparova@example.kz\nIBAN: KZ86125KZT5004100100\n")
REVOKED_TEXT = "Сотрудник: Кузнецов Сергей Иванович, телефон +7 702 555 22 33.\n"
IRREVERSIBLE_TEXT = "Ответственный: Нурлан Жумабеков, e-mail nurlan.zhumabekov@example.kz.\n"
CSV = ("ФИО;Телефон;Город\r\nСапарова Айгерим;+7 701 555 01 19;Алматы\r\n"
       "Кузнецов Сергей Иванович;+7 702 555 22 33;Астана\r\n").encode("utf-8")
SETTINGS = {"theme": "dark", "language": "kk", "profile": "hr"}
VALUES = ("Айгерим", "Сапарова", "Кузнецов", "aigerim.saparova", "555 01 19", "KZ86125KZT5004100100")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class Failure(Exception):
    pass


def check(condition: bool, name: str) -> None:
    if not condition:
        raise Failure(name)


def docx(text: str) -> bytes:
    paragraphs = "".join(f'<w:p><w:r><w:t xml:space="preserve">{line}</w:t></w:r></w:p>' for line in text.splitlines())
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{paragraphs}<w:sectPr/></w:body></w:document>',
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return stream.getvalue()


def docx_text(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    return "\n".join("".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)) for p in re.findall(r"<w:p>.*?</w:p>", xml))


FILES = {"note.txt": TEXT.encode("utf-8"), "staff.csv": CSV, "contract.docx": docx(TEXT)}


def home_of(value: str | None) -> Path:
    from privacyguard.protection import default_home

    return Path(value) if value else default_home()


def workspace(home: Path):
    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import Workspace

    sandbox, label = find_sandbox()
    check(label == "appcontainer", "sandbox_appcontainer")
    return Workspace(home, sandbox)


def code_of(call) -> str | None:
    from privacyguard.protection import ProtectionError

    try:
        call()
    except ProtectionError as error:
        return error.code
    return None


def policy_document(version: int, *, restore: str = "all") -> dict:
    """A fictional organization policy: a project dictionary, a contract pattern, mandatory names."""
    from privacyguard.organization import compile_source, template_source

    source = template_source()
    source.update({"policy_id": "pgqa", "name": "ТОО «Тестовая организация»", "version": version,
                   "restore": {"mode": restore}})
    source["dictionary"]["salt"] = "0" * 31 + "1"
    source["dictionary"]["terms"] = [{"term": TERM, "category": "CORPORATE_PROJECT", "forms": True}]
    source["patterns"] = [{"id": "contract", "name": "Договор", "category": "CORPORATE_ID",
                           "regex": r"ДОГ-\d{4}/\d{2}"}]
    for profile in source["profiles"]:
        profile["categories"]["PERSON"] = "mandatory"
    return compile_source(source)


def found_types(session) -> set[str]:
    return {item.entity_type for item in session.items.values()}


def create(args) -> dict:
    import privacyguard
    from privacyguard.audit import AuditLog
    from privacyguard.organization import local_policy_path, write_policy

    home = home_of(args.home)
    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    if args.policy:
        write_policy(local_policy_path(home), policy_document(1))
    ws = workspace(home)
    receipt = {"version": privacyguard.__version__, "records": {}}
    session = ws.analyze_text(TEXT)
    types = found_types(session)
    check({"PERSON", "PHONE_NUMBER", "EMAIL_ADDRESS"} <= types, "create_text_findings")
    if args.policy:
        check("CORPORATE_PROJECT" in types and "CORPORATE_ID" in types, "create_policy_findings")
    output = ws.protect(session.session_id, reversible=True)
    text = output.content.decode("utf-8")
    check(not any(value in text for value in VALUES), "create_text_protected")
    (out / "protected-text.txt").write_bytes(output.content)
    receipt["records"]["text"] = output.record_id
    for name, blob in FILES.items():
        session = ws.analyze(name, blob)
        output = ws.protect(session.session_id, reversible=True)
        (out / f"protected-{name}").write_bytes(output.content)
        check(output.record_id is not None, f"create_record_{name}")
        receipt["records"][name] = output.record_id
    session = ws.analyze_text(REVOKED_TEXT)
    output = ws.protect(session.session_id, reversible=True)
    (out / "protected-revoked.txt").write_bytes(output.content)
    ws.revoke(output.record_id)
    receipt["records"]["revoked"] = output.record_id
    session = ws.analyze_text(IRREVERSIBLE_TEXT)
    check(ws.protect(session.session_id, reversible=False).record_id is None, "create_irreversible")
    settings = home / "settings.json"
    settings.write_text(json.dumps(SETTINGS), encoding="utf-8")
    receipt["settings_sha256"] = hashlib.sha256(settings.read_bytes()).hexdigest()
    receipt["history"] = len(ws.history())
    receipt["policy"] = bool(args.policy)
    receipt["policy_digest"] = getattr(ws.policy.policy, "digest", None)
    receipt["audit"] = AuditLog(home / "audit.db").verify()
    check(receipt["audit"]["ok"], "create_audit_chain")
    (out / "expect.json").write_text(json.dumps(receipt, indent=1), encoding="utf-8")
    return receipt


def verify(args) -> dict:
    import privacyguard
    from privacyguard.app.server import _load_settings
    from privacyguard.audit import AuditLog

    home = home_of(args.home)
    out = Path(args.dir)
    expect = json.loads((out / "expect.json").read_text(encoding="utf-8"))
    check(not args.version or privacyguard.__version__ == args.version, "verify_version")
    ws = workspace(home)
    records = expect["records"]
    states = {entry["id"]: entry["state"] for entry in ws.history()}
    check(all(states.get(records[key]) == "active" for key in records if key != "revoked"), "verify_records_active")
    check(states.get(records["revoked"]) == "revoked", "verify_record_revoked")
    check(len(states) >= expect["history"], "verify_history_kept")
    check(getattr(ws.policy.policy, "digest", None) == expect["policy_digest"], "verify_policy_kept")
    session = ws.analyze_text(TEXT)
    check({"CORPORATE_PROJECT", "CORPORATE_ID"} <= found_types(session) or not expect["policy"],
          "verify_policy_applied")
    ws.close(session.session_id)

    protected = (out / "protected-text.txt").read_text(encoding="utf-8")
    first = code_of(lambda: ws.restore_text(protected, records["text"]))
    receipt = {"version": privacyguard.__version__, "unconfirmed_text": first}
    # Records released before 1.20 carry no marker: restoration asks to confirm the chosen record.
    check(first in (None, "RESTORE_RECORD_UNVERIFIED"), "verify_text_restore_code")
    restored, count = ws.restore_text(protected, records["text"], confirmed=True)
    check(restored == TEXT and count > 0, "verify_text_restored")
    for name, original in FILES.items():
        blob = (out / f"protected-{name}").read_bytes()
        check(ws.find_record(blob) == records[name], f"verify_find_{name}")
        result = ws.restore(f"protected-{name}", blob).content
        same = docx_text(result) == docx_text(original) if name.endswith(".docx") else result == original
        check(same, f"verify_file_{name}")
    revoked = (out / "protected-revoked.txt").read_text(encoding="utf-8")
    receipt["revoked"] = code_of(lambda: ws.restore_text(revoked, records["revoked"], confirmed=True))
    check(receipt["revoked"] == "AUTH_SCOPE_INVALID", "verify_revoked_refused")

    settings = home / "settings.json"
    check(hashlib.sha256(settings.read_bytes()).hexdigest() == expect["settings_sha256"], "verify_settings_file")
    check(_load_settings(settings) == SETTINGS, "verify_settings_read")
    audit = AuditLog(home / "audit.db").verify()
    check(audit["ok"] and audit["entries"] >= expect["audit"]["entries"], "verify_audit_chain")
    if not args.previous:
        session = ws.analyze_text(TEXT)
        output = ws.protect(session.session_id, reversible=True)
        restored, _ = ws.restore_text(output.content.decode("utf-8"))  # Found by its marker alone.
        check(restored == TEXT, "verify_new_round_trip")
    receipt.update({"history": len(states), "audit_entries": audit["entries"]})
    return receipt


def smoke(args) -> dict:
    """First launch after a clean installation: readiness and a round trip of every simple format."""
    import privacyguard
    from privacyguard.doctor import run_checks

    home = home_of(args.home)
    checks = run_checks(home=home, language="en")
    check(all(item["ok"] for item in checks),
          "smoke_self_check:" + ",".join(f"{item['name']}={item['detail']}" for item in checks if not item["ok"]))
    ws = workspace(home)
    for name, original in FILES.items():
        session = ws.analyze(name, original)
        check(session.complete, f"smoke_complete_{name}")
        output = ws.protect(session.session_id, reversible=True)
        result = ws.restore(output.name, output.content).content
        same = docx_text(result) == docx_text(original) if name.endswith(".docx") else result == original
        check(same, f"smoke_round_trip_{name}")
    image = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    check(code_of(lambda: ws.analyze("photo.png", image)) == "IMAGE_UNSUPPORTED", "smoke_image_refused")
    return {"version": privacyguard.__version__, "checks": len(checks)}


def denied(action) -> bool:
    try:
        action()
    except PermissionError:
        return True
    except OSError as error:
        return getattr(error, "winerror", None) == 5
    return False


def employee(args) -> dict:
    """A standard account: the managed policy is in force and nothing protected can be changed."""
    import winreg

    import privacyguard
    from privacyguard.doctor import run_checks
    from privacyguard.organization import load_active_policy, local_policy_path, write_policy

    expect = json.loads(Path(args.expect).read_text(encoding="utf-8"))
    home = home_of(args.home)
    runtime = Path(sys.executable).resolve().parent
    program = runtime.parent
    package = runtime / "Lib" / "site-packages" / "privacyguard"
    managed = Path(os.environ["ProgramData"]) / "PrivacyGuard" / "policy.json"
    receipt = {"version": privacyguard.__version__, "user_is_admin": bool(__import__("ctypes").windll.shell32.IsUserAnAdmin())}
    check(not receipt["user_is_admin"], "employee_standard_user")
    active = load_active_policy(home)
    receipt["policy_error"] = active.error
    if expect.get("error"):
        check(active.error == expect["error"], "employee_policy_error_code")
        ws = workspace(home)
        receipt["analysis"] = code_of(lambda: ws.analyze_text(TEXT))
        check(receipt["analysis"] == expect["error"], "employee_analysis_stopped")
        return receipt
    policy = active.policy
    check(active.error is None and policy is not None and policy.source == "managed", "employee_policy_managed")
    check(policy.policy_id == expect["policy_id"] and policy.version == expect["version"], "employee_policy_identity")
    # A personal policy never replaces the managed one.
    write_policy(local_policy_path(home), policy_document(99))
    check(load_active_policy(home).policy.version == expect["version"], "employee_local_policy_ignored")
    checks = run_checks(home=home, language="en")
    check(all(item["ok"] for item in checks),
          "employee_self_check:" + ",".join(f"{item['name']}={item['detail']}" for item in checks if not item["ok"]))

    ws = workspace(home)
    session = ws.analyze_text(TEXT)
    check({"CORPORATE_PROJECT", "CORPORATE_ID", "PERSON"} <= found_types(session), "employee_policy_findings")
    person = frozenset(item.item_id for item in session.items.values() if item.entity_type == "PERSON")
    receipt["keep_mandatory"] = code_of(lambda: ws.protect(session.session_id, kept=person, reversible=True))
    check(receipt["keep_mandatory"] == "REVIEW_LOCKED", "employee_mandatory_enforced")
    output = ws.protect(ws.analyze_text(TEXT).session_id, reversible=True)
    text = output.content.decode("utf-8")
    check(not any(value in text for value in VALUES) and TERM not in text, "employee_protected")
    if expect["restore"] == "none":
        receipt["restore"] = code_of(lambda: ws.restore_text(text))
        check(receipt["restore"] == "RESTORE_FORBIDDEN", "employee_restore_forbidden")
    else:
        check(ws.restore_text(text)[0] == TEXT, "employee_restore")

    probe = package / "pgqa-probe.py"
    module = package / "__init__.py"
    receipt["denied"] = {
        "create_program_file": denied(lambda: probe.write_bytes(b"x")),
        "change_program_file": denied(lambda: open(module, "ab").close()),
        "delete_program_file": denied(module.unlink),
        "change_managed_policy": denied(lambda: open(managed, "ab").close()),
        "create_policy_file": denied(lambda: (managed.parent / "other.json").write_bytes(b"{}")),
        "delete_managed_policy": denied(managed.unlink),
        "machine_policy_key": denied(lambda: winreg.CreateKeyEx(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\PrivacyGuard", 0, winreg.KEY_SET_VALUE)),
    }
    check(all(receipt["denied"].values()), "employee_changes_denied")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    removal = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                              str(program / "uninstall.ps1"), "-Scope", "Machine"], capture_output=True)
    receipt["uninstall_exit"] = removal.returncode
    check(removal.returncode == 1641 and module.is_file(), "employee_uninstall_refused")
    return receipt


def write_policies(args) -> dict:
    """Deployable policies for the machine-scope checks, with what an employee should then see."""
    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    for version, restore in ((1, "all"), (2, "none")):
        document = policy_document(version, restore=restore)
        (out / f"policy-v{version}.json").write_text(json.dumps(document, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
        (out / f"expect-v{version}.json").write_text(json.dumps(
            {"policy_id": document["policy_id"], "version": version, "restore": restore}), encoding="utf-8")
    (out / "expect-untrusted.json").write_text(json.dumps({"error": "ORG_POLICY_UNTRUSTED"}), encoding="utf-8")
    return {"policies": 2}


def trust(args) -> dict:
    """Why a managed policy location is or is not trusted: owners and the write rights of other accounts."""
    from privacyguard import organization

    path = Path(args.expect)
    chain = []
    for depth, item in enumerate([path, *path.parents]):
        if not item.exists():
            continue
        owner, aces = organization._security(item)
        rights = organization._FILE_WRITE if depth == 0 else organization._FOLDER_REPLACE
        chain.append({"path": str(item), "owner": owner, "untrusted": [
            [sid, hex(mask), hex(flags)] for kind, flags, mask, sid in aces or []
            if kind == 0 and not flags & 0x08 and mask & rights and sid not in organization._TRUSTED_SIDS
            and sid != organization._CREATOR_OWNER]})
    return {"trusted": organization.trusted_location(path), "chain": chain}


def install_elevated(args) -> dict:
    """The window's «Установить для всех» path: the UAC helper run by `admin.install_elevated`."""
    from privacyguard import admin

    document = json.loads(Path(args.expect).read_text(encoding="utf-8"))
    code = admin.install_elevated(document)
    check(code == 0, "install_elevated_exit")
    return {"exit": code}


def fill_volume(path: Path) -> None:
    """Take every free byte of the volume, as another program could at any moment."""
    with open(path, "wb", buffering=0) as handle:
        size = 64 * 1024 * 1024
        while size >= 512:
            try:
                handle.write(bytes(size))
            except OSError:
                size //= 2


def folder_storage(args) -> dict:
    """The folder command (ROADMAP 10) while its disk fills up for real: the source, the copies, the Vault, the
    history and the job journal share the volume. Copies saved before stay, none is partial, and the same command
    completes the job once there is space again. The second job runs without the 256 MB reserve, so that writes
    themselves fail."""
    import shutil
    from collections import Counter

    out, count = Path(args.dir), 24
    subprocess.run(["icacls", str(out), "/inheritance:r", "/grant:r", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F",
                    os.environ["USERNAME"] + ":(OI)(CI)F"], check=True, capture_output=True)
    (out / "profile").mkdir()
    environment = dict(os.environ, LOCALAPPDATA=str(out / "profile"))
    receipt = {}
    for name, reserve in (("reserve", ""), ("exhausted", "bulk.MIN_FREE = 0; ")):
        source, copies, filler = out / f"{name}-in", out / f"{name}-out", out / "filler.bin"
        for index in range(count):
            folder = source / f"{index % 4}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{index:02}.txt").write_text(TEXT + f"Ref {name} {index}\n" * 1500, encoding="utf-8",
                                                      newline="\n")
        copies.mkdir()
        code = f"from privacyguard.app import bulk; {reserve}raise SystemExit(bulk.main())"
        command = [sys.executable, "-I", "-c", code, str(source), "--save-to", str(copies), "--language", "en",
                   "--workers", "2"]
        with subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, text=True) as child:
            lines = []
            for line in child.stdout:
                lines.append(line.strip())
                if line.startswith(f"3/{count} "):
                    fill_volume(filler)
        free = shutil.disk_usage(out).free
        states = Counter(line.split()[1] for line in lines if re.match(rf"\d+/{count} ", line))
        check(child.returncode == 1 and states["Saved"] < count, f"folder_{name}_stopped")
        before = {path.name: path.read_bytes() for path in copies.iterdir() if path.suffix == ".txt"}
        check(len(before) >= states["Saved"] >= 3, f"folder_{name}_kept")
        filler.unlink(missing_ok=True)
        done = subprocess.run(command, env=environment, capture_output=True, text=True)
        resumed = Counter(line.split()[1] for line in done.stdout.splitlines() if re.match(rf"\d+/{count} ", line))
        after = {path.name: path.read_bytes() for path in copies.iterdir()}
        check(done.returncode == 0 and resumed["Rechecked"] >= len(before), f"folder_{name}_resumed")
        check(before.items() <= after.items() and set(after) == {f"{i:06}.txt" for i in range(1, count + 1)},
              f"folder_{name}_copies")
        order = sorted(range(count), key=lambda index: (index % 4, index))
        for number, index in enumerate(order, 1):
            text = after[f"{number:06}.txt"].decode("utf-8")
            check(text.endswith(f"Ref {name} {index}\n") and not any(value in text for value in VALUES),
                  f"folder_{name}_mapping")
        receipt[name] = {"free_bytes": free, "stopped": dict(states), "resumed": dict(resumed), "reason": lines[-3:]}
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("create", "verify", "smoke", "employee", "policies", "install-elevated",
                                            "trust", "folder-storage"))
    parser.add_argument("--dir", required=True)
    parser.add_argument("--home")
    parser.add_argument("--policy", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--previous", action="store_true")
    parser.add_argument("--expect")
    args = parser.parse_args()
    receipt_path = Path(args.dir) / f"receipt-{args.command}.json"
    Path(args.dir).mkdir(parents=True, exist_ok=True)
    try:
        receipt = {"create": create, "verify": verify, "smoke": smoke, "employee": employee,
                   "policies": write_policies, "install-elevated": install_elevated, "trust": trust,
                   "folder-storage": folder_storage}[args.command](args)
        receipt["ok"] = True
    except Failure as failure:
        receipt = {"ok": False, "failed": str(failure)}
    except Exception as error:  # A receipt names the failure type only, never content.
        receipt = {"ok": False, "failed": type(error).__name__, "code": getattr(error, "code", None)}
        if isinstance(error, ImportError):  # Module and library names only, never document content.
            receipt["module"] = error.name
            receipt["message"] = str(error)[:300]
    receipt_path.write_text(json.dumps(receipt, indent=1), encoding="utf-8")
    print(json.dumps(receipt))
    return 0 if receipt["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
