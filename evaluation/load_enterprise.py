"""Resource measurements for the enterprise functions (QR-10): dictionary compilation and matching,
detector time with and without an organization vocabulary, batch throughput in the isolated worker.

Inputs are generated word lists and synthetic text: this measures time and memory only and is never
recognition-quality evidence (QR-02). Run on one host and compare medians of interleaved repetitions:

    python evaluation/load_enterprise.py --out docs/quality/enterprise-1.15.0.json [--runtime <runtime>]
"""

import argparse
import json
import os
import platform
import random
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.organization import compile_source, parse_policy, template_source  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

LETTERS = "абвгдежзиклмнопрстуфхцчшэюяәғқңөұүі"


def _word(rng: random.Random) -> str:
    return "".join(rng.choice(LETTERS) for _ in range(rng.randint(4, 10))).capitalize()


def _source(terms: int, rng: random.Random) -> dict:
    source = template_source()
    categories = ("PERSON", "ORGANIZATION", "CORPORATE_PROJECT", "CORPORATE_TERM")
    seen, items = set(), []
    while len(items) < terms:
        term = " ".join(_word(rng) for _ in range(rng.randint(1, 3)))
        if term.casefold() not in seen:
            seen.add(term.casefold())
            items.append({"term": term, "category": categories[len(items) % 4], "forms": len(items) % 2 == 0})
    source["dictionary"]["terms"] = items
    return source


def _text(words: int, rng: random.Random, vocabulary: list[str]) -> str:
    lines, line = [], []
    for index in range(words):
        line.append(rng.choice(vocabulary) if vocabulary and index % 50 == 0 else _word(rng).lower())
        if len(line) >= 12:
            lines.append(" ".join(line) + ".")
            line = []
    return "\n".join(lines)


def measure_dictionaries(repeats: int) -> dict:
    rng = random.Random(15)
    results = {}
    for terms in (0, 1_000, 10_000, 50_000):
        source = _source(terms, rng)
        started = time.perf_counter()
        document = compile_source(source)
        compile_seconds = time.perf_counter() - started
        raw = json.dumps(document, ensure_ascii=False).encode()
        tracemalloc.start()
        started = time.perf_counter()
        policy = parse_policy(raw, "managed")
        load_seconds = time.perf_counter() - started
        load_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        vocabulary = [item["term"] for item in source["dictionary"]["terms"][:200]]
        text = _text(100_000, rng, vocabulary)
        segments = [Segment(f"s{index}", line) for index, line in enumerate(text.splitlines())]
        plain = Detector(ner_model=None)
        corporate = Detector(ner_model=None, corporate=policy.corporate) if policy.corporate else plain
        timings = {"rules": [], "rules_and_dictionary": []}
        for _ in range(repeats):
            for name, detector in (("rules", plain), ("rules_and_dictionary", corporate)):
                started = time.perf_counter()
                for segment in segments:
                    detector.scan(segment)
                timings[name].append(time.perf_counter() - started)
        results[str(terms)] = {
            "compile_seconds": round(compile_seconds, 3), "policy_bytes": len(raw),
            "load_seconds": round(load_seconds, 3), "load_peak_mib": round(load_peak / 2**20, 1),
            "text_words": 100_000, "segments": len(segments),
            "rules_median_seconds": round(statistics.median(timings["rules"]), 3),
            "with_dictionary_median_seconds": round(statistics.median(timings["rules_and_dictionary"]), 3),
            "ratio": round(statistics.median(timings["rules_and_dictionary"]) / statistics.median(timings["rules"]), 3),
        }
        print(terms, results[str(terms)], flush=True)
    return results


def measure_batch(runtime: Path, files: int) -> dict:
    """Protect `files` synthetic CSV tables one by one in the AppContainer worker, as a batch does."""
    from privacyguard.ingestion import WindowsSandbox
    from privacyguard.organization import BUILT_IN, ActivePolicy
    from privacyguard.protection import Workspace

    rng = random.Random(16)
    rows = "\n".join(f"{_word(rng)} {_word(rng)};+7 701 555 {index % 100:02d} {index % 90 + 10};"
                     f"user{index}@example.kz" for index in range(250))
    blob = ("ФИО;Телефон;Почта\n" + rows + "\n").encode("utf-8")
    with tempfile.TemporaryDirectory() as home:
        workspace = Workspace(Path(home), WindowsSandbox(runtime), policy=ActivePolicy(BUILT_IN, None, None, True))
        durations = []
        tracemalloc.start()
        for index in range(files):
            started = time.perf_counter()
            session = workspace.analyze(f"table{index}.csv", blob)
            workspace.protect(session.session_id, reversible=True)
            workspace.close(session.session_id)
            durations.append(time.perf_counter() - started)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        del workspace
    return {"files": files, "rows_per_file": 250, "median_seconds_per_file": round(statistics.median(durations), 3),
            "first_seconds": round(durations[0], 3), "last_seconds": round(durations[-1], 3),
            "python_heap_peak_mib": round(peak / 2**20, 1),
            "drift": round(statistics.median(durations[-5:]) / statistics.median(durations[:5]), 3)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--runtime", type=Path, default=os.environ.get("PRIVACYGUARD_RUNTIME"))
    parser.add_argument("--batch-files", type=int, default=30)
    args = parser.parse_args()
    report = {
        "schema": "privacyguard.load.enterprise.v1", "privacyguard": __version__,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": {"python": platform.python_version(), "machine": platform.machine(), "processor": platform.processor(),
                 "cpus": os.cpu_count()},
        "evidence": "resource measurement on generated inputs; not recognition quality (QR-02)",
        "dictionary": measure_dictionaries(args.repeats),
    }
    if args.runtime:
        report["batch_appcontainer"] = measure_batch(Path(args.runtime), args.batch_files)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
