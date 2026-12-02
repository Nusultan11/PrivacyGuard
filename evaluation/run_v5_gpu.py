"""End-to-end Kaggle T4 GPU driver for PrivacyGuard 1.6 multilingual NER v5 (QR-07, QR-13, QR-14).

Runs strictly on training + development splits (never reads any test part):
1. Optuna TPE hyperparameter tuning with label_smoothing=0.0 (calibrated probabilities).
2. Controlled QR-14 checkpoint-reuse check continuing from e5-small-l6-v4 checkpoint-seed0.
3. 3-seed confirmation (seeds 0, 1, 2) on the stronger development configuration.
4. ONNX export (int8-embeddings-per-row-latin-cyrillic), PyTorch parity, and concurrent route parity.
5. Integrated Detector development sweep (with tightened detection.v9 rules) + isolated header-word probe.
"""

import argparse
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

BASE_MODEL = "intfloat/multilingual-e5-small@6"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
ANCHOR_THRESHOLDS = {"PERSON": 0.80, "ORGANIZATION": 0.95}
V5_PREPARE_SOURCE_SHA256 = "b21346bc7c4b238146b1e3ed5cf9321dd0e46064a1ba7280ac2ed9ce5e0d90f0"
V5_DEVELOPMENT_SHA256 = "c0753007c34cd293b608ecae36e41c2e8e1fc8247782576bd787707ae30a6dc8"
V4_PARENT_SHA256 = "7db8a1ee66e1b31d6591e5dbdfe11a9ab721102a7707874a036590f4a1840a69"
PREPARE_V5_DEVELOPMENT = """
import sys
from pathlib import Path

import train_ner

real_data = train_ner.real_data
roles = real_data.EVALUATION_ROLES | {"development"}

def load_development(cache):
    registry = real_data.load_registry()
    if any(item["format"] in real_data.annotation.DOCUMENT_FORMATS for item in registry["datasets"]):
        raise RuntimeError("the frozen v5 register must use the original line-based leakage check")
    registry["datasets"] = [item for item in registry["datasets"] if roles.intersection(real_data.parts(item))]
    loaded = []
    for item, samples, partitions in real_data.registered_parts(registry, cache):
        selected = [(sample, part) for sample, part in zip(samples, partitions) if part in roles]
        loaded.append((item, [sample for sample, _ in selected], [part for _, part in selected]))
    return loaded

train_ner.load = load_development
train_ner.prepare(Path(sys.argv[1]), Path(sys.argv[2]))
"""
HEADER_PROBES = [
    "Итого", "Всего", "Сумма", "Договор", "Закон", "Дата", "Номер", "ФИО", "Телефон",
    "Адрес", "Компания", "Примечание", "Отчёт", "Total", "Summary", "Invoice", "Amount",
    "Жалпы", "Барлығы", "Сомасы", "Қорытынды",
]


def _run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def _best_dev_org_person(metrics: dict) -> dict:
    """Summarize key dev F1/precision across languages for decision logging."""
    out = {}
    for ds in ("factrueval-2016", "kaznerd-valid", "tab-echr-dev", "fewnerd-dev", "uner-en-ewt-dev", "btc-twitter", "wnut17-dev"):
        if ds in metrics:
            out[ds] = {
                cat: {"P": metrics[ds][cat]["precision"], "R": metrics[ds][cat]["recall"], "F1": metrics[ds][cat]["f1"]}
                for cat in ("PERSON", "ORGANIZATION") if cat in metrics[ds]
            }
    out["_calibration"] = metrics.get("_calibration")
    return out


def score_v4_parent(corpus: Path, checkpoint: Path, prepare_source: Path, output: Path) -> None:
    """Measure the unmodified PyTorch parent on the exact v5 development lines."""
    import provenance
    import torch
    from train_transformer import encode, objective, predict, read, score
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    if not torch.cuda.is_available():
        raise SystemExit("CUDA is required for the parent comparison")
    origin = provenance.load(checkpoint)
    provenance.require_deployable(origin)
    if origin["artifact"]["sha256"] != V4_PARENT_SHA256:
        raise SystemExit("the PyTorch checkpoint differs from the registered v4 parent")
    if provenance.file_sha256(prepare_source) != V5_PREPARE_SOURCE_SHA256:
        raise SystemExit("the preparation source differs from the verified Kaggle archive")
    development = corpus / "development.jsonl"
    if not development.is_file():
        corpus.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pg-v5-prepare-", dir=corpus.parent) as temporary:
            root = Path(temporary) / "source"
            prepared = Path(temporary) / "corpus"
            root.mkdir()
            with tarfile.open(prepare_source) as archive:
                archive.extractall(root, filter="data")
            pythonpath = os.pathsep.join(str(root / name) for name in ("src", "evaluation"))
            subprocess.run(
                [sys.executable, "-c", PREPARE_V5_DEVELOPMENT, str(prepared), str(corpus.parent / "cache")],
                cwd=root, env={**os.environ, "PYTHONPATH": pythonpath}, check=True,
            )
            rebuilt = prepared / "development.jsonl"
            if provenance.file_sha256(rebuilt) != V5_DEVELOPMENT_SHA256:
                raise SystemExit("rebuilt development lines differ from the frozen v5 corpus")
            rebuilt.replace(development)
    if provenance.file_sha256(development) != V5_DEVELOPMENT_SHA256:
        raise SystemExit("rebuilt development lines differ from the frozen v5 corpus")
    rows = read(development)
    tokenizer = AutoTokenizer.from_pretrained(checkpoint, local_files_only=True)
    model = AutoModelForTokenClassification.from_pretrained(checkpoint, local_files_only=True).to("cuda")
    features = encode(tokenizer, rows)
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    metrics = score(rows, predict(model, tokenizer, rows, features, "cuda", batch_size=128))
    report = {"split": "development", "rows": len(rows), "development_sha256": V5_DEVELOPMENT_SHA256,
              "prepare_source_archive_sha256": V5_PREPARE_SOURCE_SHA256,
              "checkpoint_weights_sha256": V4_PARENT_SHA256, "device": torch.cuda.get_device_name(0),
              "cuda": torch.version.cuda, "torch": torch.__version__,
              "predict_seconds": round(time.monotonic() - started, 3),
              "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated(),
              "objective": round(objective(metrics), 4), "metrics": metrics}
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")


def compare_prepared(corpus: Path, model_dirs: dict[str, Path], output: Path, *,
                     latin_organization_threshold: float | None = None) -> None:
    """Score the same prepared development lines with production and the candidate detector routes."""
    import error_analysis
    import paired_bootstrap
    import provenance
    import real_data
    from privacyguard.detection import Detector
    from privacyguard.detection_ner import (
        MODEL_DIR, MODEL_SHA256, NerModel, OnnxNerModel, RoutedNerModel, model_digest, packaged_model,
    )

    record, failures = provenance.corpus_of(corpus)
    if not record or failures:
        raise SystemExit(f"prepared corpus could not be verified: {failures}")
    inventory = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    cohorts = defaultdict(list)
    with (corpus / "development.jsonl").open(encoding="utf-8") as lines:
        for index, line in enumerate(lines):
            row = json.loads(line)
            cohorts[row["dataset"]].append((index, (row["text"], row["spans"])))
    declared = {item["id"]: item for item in record["datasets"] if item["parts"]["development"]}
    if set(cohorts) != set(declared) or any(
            len(rows) != declared[name]["parts"]["development"] or
            "development" not in real_data.parts(inventory[name]) or
            inventory[name]["sha256"] != declared[name]["sha256"] for name, rows in cohorts.items()):
        raise SystemExit("prepared development parts differ from their registered sources")

    detectors = {"rules": (Detector(ner_model=None), None), "production": (Detector(), None)}
    thresholds = ANCHOR_THRESHOLDS if latin_organization_threshold is None else {
        "ORGANIZATION": latin_organization_threshold
    }
    scope = "non_kazakh" if latin_organization_threshold is None else "latin"
    base_person, org_kk = packaged_model()
    person_kk = NerModel(MODEL_DIR, MODEL_SHA256) if latin_organization_threshold is None else None
    for name, path in model_dirs.items():
        checkpoint = provenance.of_directory(path)
        provenance.require_deployable(checkpoint)
        digest = model_digest(path)
        multi = OnnxNerModel(path, digest, labels={category: category for category in thresholds},
                             scope=scope, threshold=thresholds)
        person = RoutedNerModel("PERSON", (person_kk, multi)) if person_kk is not None else base_person
        models = (person, RoutedNerModel("ORGANIZATION", (org_kk, multi)))
        detectors[name] = Detector(ner_model=models), digest

    shingles = real_data.repository_shingles()
    comparisons = {}
    reports = {}
    for variant, (detector, digest) in detectors.items():
        results = {}
        for name, rows in sorted(cohorts.items()):
            item = inventory[name]
            mapped = {**item, "labels": {label: label for label in item["labels"].values()}}
            results[name] = real_data.evaluate(mapped, b"", detector, shingles, "development", mode="mixed",
                                               per_sample=True, prepared_development=rows)
        reports[variant] = {
            "detector_ner_sha256": detector.ner_model_sha256,
            "artifact_sha256": digest,
            "results": results,
            "errors": error_analysis.analyze(corpus, detector, include_partial=True),
        }
        for baseline in ("rules", "production", "v4"):
            if baseline not in reports or baseline == variant:
                continue
            compared = {}
            for name, result in results.items():
                previous = reports[baseline]["results"][name]
                if result["scored_positions_sha256"] != previous["scored_positions_sha256"]:
                    raise ValueError("prepared development cohorts differ")
                compared[name] = {
                    label: paired_bootstrap.compare(previous["per_sample"][label], rows, 2000, 0)
                    for label, rows in result["per_sample"].items() if any(row[0] or row[1] for row in rows)
                }
            comparisons[f"{variant}-vs-{baseline}"] = compared
    for report in reports.values():
        for result in report["results"].values():
            result.pop("per_sample")
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"split": "development", "policy": real_data.POLICY_VERSION,
              "rule_inventory_sha256": real_data.rule_inventory(),
              "corpus_provenance_sha256": provenance.file_sha256(corpus / provenance.FILE),
              "corpus_development_sha256": record["files"]["development.jsonl"],
              "candidate_thresholds": thresholds, "candidate_scope": scope,
              "variants": reports, "paired_overlap": comparisons}
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")


def integrated_dev_sweep(corpus_dir: Path, model_dir: Path) -> dict:
    """Run integrated Detector (v9 rules + candidate ONNX + Kazakh spaCy) on development.jsonl."""
    import provenance
    from privacyguard.detection import Detector
    from privacyguard.detection_ner import (
        MODEL_DIR, MODEL_LABELS, MODEL_SHA256, ORG_MODEL_DIR, ORG_MODEL_LABELS, ORG_MODEL_SHA256,
        NerModel, OnnxNerModel, RoutedNerModel, model_digest,
    )
    from privacyguard.segments import Segment

    try:
        provenance.require_corpus_integrity(corpus_dir, allow_research=True, require_fresh=False,
                                            require_files=("development.jsonl",))
        provenance.require_parent_integrity(model_dir, allow_research=True)
    except provenance.ProvenanceError as exc:
        raise SystemExit(f"integrated dev sweep blocked by provenance gate: {exc}") from None
    digest = model_digest(model_dir)
    # 1. Isolated header-word probe at threshold 0.0
    raw_model = OnnxNerModel(
        model_dir, digest, labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
        scope="all", threshold=0.0, threads=4, workers=1,
    )
    probe_preds = raw_model.predict(HEADER_PROBES)
    header_scores = {
        w: [(lbl, round(sc, 4)) for _, _, lbl, sc in ms]
        for w, ms in zip(HEADER_PROBES, probe_preds) if ms
    }

    # 2. Load dev rows once and cache raw ONNX predictions + rules-only findings + Kazakh spaCy findings
    with open(corpus_dir / "development.jsonl", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    texts = [r["text"] for r in rows]
    all_onnx = raw_model.predict(texts)

    # Precompute standalone ONNX sweep (0.50 .. 0.96) for PERSON and ORGANIZATION
    thresholds = (0.50, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.88, 0.90, 0.92, 0.94, 0.96)
    ner_sweep = {}
    for t in thresholds:
        ner_sweep[f"{t:.2f}"] = {}
        by_ds = defaultdict(lambda: defaultdict(Counter))
        for row, ms in zip(rows, all_onnx):
            ds = row["dataset"]
            for cat in ("PERSON", "ORGANIZATION"):
                gold = [(s, e) for s, e, lbl in row["spans"] if lbl == cat]
                pred = [(s, e) for s, e, lbl, sc in ms if lbl == cat and sc >= t]
                c = by_ds[ds][cat]
                c["gold"] += len(gold)
                c["pred"] += len(pred)
                c["tp_g"] += sum(any(ps < e and s < pe for ps, pe in pred) for s, e in gold)
                c["tp_p"] += sum(any(ps < e and s < pe for s, e in gold) for ps, pe in pred)
                c["exact"] += len(set(gold) & set(pred))
        for ds, cats in sorted(by_ds.items()):
            ner_sweep[f"{t:.2f}"][ds] = {}
            for cat, c in sorted(cats.items()):
                p = c["tp_p"] / c["pred"] if c["pred"] else None
                r = c["tp_g"] / c["gold"] if c["gold"] else None
                f1 = 2 * p * r / (p + r) if p and r else 0.0
                ner_sweep[f"{t:.2f}"][ds][cat] = {
                    "gold": c["gold"], "pred": c["pred"],
                    "P": round(p, 4) if p is not None else None,
                    "R": round(r, 4) if r is not None else None,
                    "F1": round(f1, 4),
                    "exact_P": round(c["exact"] / c["pred"], 4) if c["pred"] else None,
                }

    # 3. Integrated Detector sweep on dev (rules v9 + Kazakh spaCy + candidate ONNX non_kazakh)
    # Test 6 candidate threshold pairs (PERSON, ORGANIZATION) on development.jsonl
    person_kk = NerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS)
    org_kk = NerModel(ORG_MODEL_DIR, ORG_MODEL_SHA256, labels=ORG_MODEL_LABELS)
    cand_configs = [
        ("non_kazakh_p80_o80", "non_kazakh", {"PERSON": 0.80, "ORGANIZATION": 0.80}),
        ("non_kazakh_p80_o85", "non_kazakh", {"PERSON": 0.80, "ORGANIZATION": 0.85}),
        ("non_kazakh_p80_o90", "non_kazakh", {"PERSON": 0.80, "ORGANIZATION": 0.90}),
        ("non_kazakh_p80_o92", "non_kazakh", {"PERSON": 0.80, "ORGANIZATION": 0.92}),
        ("non_kazakh_p85_o90", "non_kazakh", {"PERSON": 0.85, "ORGANIZATION": 0.90}),
        ("all_p80_o85", "all", {"PERSON": 0.80, "ORGANIZATION": 0.85}),
    ]
    integrated = {}
    for cname, scope, thr in cand_configs:
        multi = OnnxNerModel(
            model_dir, digest, labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
            scope=scope, threshold=thr, threads=4, workers=1,
        )
        if scope == "non_kazakh":
            models = (
                RoutedNerModel("PERSON", (person_kk, multi)),
                RoutedNerModel("ORGANIZATION", (org_kk, multi)),
            )
        else:
            models = (multi,)
        det = Detector(ner_model=models)
        det.prefetch([Segment("d", t) for t in texts])
        by_ds = defaultdict(lambda: defaultdict(Counter))
        for row in rows:
            ds = row["dataset"]
            findings = det.detect(Segment("d", row["text"]), language="mixed")
            for cat in ("PERSON", "ORGANIZATION"):
                gold = [(s, e) for s, e, lbl in row["spans"] if lbl == cat]
                pred = [(f.start, f.end) for f in findings if f.entity_type == cat]
                c = by_ds[ds][cat]
                c["gold"] += len(gold)
                c["pred"] += len(pred)
                c["tp_g"] += sum(any(ps < e and s < pe for ps, pe in pred) for s, e in gold)
                c["tp_p"] += sum(any(ps < e and s < pe for s, e in gold) for ps, pe in pred)
                c["covered"] += sum(any(f.start <= s and e <= f.end for f in findings) for s, e in gold)
                c["exact"] += len(set(gold) & set(pred))
        det.release()
        integrated[cname] = {}
        for ds, cats in sorted(by_ds.items()):
            integrated[cname][ds] = {}
            for cat, c in sorted(cats.items()):
                p = c["tp_p"] / c["pred"] if c["pred"] else None
                r = c["tp_g"] / c["gold"] if c["gold"] else None
                f1 = 2 * p * r / (p + r) if p and r else 0.0
                integrated[cname][ds][cat] = {
                    "gold": c["gold"], "pred": c["pred"],
                    "P": round(p, 4) if p is not None else None,
                    "R": round(r, 4) if r is not None else None,
                    "F1": round(f1, 4),
                    "protected_fully": round(c["covered"] / c["gold"], 4) if c["gold"] else None,
                }
    return {
        "model_sha256": digest,
        "header_probe_scores": header_scores,
        "standalone_ner_sweep": ner_sweep,
        "integrated_dev_sweep": integrated,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--v4-checkpoint", type=Path)
    parser.add_argument("--score-v4-prepare-source", type=Path,
                        help="score the v4 parent using the hash-pinned v5 preparation source archive")
    parser.add_argument("--compare-development", nargs="+", metavar="NAME=ONNX_DIR",
                        help="compare ONNX artifacts with rules and production on the prepared development lines")
    parser.add_argument("--latin-organization-threshold", type=float,
                        help="keep the shipped PERSON model and screen only Latin-script organizations")
    parser.add_argument("--tune-receipt", type=Path,
                        help="reuse the verified tune.json of a completed v5 Optuna stage")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tune-trials", type=int, default=5)
    parser.add_argument("--tune-timeout", type=int, default=3600)
    args = parser.parse_args()

    threshold = args.latin_organization_threshold
    if threshold is not None and (not args.compare_development or not 0 <= threshold <= 1):
        parser.error("--latin-organization-threshold requires --compare-development and a probability")
    if args.score_v4_prepare_source:
        if args.compare_development or args.v4_checkpoint is None:
            parser.error("the v4 parent baseline requires its checkpoint and an exclusive scoring mode")
        args.out.mkdir(parents=True, exist_ok=True)
        score_v4_parent(args.data, args.v4_checkpoint, args.score_v4_prepare_source,
                        args.out / "v4-parent-pytorch.json")
        return 0
    if args.compare_development:
        models = {}
        for value in args.compare_development:
            name, _, path = value.partition("=")
            if not name or not path or not Path(path).is_dir() or name in {"rules", "production", *models}:
                parser.error("--compare-development expects unique NAME=ONNX_DIR entries")
            models[name] = Path(path)
        compare_prepared(args.data, models, args.out / "prepared-comparison.json",
                         latin_organization_threshold=threshold)
        return 0
    if args.v4_checkpoint is None or not args.v4_checkpoint.is_dir():
        parser.error("the registered v4 checkpoint directory is required")

    started = time.time()
    args.out.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    # 1. Optuna tuning (label_smoothing=0.0, balanced Russian complete vs partial)
    tune_receipt = args.tune_receipt
    if tune_receipt is None:
        tune_out = args.out / "tune"
        _run([
            py, "evaluation/train_transformer.py", "tune",
            "--model", BASE_MODEL, "--revision", REVISION,
            "--data", str(args.data), "--out", str(tune_out),
            "--include-partial", "--partial-weight", "0.25",
            "--complete-ru-repeat", "25", "--max-partial-per-dataset", "25000",
            "--trials", str(args.tune_trials), "--max-epochs", "3",
            "--no-label-smoothing", "--journal", "--timeout", str(args.tune_timeout),
        ])
        tune_receipt = tune_out / "tune.json"
    tune_report = json.loads(tune_receipt.read_text(encoding="utf-8"))
    if (tune_report.get("model"), tune_report.get("revision")) != (BASE_MODEL, REVISION):
        raise SystemExit("the Optuna receipt belongs to a different base model or revision")
    best_trial = tune_report.get("best")
    if not best_trial or not best_trial.get("params"):
        raise SystemExit("the Optuna stage produced no complete trial")
    best_params = {**best_trial["params"], "label_smoothing": 0.0}
    best_fresh_obj = best_trial["value"]

    # 2. Controlled QR-14 checkpoint-reuse check from v4 checkpoint-seed0
    cont_params = {
        "learning_rate": 3e-5,
        "batch_size": best_params.get("batch_size", 32),
        "epochs": 2,
        "warmup": 0.1,
        "weight_decay": best_params.get("weight_decay", 0.01),
        "dropout": best_params.get("dropout", 0.1),
        "o_weight": best_params.get("o_weight", 1.5),
        "label_smoothing": 0.0,
    }
    cont_out = args.out / "continue-v4"
    _run([
        py, "evaluation/train_transformer.py", "train",
        "--model", BASE_MODEL, "--revision", REVISION,
        "--init-checkpoint", str(args.v4_checkpoint),
        "--data", str(args.data), "--out", str(cont_out),
        "--include-partial", "--partial-weight", "0.25",
        "--complete-ru-repeat", "25", "--max-partial-per-dataset", "25000",
        "--params", json.dumps(cont_params),
        "--seeds", "0",
    ])
    cont_report = json.loads((cont_out / "train.json").read_text(encoding="utf-8"))
    cont_obj = cont_report["runs"]["0"]["objective"]
    # Prefer v4 continuation only if it strictly improves dev objective over fresh tuned model
    use_v4_init = cont_obj > best_fresh_obj + 0.002

    # 3. 3-seed confirmation on the winning recipe
    train_out = args.out / "train"
    final_params = cont_params if use_v4_init else best_params
    train_cmd = [
        py, "evaluation/train_transformer.py", "train",
        "--model", BASE_MODEL, "--revision", REVISION,
        "--data", str(args.data), "--out", str(train_out),
        "--include-partial", "--partial-weight", "0.25",
        "--complete-ru-repeat", "25", "--max-partial-per-dataset", "25000",
        "--params", json.dumps(final_params),
        "--seeds", "0", "1", "2",
    ]
    if use_v4_init:
        train_cmd += ["--init-checkpoint", str(args.v4_checkpoint)]
    _run(train_cmd)

    # 4. Export ONNX (int8-embeddings-per-row-latin-cyrillic) & parity check
    export_out = args.out / "export"
    _run([
        py, "evaluation/train_transformer.py", "export",
        "--checkpoint", str(train_out / "checkpoint-seed0"),
        "--base-model", BASE_MODEL,
        "--data", str(args.data), "--out", str(export_out),
        "--quantization", "int8-embeddings-per-row-latin-cyrillic",
    ])
    onnx_dir = export_out / "int8-embeddings-per-row-latin-cyrillic"
    parity_out = args.out / "parity"
    _run([
        py, "evaluation/train_transformer.py", "parity",
        "--data", str(args.data), "--out", str(parity_out),
        "--checkpoint-dirs", str(onnx_dir),
    ])
    prov = subprocess.run([py, "evaluation/provenance.py", "show", str(onnx_dir)],
                          capture_output=True, text=True, check=True).stdout
    (args.out / "provenance-show.json").write_text(prov, encoding="utf-8", newline="\n")

    # 5. Integrated Detector development sweep + isolated header probe
    dev_sweep = integrated_dev_sweep(args.data, onnx_dir)
    (args.out / "dev-integrated-sweep.json").write_text(
        json.dumps(dev_sweep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    train_report = json.loads((train_out / "train.json").read_text(encoding="utf-8"))
    summary = {
        "model": BASE_MODEL, "revision": REVISION,
        "tune_best_objective": best_fresh_obj,
        "tune_completed_trials": sum(trial["state"] == "COMPLETE" for trial in tune_report["trials"]),
        "continue_v4_objective": cont_obj,
        "selected_recipe": "continue-v4" if use_v4_init else "fresh-tuned",
        "final_params": final_params,
        "seed_objectives": {s: r["objective"] for s, r in train_report["runs"].items()},
        "seed0_dev_summary": _best_dev_org_person(train_report["runs"]["0"]["metrics"]),
        "header_probe_scores": dev_sweep["header_probe_scores"],
        "wall_seconds": round(time.time() - started, 1),
    }
    (args.out / "v5-summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
