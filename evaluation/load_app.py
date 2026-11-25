"""Application load measurement (synthetic fixture: time and resources only, never quality evidence).

Runs Workspace.analyze -> preview (first page) -> protect(reversible) -> restore on one generated CSV
of 28,000 rows x 4 columns in the configured isolated worker and prints one JSON line.

    $env:PRIVACYGUARD_RUNTIME = "<install dir>\\runtime"
    .\\.venv\\Scripts\\python.exe evaluation\\load_app.py [--rows 28000] [--kazakh]

`--kazakh` writes the surnames with a Kazakh letter, so the name model reads every name cell.
`--candidate DIR` replaces the packaged name model by an ONNX candidate (evaluation/onnx_ner.py)
for this process only (QR-07 criterion 4); `--sync` turns its background prefetch off.
"""

import argparse
import json
import tempfile
import time
from pathlib import Path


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=28_000)
    parser.add_argument("--kazakh", action="store_true", help="Kazakh surnames: the name model reads every name cell")
    parser.add_argument("--candidate", type=Path, default=None, help="ONNX candidate model directory")
    parser.add_argument("--scope", default="kazakh", help="candidate scope")
    parser.add_argument("--labels", default='{"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}')
    parser.add_argument("--threads", type=int, default=None, help="candidate intra-op threads")
    parser.add_argument("--sync", action="store_true", help="candidate without background prefetch")
    args = parser.parse_args()
    rows, surname = args.rows, ("Сейітова" if args.kazakh else "Тестов")

    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import Workspace

    candidate = None
    if args.candidate is not None:
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import onnx_ner
        from privacyguard import detection
        from privacyguard.detection_ner import model_digest

        digest = model_digest(args.candidate)
        started = time.perf_counter()
        options = {} if args.threads is None else {"threads": args.threads}
        model = onnx_ner.OnnxNerModel(args.candidate, digest, labels=json.loads(args.labels), scope=args.scope,
                                      **options)
        if args.sync:  # the adapter before background prefetch: one predict per document part
            def prefetch(texts, model=model):
                model.release()
                pending = [text for text in dict.fromkeys(texts) if model.applies_to(text)]
                if pending:
                    results = model.predict(pending)
                    model._local.steps = {text: (_Done(results), i) for i, text in enumerate(pending)}
            model.prefetch = prefetch
        candidate = {"sha256": digest, "scope": args.scope, "sync": args.sync,
                     "threads": args.threads or onnx_ner.THREADS,
                     "model_load_seconds": round(time.perf_counter() - started, 2)}
        detection.packaged_model = lambda: model

    lines = ["ФИО,Телефон,Почта,Сумма"] + [
        f"Клиент{i} {surname},+7 701 {i % 1000:03d} {i % 100:02d} 19,user{i}@example.kz,{1000 + i} KZT"
        for i in range(rows)
    ]
    blob = ("\n".join(lines) + "\n").encode("utf-8")
    sandbox, label = find_sandbox()
    # The scratch Vault and history are removed afterwards; nothing of the run stays on disk.
    with tempfile.TemporaryDirectory(prefix="pg-load-", ignore_cleanup_errors=True) as home:
        workspace = Workspace(Path(home), sandbox)
        result: dict = {"sandbox": label, "cells": (rows + 1) * 4, "bytes": len(blob), "kazakh": args.kazakh,
                        "candidate": candidate}

        def timed(key, work):
            start = time.perf_counter()
            value = work()
            result[key] = round(time.perf_counter() - start, 2)
            return value

        session = timed("analyze_seconds", lambda: workspace.analyze("load.csv", blob))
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
