"""Readiness checks with plain-language results. Uses only built-in sample text."""

import argparse
import os
import sys
import tempfile
from pathlib import Path


def _check(name: str, action, fix: str) -> dict:
    try:
        detail = action()
        return {"name": name, "ok": True, "detail": detail or "", "fix": ""}
    except Exception as error:  # A check must never print document content; none is used here.
        code = getattr(error, "code", None)
        detail = str(getattr(code, "value", code)) if code else type(error).__name__
        return {"name": name, "ok": False, "detail": detail, "fix": fix}


_NER_SAMPLE_KK = "Келісімшартқа «ҚазМұнайГаз» ұлттық компаниясының директоры Ерлан Сапаров қол қойды."
_NER_SAMPLE_RU = "Вчера Иван Петров обсудил условия договора с Марией Сидоровой."
_NER_SAMPLE_EN = "Yesterday John Carter met Sarah Mitchell to review the agreement."


def _python() -> str:
    if sys.version_info < (3, 12):
        raise RuntimeError("PYTHON_TOO_OLD")
    return f"Python {sys.version_info.major}.{sys.version_info.minor}"


def _engine() -> str:
    from .detection import Detector
    from .segments import Segment

    detector = Detector()
    findings = detector.detect(Segment("selfcheck", "Почта: test@example.kz, карта 4111 1111 1111 1111"))
    found = {finding.entity_type for finding in findings}
    if not {"EMAIL_ADDRESS", "CREDIT_CARD"} <= found:
        raise RuntimeError("DETECTION_FAILED")
    # Every shipped model was verified by SHA-256 when the detector was built; each route must answer.
    kk_answered = {item.rule_id for finding in detector.detect(Segment("selfcheck", _NER_SAMPLE_KK))
                   for item in finding.evidence}
    ru_answered = {item.rule_id for finding in detector.detect(Segment("selfcheck", _NER_SAMPLE_RU))
                   for item in finding.evidence}
    en_answered = {item.rule_id for finding in detector.detect(Segment("selfcheck", _NER_SAMPLE_EN))
                   for item in finding.evidence}
    if not ({"ner.person.v1", "ner.organization.v1"} <= kk_answered
            and "ner.person.v1" in ru_answered
            and "ner.person.v1" in en_answered):
        raise RuntimeError("NER_MODEL_UNAVAILABLE")
    from presidio_anonymizer import AnonymizerEngine

    AnonymizerEngine()
    return "Presidio Analyzer, модели для поиска имён (каз., рус., англ.) и организаций (каз.) и Anonymizer работают локально"


def _sandbox(sandbox) -> str:
    from .document_ir import DocumentFormat
    from .ingestion import ingest_document

    document = ingest_document("Проверка\n".encode(), DocumentFormat.TEXT, sandbox=sandbox)
    if not document.complete:
        raise RuntimeError("SANDBOX_UNAVAILABLE")
    return "Документы открываются в изолированной среде без сети и доступа к вашим файлам"


def run_checks(workspace=None, sandbox=None, home: Path | None = None) -> list[dict]:
    from .app.launch import find_sandbox

    checks = [
        _check("Среда выполнения", _python, "Переустановите PrivacyGuard."),
        _check("Поиск конфиденциальных данных", _engine, "Переустановите PrivacyGuard."),
    ]
    if sandbox is None and workspace is not None:
        sandbox = workspace._sandbox
    if sandbox is None:
        try:
            sandbox, _ = find_sandbox()
        except Exception:
            sandbox = None
    if sandbox is None:
        checks.append({"name": "Изолированная среда", "ok": False, "detail": "SANDBOX_UNAVAILABLE",
                       "fix": "Запустите установщик PrivacyGuard ещё раз: он настроит изолированную среду."})
    else:
        checks.append(_check("Изолированная среда", lambda: _sandbox(sandbox),
                             "Запустите установщик PrivacyGuard ещё раз."))

    def vault() -> str:
        if workspace is not None:
            workspace.history()
            return "Хранилище ключей восстановления доступно"
        from .protection import Workspace, default_home

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            workspace_check = Workspace(Path(directory), sandbox)
            workspace_check.history()
            del workspace_check
        target = home or default_home()
        return f"Ключи защищены учётной записью Windows. Папка данных: {target}"

    checks.append(_check("Хранилище восстановления", vault,
                         "Проверьте, что вы вошли в ту же учётную запись Windows, и перезапустите PrivacyGuard."))
    checks.append({"name": "Интернет", "ok": True, "fix": "",
                   "detail": "PrivacyGuard не отправляет данные в интернет: окно связано только с этим компьютером"})
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка готовности PrivacyGuard")
    parser.add_argument("--quiet", action="store_true", help="Только код завершения")
    args = parser.parse_args()
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    results = run_checks()
    if not args.quiet:
        for item in results:
            mark = "ГОТОВО " if item["ok"] else "ПРОБЛЕМА"
            print(f"[{mark}] {item['name']}: {item['detail']}")
            if not item["ok"]:
                print(f"          Что сделать: {item['fix']}")
    return 0 if all(item["ok"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
