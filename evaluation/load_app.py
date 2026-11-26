"""Application load measurement (synthetic fixtures: time and resources only, never quality evidence).

Runs Workspace.analyze -> preview (first page) -> protect(reversible) -> restore on one generated
document in the configured isolated worker and prints one JSON line.

    $env:PRIVACYGUARD_RUNTIME = "<install dir>\\runtime"
    .\\.venv\\Scripts\\python.exe evaluation\\load_app.py [--rows 28000] [--kazakh | --prose] [--jobs N]

Default fixture: a CSV of 28,000 rows x 4 columns. `--kazakh` writes the surnames with a Kazakh
letter, so the name model reads every name cell. `--prose` writes a TXT of mixed-length paragraphs
(1-20 sentences, Kazakh, Russian, English and mixed, every tenth paragraph repeated), so the model
reads long and short segments together. `--jobs N` analyzes N copies at once, as the window's two
job threads do. `--candidate DIR` replaces the packaged name model by an ONNX model directory
(`evaluation/onnx_ner.py`) or a spaCy pipeline directory for this process only (QR-07
criterion 4); `--sync` turns the ONNX background prefetch off.
"""

import argparse
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_KK = (
    "Кеше Астана қаласында өткен жиналысқа {a} қатысты.",
    "{a} «{o}» компаниясының директоры болып тағайындалды.",
    "Келісімшарт бойынша төлем мерзімі отыз күн деп белгіленді.",
    "Бұл құжатты {a} мен {b} бірлесіп дайындады.",
    "Есеп айына бір рет бухгалтерияға тапсырылады.",
    "Жоба туралы толық ақпаратты {o} өкілдері береді.",
)
_RU = (
    "Договор подписал генеральный директор {a}.",
    "Отчёт направлен в адрес {o} для согласования.",
    "Срок оплаты составляет тридцать календарных дней.",
)
_EN = (
    "The agreement was reviewed by {a} on behalf of {o}.",
    "Payment is due within thirty days of the invoice date.",
)
_NAMES = ("Ерлан Сапаров", "Әсел Нұрланқызы", "Дәурен Қасымов", "Гүлнар Төлегенова", "Иван Петров")
_ORGS = ("Алатау Құрылыс", "Жетісу Логистика", "Нұр Сервис", "Береке Агро")


def _rss_mb() -> float | None:
    try:
        import psutil
    except ImportError:
        return None
    return round(psutil.Process().memory_info().rss / 2**20)


class _Done:
    """A finished result in the shape `OnnxNerModel.artifacts` reads (for `--sync`)."""

    def __init__(self, value) -> None:
        self._value = value

    def result(self):
        return self._value

    def cancel(self) -> bool:
        return False


def _cpu_seconds() -> float:
    import os

    times = os.times()
    return round(times.user + times.system, 1)


def _csv(rows: int, kazakh: bool) -> tuple[str, bytes, dict]:
    surname = "Сейітова" if kazakh else "Тестов"
    lines = ["ФИО,Телефон,Почта,Сумма"] + [
        f"Клиент{i} {surname},+7 701 {i % 1000:03d} {i % 100:02d} 19,user{i}@example.kz,{1000 + i} KZT"
        for i in range(rows)
    ]
    blob = ("\n".join(lines) + "\n").encode("utf-8")
    return "load.csv", blob, {"cells": (rows + 1) * 4}


def _prose(paragraphs: int) -> tuple[str, bytes, dict]:
    """Paragraph i has 1-20 sentences; 3 of 5 paragraphs are Kazakh, 1 mixed, 1 Russian or English."""
    lines = []
    for i in range(paragraphs):
        if i % 10 == 9:
            lines.append(lines[i // 2])  # repeated value: the model reads it once per document part
            continue
        pool = (_KK, _KK, _KK, _KK + _RU + _EN, _RU if i % 2 else _EN)[i % 5]
        sentences = []
        for k in range(1 + (i * 37) % 20):
            n = i * 31 + k
            sentences.append(pool[n % len(pool)].format(a=f"{_NAMES[n % 5]}{i % 97 or ''}",
                                                        b=_NAMES[(n + 2) % 5], o=_ORGS[n % 4]))
        lines.append(" ".join(sentences))
    text = "\n".join(lines) + "\n"
    return "load.txt", text.encode("utf-8"), {"paragraphs": paragraphs, "characters": len(text)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=28_000, help="CSV rows, or paragraphs with --prose")
    fixture = parser.add_mutually_exclusive_group()
    fixture.add_argument("--kazakh", action="store_true", help="Kazakh surnames: the name model reads every name cell")
    fixture.add_argument("--prose", action="store_true", help="mixed-length multilingual paragraphs (TXT)")
    parser.add_argument("--jobs", type=int, default=1, help="documents analyzed at the same time")
    parser.add_argument("--candidate", type=Path, default=None, help="ONNX model or spaCy pipeline directory")
    parser.add_argument("--scope", default="kazakh", help="candidate scope")
    parser.add_argument("--labels", default='{"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}')
    parser.add_argument("--threads", type=int, default=None, help="candidate intra-op threads")
    parser.add_argument("--sync", action="store_true", help="candidate without background prefetch")
    parser.add_argument("--threshold", type=float, default=None, help="candidate confidence threshold")
    args = parser.parse_args()

    from privacyguard import detection, detection_ner
    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import Workspace

    import onnx_ner  # evaluation/, beside this script
    from onnx_ner import OnnxNerModel

    started = time.perf_counter()
    if args.candidate is not None and not (args.candidate / "model.onnx").is_file():
        model = detection_ner.NerModel(args.candidate, detection_ner.model_digest(args.candidate),
                                       labels=json.loads(args.labels), scope=args.scope)
        detection.packaged_model = lambda: model
    elif args.candidate is not None:
        options = {} if args.threads is None else {"threads": args.threads}
        model = OnnxNerModel(args.candidate, detection_ner.model_digest(args.candidate), labels=json.loads(args.labels),
                             scope=args.scope, threshold=args.threshold, **options)
        detection.packaged_model = lambda: model
    else:
        model = detection_ner.packaged_model()  # the shipped models (names, organizations)
    load_seconds = round(time.perf_counter() - started, 2)
    models = model if type(model) is tuple else (model,)
    if args.sync and isinstance(model, OnnxNerModel):  # one predict per document part, no background thread
        def prefetch(texts, model=model):
            model.release()
            pending = [text for text in dict.fromkeys(texts) if model.applies_to(text)]
            if pending:
                results = model.predict(pending)
                model._local.steps = {text: (_Done(results), i) for i, text in enumerate(pending)}
        model.prefetch = prefetch
    ner = {"sha256": "+".join(item.sha256 for item in models), "scope": models[0].scope,
           "candidate": args.candidate is not None,
           "threshold": args.threshold, "model_load_seconds": load_seconds}
    if isinstance(model, OnnxNerModel):
        ner.update(sync=args.sync, threads=args.threads or onnx_ner.THREADS)

    name, blob, shape = _prose(args.rows) if args.prose else _csv(args.rows, args.kazakh)
    sandbox, label = find_sandbox()
    # The scratch Vault and history are removed afterwards; nothing of the run stays on disk.
    with tempfile.TemporaryDirectory(prefix="pg-load-", ignore_cleanup_errors=True) as home:
        workspace = Workspace(Path(home), sandbox)
        result: dict = {"sandbox": label, "fixture": "prose" if args.prose else "csv", **shape, "bytes": len(blob),
                        "kazakh": args.kazakh, "jobs": args.jobs, "ner": ner}

        def timed(key, work):
            start = time.perf_counter()
            value = work()
            result[key] = round(time.perf_counter() - start, 2)
            return value

        if args.jobs == 1:
            session = timed("analyze_seconds", lambda: workspace.analyze(name, blob))
        else:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                sessions = timed("analyze_seconds", lambda: list(pool.map(
                    lambda _: workspace.analyze(name, blob), range(args.jobs))))
            session = sessions[0]
            result["same_items"] = len({len(item.items) for item in sessions}) == 1
        result["items"] = len(session.items)
        page = timed("preview_page_seconds", lambda: workspace.preview(session.session_id))
        result["preview_json_kb"] = round(len(json.dumps(page, ensure_ascii=False).encode()) / 1024)
        output = timed("protect_seconds", lambda: workspace.protect(session.session_id, reversible=True))
        restored = timed("restore_seconds", lambda: workspace.restore(output.name, output.content))
        result["restored_equal"] = restored.content == blob
        result["rss_mb"] = _rss_mb()
        result["process_cpu_seconds"] = _cpu_seconds()
        print(json.dumps(result, ensure_ascii=False))
        del workspace
    return 0 if result["restored_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
