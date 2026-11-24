"""Protect a document from code, restore it, and print what was hidden.

Run with the installed runtime so documents open in the AppContainer worker:

    "%LOCALAPPDATA%\\Programs\\PrivacyGuard\\runtime\\python.exe" -I examples\\protect_file.py contract.docx

Developers can point PRIVACYGUARD_RUNTIME at an installed runtime instead.
"""

import sys
import tempfile
from pathlib import Path


def protect(path: Path, home: Path, sandbox=None) -> Path:
    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import ProtectionError, Workspace
    from privacyguard.messages import explain

    workspace = Workspace(home, sandbox if sandbox is not None else find_sandbox()[0])
    try:
        session = workspace.analyze(path.name, path.read_bytes())
        for item in session.items.values():
            # Values are printed for the local developer only; never log them in services.
            print(f"{item.label:18} {item.confidence:6} x{len(item.occurrences)}")
        if not session.complete:
            print("Не проверено:", ", ".join(session.issues))
        output = workspace.protect(session.session_id, reversible=True)
        target = path.with_name(output.name)
        target.write_bytes(output.content)
        print(f"Сохранено: {target.name}, скрыто {output.summary['total']}")
        if output.record_id:
            restored = workspace.restore(output.name, output.content)
            print(f"Восстанавливается: {restored.summary['restored']} значений")
        return target
    except ProtectionError as error:
        explanation = explain(error.code)
        raise SystemExit(f"{explanation.title}. {explanation.action}") from None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Укажите путь к документу")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        protect(Path(sys.argv[1]), Path(directory))
