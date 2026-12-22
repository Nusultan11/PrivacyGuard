"""Score V14 ONNX candidates through the mixed application pipeline on development cohorts."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import annotation  # noqa: E402
import provenance  # noqa: E402
import real_data  # noqa: E402
from doc_quality import evaluate_cohort  # noqa: E402
from kk_org_fusion import AI, ORG, application, measure  # noqa: E402
from kk_org_transfer_score import (  # noqa: E402
    E1, R2, REGRESSION, PreparedLineModel, diagnostics, read_release, variant_coverage,
)
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KAZAKH_LETTERS, MODEL_LABELS, MODEL_SCOPE, OnnxNerModel, RoutedNerModel, model_digest, packaged_model,
)
from privacyguard.policies import PolicyEngine  # noqa: E402


def load_development(directory: Path, data: bytes):
    _, digest = provenance.require_corpus_integrity(
        directory, allow_research=False, require_fresh=True, require_files=("development.jsonl",))
    domains = defaultdict(set)
    uncertain = set()
    for doc in annotation.release_rows(data, annotation.AI_FORMAT):
        for segment in doc.segments:
            for text in segment.text.split("\n"):
                domains[text].add(doc.domain)
        for index, _, _ in doc.uncertain:
            uncertain.update(doc.segments[index].text.split("\n"))
    groups = defaultdict(list)
    lines = []
    with (directory / "development.jsonl").open(encoding="utf-8") as stream:
        for row in map(json.loads, stream):
            dataset, text = row["dataset"], row["text"]
            if row.get("unknown") or row["annotation"]["coverage"] != "complete":
                continue
            if dataset == AI and (not row["annotation"].get("ai_verified") or text in uncertain
                                  or len(domains[text]) != 1):
                continue
            if dataset not in (AI, E1) and dataset not in REGRESSION:
                continue
            groups[dataset].append(len(lines))
            if dataset == AI:
                groups[next(iter(domains[text]))].append(len(lines))
            if (dataset in {AI, E1} and not KAZAKH_LETTERS.isdisjoint(text)
                    and any(char.isascii() and char.isalpha() for char in text)):
                groups["kk-with-latin"].append(len(lines))
            lines.append(row)
    if not {AI, E1, *REGRESSION} <= groups.keys():
        raise ValueError("missing eligible development cohort")
    return lines, groups, digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("corpus", "ai-release", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--r2-development", type=Path)
    parser.add_argument("--candidate", type=Path, action="append", default=[])
    parser.add_argument("--thresholds", type=str, default="0.70")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=4)
    args = parser.parse_args()

    thresholds = [float(x) for x in args.thresholds.split(",") if x.strip()]
    registry = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    rows, groups, corpus_digest = load_development(args.corpus, read_release(args.ai_release, registry[AI]))
    r2 = read_release(args.r2_development, registry[R2]) if args.r2_development else None
    person, org = packaged_model()
    v6f, non_kk = org._models
    texts = [row["text"] for row in rows]
    prepared_person = RoutedNerModel("PERSON", tuple(
        PreparedLineModel(model, texts, args.jobs) for model in person._models))
    prepared_non_kk = PreparedLineModel(non_kk, texts, args.jobs)

    report = {
        "git": real_data.git_state(),
        "host": platform.platform(),
        "corpus": corpus_digest,
        "script_sha256": provenance.file_sha256(Path(__file__)),
        "rule_inventory_sha256": real_data.rule_inventory(),
        "qualification": "development_only",
        "jobs": args.jobs,
        "runs": {},
    }

    specs = [("V6f", None, 0.70)]
    for cand in args.candidate:
        provenance.require_parent_integrity(cand, allow_research=True)
        for thr in thresholds:
            specs.append((f"{cand.parent.parent.name}@t{thr:.2f}", cand, thr))

    baseline = None
    for name, directory, thr in specs:
        if directory is None:
            model = v6f
            load_seconds = None
        else:
            started = time.perf_counter()
            model = OnnxNerModel(directory, model_digest(directory), labels=MODEL_LABELS,
                                 scope=MODEL_SCOPE, threshold=thr)
            load_seconds = time.perf_counter() - started
        started = time.perf_counter()
        lineup = person, RoutedNerModel(ORG, (model, non_kk))
        prepared = PreparedLineModel(model, texts, args.jobs)
        raw = [prepared.raw.get(text, []) for text in texts]
        cached_lineup = prepared_person, RoutedNerModel(ORG, (prepared, prepared_non_kk))
        sample = rows[::max(1, len(rows) // 256)]
        if application(sample, lineup) != application(sample, cached_lineup):
            raise ValueError(f"batched application replay mismatch for {name}")
        findings = application(rows, cached_lineup)
        if baseline is None:
            baseline = findings
        cohorts = {}
        for group, indices in groups.items():
            vals = [[source[i] for i in indices] for source in (rows, findings, raw, baseline)]
            cohorts[group] = {
                "ORGANIZATION": measure(vals[0], vals[1], ORG),
                "PERSON": measure(vals[0], vals[1], "PERSON"),
                "changed_non_organization": sum(
                    [s for s in a if s[2] != ORG] != [s for s in b if s[2] != ORG]
                    for a, b in zip(vals[1], vals[3], strict=True)),
                "diagnostics": diagnostics(model, *vals),
            }
        full_document = None
        if r2 is not None:
            engine = PolicyEngine(Detector(ner_model=lineup))
            full_document = evaluate_cohort(registry[R2], r2, engine)
            admissibility = full_document["admissibility"]
            admissibility["text_level_independent_allowed"] = False
            admissibility["disqualifications"].append("previously_scored_development_reference")
            full_document["suffix_variant_proxy"] = variant_coverage(registry[R2], r2, engine)
        report["runs"][name] = {
            "threshold": thr,
            "model_sha256": model.sha256,
            "research_load_seconds": load_seconds,
            "replay_seconds": time.perf_counter() - started,
            "line_cohorts": cohorts,
            "full_document_development_r2": full_document,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        kz = cohorts[E1]["ORGANIZATION"]
        ai_m = cohorts[AI]["ORGANIZATION"]
        r2_o = full_document["categories"]["ORGANIZATION"] if full_document else {}
        print(f"[{name}] E1={kz.get('residual', kz.get('residual_mentions'))} P={kz.get('precision', kz.get('overlap', {}).get('precision'))} | "
              f"E1-AI={ai_m.get('residual', ai_m.get('residual_mentions'))} P={ai_m.get('precision', ai_m.get('overlap', {}).get('precision'))} | "
              f"R2={r2_o.get('residual_mentions', r2_o.get('residual'))} P={r2_o.get('precision', r2_o.get('overlap', {}).get('precision'))}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
