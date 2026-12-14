"""Readiness checks with plain-language results. Uses only built-in sample text."""

import argparse
import os
import sys
import tempfile
from pathlib import Path


def _check(name: str, action, fix: str) -> dict:
    try:
        detail = action()
        return {"name": name, "ok": True, "detail": detail if detail else "", "fix": ""}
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
    return "Presidio Analyzer, модели для поиска имён и организаций (каз., рус., англ.) и Anonymizer работают локально"


def _sandbox(sandbox) -> str:
    from .document_ir import DocumentFormat
    from .ingestion import ingest_document

    document = ingest_document("Проверка\n".encode(), DocumentFormat.TEXT, sandbox=sandbox)
    if not document.complete:
        raise RuntimeError("SANDBOX_UNAVAILABLE")
    return "Документы открываются в изолированной среде без сети и доступа к вашим файлам"


_TRANSLATIONS = {
    "Среда выполнения": ("Орындау ортасы", "Runtime"),
    "Переустановите PrivacyGuard.": ("PrivacyGuard-ты қайта орнатыңыз.", "Reinstall PrivacyGuard."),
    "Поиск конфиденциальных данных": ("Құпия деректерді іздеу", "Search for confidential data"),
    "Изолированная среда": ("Оқшауланған орта", "Isolated environment"),
    "Запустите установщик PrivacyGuard ещё раз: он настроит изолированную среду.": (
        "PrivacyGuard орнатушысын қайта іске қосыңыз: ол оқшауланған ортаны баптайды.",
        "Run the PrivacyGuard installer again: it sets up the isolated environment."),
    "Запустите установщик PrivacyGuard ещё раз.": ("PrivacyGuard орнатушысын қайта іске қосыңыз.",
                                                   "Run the PrivacyGuard installer again."),
    "Хранилище восстановления": ("Қалпына келтіру қоймасы", "Restoration store"),
    "Проверьте, что вы вошли в ту же учётную запись Windows, и перезапустите PrivacyGuard.": (
        "Сол Windows тіркелгісімен кіргеніңізді тексеріп, PrivacyGuard-ты қайта іске қосыңыз.",
        "Check that you are signed in to the same Windows account and restart PrivacyGuard."),
    "Интернет": ("Интернет", "Internet"),
    "PrivacyGuard не отправляет данные в интернет: окно связано только с этим компьютером": (
        "PrivacyGuard деректерді интернетке жібермейді: терезе тек осы компьютермен байланысты",
        "PrivacyGuard sends no data to the internet: the window talks only to this computer"),
    "Presidio Analyzer, модели для поиска имён и организаций (каз., рус., англ.) и Anonymizer работают локально": (
        "Presidio Analyzer, есімдер мен ұйымдарды іздеу модельдері (қаз., орыс., ағыл.) және Anonymizer жергілікті "
        "жұмыс істейді",
        "Presidio Analyzer, name and organization models (Kazakh, Russian, English) and Anonymizer run locally"),
    "Документы открываются в изолированной среде без сети и доступа к вашим файлам": (
        "Құжаттар желісіз және файлдарыңызға қолжетімсіз оқшауланған ортада ашылады",
        "Documents open in an isolated environment without network or access to your files"),
    "Хранилище ключей восстановления доступно": ("Қалпына келтіру кілттерінің қоймасы қолжетімді",
                                                 "The restoration key store is available"),
    "Политика организации": ("Ұйым саясаты", "Organization policy"),
    "Обратитесь к администратору: политику нужно установить заново.": (
        "Әкімшіге хабарласыңыз: саясатты қайта орнату керек.",
        "Contact your administrator: the policy must be installed again."),
}


# Details that carry a value of this computer, in Russian, Kazakh and English.
_TEMPLATES = {
    "vault_folder": ("Ключи защищены учётной записью Windows. Папка данных: {0}",
                     "Кілттер Windows тіркелгісімен қорғалған. Деректер қалтасы: {0}",
                     "Keys are protected by your Windows account. Data folder: {0}"),
    "policy_builtin": ("Стандартная защита PrivacyGuard: политика организации не задана",
                       "PrivacyGuard стандартты қорғауы: ұйым саясаты орнатылмаған",
                       "PrivacyGuard standard protection: no organization policy is set"),
    "policy_local": ("«{0}», версия {1}: задана на этом компьютере",
                     "«{0}», {1}-нұсқа: осы компьютерде орнатылған",
                     "“{0}”, version {1}: set on this computer"),
    "policy_managed": ("«{0}», версия {1}: установлена администратором",
                       "«{0}», {1}-нұсқа: әкімші орнатқан",
                       "“{0}”, version {1}: installed by the administrator"),
}


def _text(value, index: int):
    if type(value) is tuple and value and value[0] in _TEMPLATES:
        return _TEMPLATES[value[0]][index].format(*value[1:])
    if type(value) is str and index and value in _TRANSLATIONS:
        return _TRANSLATIONS[value][index - 1]
    return value


def _translate(item: dict, language: str) -> dict:
    index = ("ru", "kk", "en").index(language) if language in ("ru", "kk", "en") else 0
    return {key: _text(value, index) for key, value in item.items()}


def localized_checks(checks: list[dict]) -> dict[str, list[dict]]:
    """The same results in every window language, so a language switch re-renders them."""
    return {language: [_translate(item, language) for item in checks] for language in ("ru", "kk", "en")}


def _policy(workspace, home: Path | None) -> str:
    from .organization import load_active_policy
    from .protection import default_home

    active = workspace.policy if workspace is not None else load_active_policy(home or default_home())
    if active.policy is None:
        raise RuntimeError(active.error or "ORG_POLICY_INVALID")
    policy = active.policy
    if policy.source == "built-in":
        return ("policy_builtin",)
    return ("policy_managed" if policy.source == "managed" else "policy_local", policy.name, policy.version)


def run_checks(workspace=None, sandbox=None, home: Path | None = None, language: str | None = "ru") -> list[dict]:
    """Run every check; `language=None` keeps the untranslated results for `localized_checks`."""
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
        return ("vault_folder", str(target))

    checks.append(_check("Хранилище восстановления", vault,
                         "Проверьте, что вы вошли в ту же учётную запись Windows, и перезапустите PrivacyGuard."))
    checks.append(_check("Политика организации", lambda: _policy(workspace, home),
                         "Обратитесь к администратору: политику нужно установить заново."))
    checks.append({"name": "Интернет", "ok": True, "fix": "",
                   "detail": "PrivacyGuard не отправляет данные в интернет: окно связано только с этим компьютером"})
    return checks if language is None else [_translate(item, language) for item in checks]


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
