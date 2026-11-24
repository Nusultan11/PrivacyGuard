"""Application load measurement (synthetic fixture: time and resources only, never quality evidence).

Runs Workspace.analyze -> preview (first page) -> protect(reversible) -> restore on one generated CSV
of 28,000 rows x 4 columns in the configured isolated worker and prints one JSON line.

    $env:PRIVACYGUARD_RUNTIME = "<install dir>\\runtime"
    .\\.venv\\Scripts\\python.exe evaluation\\load_app.py [--rows 28000] [--kazakh]

`--kazakh` writes the surnames with a Kazakh letter, so the name model reads every name cell.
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=28_000)
    parser.add_argument("--kazakh", action="store_true", help="Kazakh surnames: the name model reads every name cell")
    args = parser.parse_args()
    rows, surname = args.rows, ("Сейітова" if args.kazakh else "Тестов")

    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import Workspace

    lines = ["ФИО,Телефон,Почта,Сумма"] + [
        f"Клиент{i} {surname},+7 701 {i % 1000:03d} {i % 100:02d} 19,user{i}@example.kz,{1000 + i} KZT"
        for i in range(rows)
    ]
    blob = ("\n".join(lines) + "\n").encode("utf-8")
    sandbox, label = find_sandbox()
    # The scratch Vault and history are removed afterwards; nothing of the run stays on disk.
    with tempfile.TemporaryDirectory(prefix="pg-load-", ignore_cleanup_errors=True) as home:
        workspace = Workspace(Path(home), sandbox)
        result: dict = {"sandbox": label, "cells": (rows + 1) * 4, "bytes": len(blob), "kazakh": args.kazakh}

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
        print(json.dumps(result, ensure_ascii=False))
        del workspace
    return 0 if result["restored_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
