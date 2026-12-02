"""Run research jobs in a hosted Colab runtime (QR-13): the frozen Russian NER plan, or one job.

    colab_run.py job NAME [--root /content/privacyguard-jobs] -- COMMAND ...

`job` runs COMMAND from the verified source bundle in `/content`, with `@OUT` replaced by
`ROOT/NAME`, `@ROOT` by ROOT (outputs of earlier jobs) and `@CACHE` by the dataset cache. An
existing job folder is resumed (each attempt is logged and recorded); `environment.json`
records the provider, Python, GPU, pip environment digest, source, command, time and exit code.
The Colab CLI (`colab upload`, `colab exec`, `colab download`) moves the bundle and results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "privacyguard-code.bin"
PYTHON = (3, 13, 16)
LOCK = ROOT / "evaluation" / "colab-requirements.txt"
MINILM = "microsoft/Multilingual-MiniLM-L12-H384", "6e8c1ec6b4ec4e3fc6eb7d2cd834fcd582b61daf"
DISTILBERT = "distilbert/distilbert-base-multilingual-cased", "45c032ab32cc946ad88a166f7cb282f58c753c2e"
FACT, WIKI, LAW = "factrueval-2016", "wikiner-ru-wp3", "ruslawod-11"
RU_SOURCES = {FACT, WIKI, LAW}
CORPORA = {"full": RU_SOURCES, "fact": {FACT}, "wiki": {FACT, WIKI}, "law": {FACT, LAW}}
SCREEN = {"fact": "fact", "wiki": "wiki", "law": "law", "minilm2": "full", "minilm3": "full",
          "distilbert": "full"}
LABELS = '{"PERSON":"PERSON","ORGANIZATION":"ORGANIZATION"}'
DEVELOPMENT = (FACT, "kaznerd-valid", "tab-echr-dev", "uner-en-ewt-dev", "btc-twitter", "wnut17-dev")
GPU_STAGES = set(SCREEN) | {"tune", "seed0", "seed1", "seed2"}
STAGES = ("audit", "prepare", "baselines", "spacy", *SCREEN, "tune", "seed0", "seed1", "seed2", "export")


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".pending")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def prepare_bundle(directory: Path) -> None:
    from kaggle_run import _pins, build_archive

    status = subprocess.check_output(["git", "status", "--porcelain", "--", "src", "evaluation",
                                      "installer/requirements.lock"], cwd=ROOT, text=True)
    if status.strip():
        raise SystemExit("Commit the source and configuration before creating the Colab bundle.")
    pins = [line for line in LOCK.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    if not set(_pins()) <= set(pins):
        raise SystemExit("Update the Colab package lock to match the product detection pins.")
    source, info = build_archive()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ARCHIVE).write_bytes(source)
    write(directory / "bundle.json", {**info, "archive_sha256": digest(directory / ARCHIVE),
                                      "python": list(PYTHON), "packages": pins})


def hosted_colab() -> None:
    if not os.environ.get("COLAB_RELEASE_TAG") or not Path("/content").is_dir():
        raise SystemExit("This command requires a hosted Google Colab runtime.")


def verify_work(work: Path) -> None:
    if work.resolve().is_relative_to(ROOT) or not work.resolve().is_relative_to("/content"):
        raise SystemExit("Use a Colab work directory under /content outside the source tree.")


def corpus_receipts(work: Path) -> dict:
    records = {}
    for name in CORPORA:
        directory = work / "corpora" / name
        receipt = read(directory / "prepare-receipt.json")
        record = read(directory / "provenance.json")
        for part in ("training", "development", "auxiliary"):
            for suffix in ("jsonl", "spacy"):
                if digest(directory / f"{part}.{suffix}") != receipt[f"{part}_{suffix}_sha256"]:
                    raise SystemExit(f"Prepared corpus changed: {name}/{part}.{suffix}")
        if digest(directory / "provenance.json") != receipt["provenance_sha256"]:
            raise SystemExit(f"Prepared provenance changed: {name}")
        records[name] = {"receipt": receipt, "provenance": record}
    for part in ("training", "development"):
        if len({r["receipt"][f"{part}_jsonl_sha256"] for r in records.values()}) != 1:
            raise SystemExit(f"The ablation corpora have different complete-label {part} cohorts.")
    return records


def commands(stage: str, work: Path) -> list[list[str]]:
    cache = ["--cache", str(work / "cache")]
    dest = work / stage
    corpora = work / "corpora"
    registry = read(ROOT / "evaluation" / "datasets.json")["datasets"]
    fixed = {d["id"] for d in registry if d["language"] != "ru" and d.get("deployable_training")}
    train = "train_transformer.py"
    result = ["--output", str(dest / "development.json")]
    development = ["real_data.py", *cache, "--split", "development", "--language-mode", "mixed",
                   "--only", *DEVELOPMENT]
    if stage == "audit":
        return [["data_audit.py", *cache, "--output", str(dest)]]
    if stage == "prepare":
        return [
            command
            for name, sources in CORPORA.items()
            for command in (
                ["train_ner.py", "prepare", *cache, "--work", str(corpora / name),
                 "--training-budget", "kk=8000", "en=8000",
                 *[value for key in sorted(fixed | sources) for value in ("--training-dataset", key)]],
                ["data_audit.py", "--corpus", str(corpora / name), "--output", str(dest / name)],
            )
        ]
    if stage == "baselines":
        return [[*development, "--ner", model, "--output", str(dest / f"{model}.json")]
                for model in ("none", "packaged")]
    if stage == "spacy":
        settings = ["--work", str(dest), "--data", str(corpora / "full")]
        return [
            ["train_ner.py", "train", *settings, "--include-partial", "--seed", "0",
             "--override=--training.max_steps=10000", "--override=--training.eval_frequency=500"],
            ["train_ner.py", "package", *settings, "--target", str(dest / "package")],
            ["provenance.py", "show", str(dest / "package")],
            [*development, *result, "--ner", str(dest / "package"), "--ner-scope", "all",
             "--ner-labels", LABELS],
        ]
    if stage in SCREEN:
        model, revision = DISTILBERT if stage == "distilbert" else MINILM
        model += "@2" if stage == "minilm2" else "" if stage == "distilbert" else "@3"
        partial = [] if stage == "fact" else ["--include-partial"]
        return [[train, "screen", "--data", str(corpora / SCREEN[stage]), "--out", str(dest),
                 "--models", model, "--revision", revision, "--epochs", "1", *partial]]
    if stage in {"tune", "seed0", "seed1", "seed2", "export"}:
        screen_scores = {}
        for name in ("minilm2", "minilm3", "distilbert"):
            report = read(work / name / "screen.json")
            model, measurement = next(iter(report["results"].items()))
            scores = [m["f1"] or 0.0 for m in measurement["metrics"][FACT].values() if m["gold"]]
            screen_scores[model] = sum(scores) / len(scores)
        model = max(screen_scores, key=screen_scores.get)
        common = [train, stage if stage in {"tune", "export"} else "train",
                  "--data", str(corpora / "full"), "--out", str(dest)]
        revision = MINILM[1] if model.startswith(MINILM[0]) else DISTILBERT[1]
        model_options = ["--model", model, "--revision", revision, "--include-partial"]
        if stage == "tune":
            return [[*common, *model_options, "--objective-dataset", FACT,
                     "--journal", "--max-epochs", "3", "--trials", "6", "--trial-chunk", "1"]]
        if stage.startswith("seed"):
            params = read(work / "tune" / "tune.json")["best"]["params"]
            return [[*common, *model_options, "--params", json.dumps({**params, "objective_dataset": FACT}),
                     "--seeds", stage[-1]]]
        checkpoint = work / "seed0" / "checkpoint-seed0"
        candidate = dest / "int8"
        return [
            [*common, "--checkpoint", str(checkpoint), "--base-model", model.split("@")[0],
             "--quantization", "fp32", "int8"],
            ["provenance.py", "show", str(candidate)],
            [*development, *result, "--ner", str(candidate), "--ner-scope", "cyrillic",
             "--ner-labels", LABELS],
            ["error_analysis.py", "--corpus", str(corpora / "full"), "--ner", str(candidate),
             "--ner-labels", LABELS, "--ner-scope", "cyrillic", "--include-partial",
             "--output", str(dest / "errors.json")],
        ]
    raise ValueError(stage)


def development_selection(work: Path) -> dict:
    """Apply the predeclared development screen to both integrated candidates."""
    def by_dataset(report):
        return {row["dataset"]: row for row in report["results"]}

    rules = by_dataset(read(work / "baselines" / "none.json"))
    shipped = by_dataset(read(work / "baselines" / "packaged.json"))
    results = {}
    for stage, relative, parity in (
        ("spacy", "package", 1.0),
        ("export", "int8", read(work / "export" / "export.json")["variants"]["int8"]["parity_share"]),
    ):
        report = read(work / stage / "development.json")
        findings = by_dataset(report)
        failures = []
        if not report["lineage"]["deployable"]:
            failures.append("lineage")
        if parity < 0.99:
            failures.append("runtime-parity")
        for baseline_name, baseline in (("rules", rules), ("shipped", shipped)):
            for dataset in sorted(baseline):
                if dataset not in findings or baseline[dataset]["samples"] != findings[dataset]["samples"]:
                    failures.append(f"{baseline_name}/{dataset}/cohort")
                    continue
                for category in ("PERSON", "ORGANIZATION"):
                    if category not in baseline[dataset]["metrics"]:
                        continue
                    a = baseline[dataset]["metrics"][category]
                    b = findings[dataset]["metrics"][category]
                    if a["gold"] != b["gold"]:
                        failures.append(f"{baseline_name}/{dataset}/{category}/support")
                        continue
                    if baseline is rules:
                        precision = a["overlap"]["precision"]
                        cand_p = b["overlap"]["precision"] or 0.0
                        if b["predicted"]:
                            if precision is not None and a["predicted"] >= 30:
                                if cand_p < precision - .05:
                                    failures.append(f"{dataset}/{category}/precision")
                            else:
                                floor = 0.80 if dataset in {"wnut17-dev", "btc-twitter"} else 0.85
                                if cand_p < floor:
                                    failures.append(f"{dataset}/{category}/precision")
                    else:
                        comparisons = (
                            ("overlap-f1", a["overlap"]["f1"], b["overlap"]["f1"]),
                            ("protected", a["protected_fully"], b["protected_fully"]),
                        )
                        for metric, before, after in comparisons:
                            if before is not None and (after or 0) < before - .01:
                                failures.append(f"{dataset}/{category}/{metric}")
        ru = findings[FACT]["metrics"]
        scores = [metric["protected_fully"] for category, metric in ru.items()
                  if category in ("PERSON", "ORGANIZATION") and metric["gold"]]
        objective = sum(scores) / len(scores)
        ruled = rules[FACT]["metrics"]
        if not any(
            metric["protected_fully"] > ruled[category]["protected_fully"]
            for category, metric in ru.items()
            if category in ("PERSON", "ORGANIZATION") and metric["gold"]
        ):
            failures.append("no-russian-protection-gain")
        results[stage] = {"artifact": f"{stage}/{relative}", "parity": parity, "failures": failures,
                          "ru_macro_protected_fully": objective,
                          "artifact_bytes": sum(p.stat().st_size for p in (work / stage / relative).rglob("*")
                                                if p.is_file())}
    valid = [value for value in results.values() if not value["failures"]]
    best = max(valid, key=lambda value: (value["ru_macro_protected_fully"], -value["artifact_bytes"]), default=None)
    objectives = [read(work / f"seed{seed}" / "train.json")["runs"][str(seed)]["objective"] for seed in range(3)]
    return {"purpose": "development selection", "independent_qualification": "NOT_EVALUATED",
            "transformer_seed_objectives": objectives, "transformer_seed_spread": max(objectives) - min(objectives),
            "selected_for_qualification": best["artifact"] if best else None,
            "shipped_development_excluded": sorted(set(rules) - set(shipped)), "candidates": results}


def run_stage(stage: str, work: Path, *, timeout: int) -> None:
    hosted_colab()
    import resource
    from importlib.metadata import version

    if sys.version_info[:2] < (3, 10):
        raise SystemExit(f"Expected Python >= 3.10, got {'.'.join(map(str, sys.version_info[:3]))}.")
    if os.environ.get("PRIVACYGUARD_COLAB_STRICT_PINS") == "1":
        if sys.version_info[:3] != PYTHON:
            raise SystemExit(f"Expected Python {'.'.join(map(str, PYTHON))}.")
        for line in LOCK.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                package, expected_version = line.split("==")
                if version(package) != expected_version:
                    raise SystemExit(f"Unexpected version of {package}.")
    source = read(ROOT / "SOURCE.json")
    if stage in GPU_STAGES:
        import torch

        if not torch.cuda.is_available():
            raise SystemExit("CUDA GPU unavailable for the requested stage.")
    verify_work(work)
    dest = work / stage
    dest.mkdir(parents=True, exist_ok=True)
    needs_corpus = stage not in ("audit", "prepare", "baselines")
    previous = {
        "prepare": ("audit",), "baselines": ("prepare",), "tune": tuple(SCREEN),
        "seed0": ("tune",), "seed1": ("tune",), "seed2": ("tune",), "export": ("spacy", "seed0", "seed1", "seed2"),
    }
    prerequisites = (*previous.get(stage, ()), *(("prepare", "baselines") if needs_corpus else ()))
    for name in dict.fromkeys(prerequisites):
        record = read(work / name / "stage.json")
        if record["identity"]["source"] != source or record["status"] != "complete":
            raise SystemExit(f"Complete and verify stage {name} first.")
        for rel, sha in record["files"].items():
            if digest(work / rel) != sha:
                raise SystemExit(f"Changed prerequisite {rel}")
    command_list = commands(stage, work)
    identity = {"source": source, "stage": stage, "commands": command_list}
    if needs_corpus:
        identity["corpora"] = {name: value["receipt"]["provenance_sha256"]
                               for name, value in corpus_receipts(work).items()}
    expected = dest / "stage.json"
    if expected.exists():
        prior = read(expected)
        if prior["identity"] != identity:
            raise SystemExit("The existing stage has a different configuration.")
        missing_corpus = stage == "prepare" and any(
            not (work / "corpora" / name / f"{part}.{suffix}").is_file()
            for name in CORPORA for part in ("training", "development", "auxiliary")
            for suffix in ("jsonl", "spacy"))
        if prior["status"] == "complete" and not missing_corpus:
            for name, sha in prior["files"].items():
                if digest(work / name) != sha:
                    raise SystemExit(f"Changed completed stage file: {name}")
            return
        if prior["status"] == "running":
            write(dest / f"attempt-{prior['attempt']}.json", {**prior, "status": "interrupted"})
    else:
        prior = None
    attempt = time.time_ns()
    attempt_started = time.monotonic()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (ROOT / "src", ROOT / "evaluation"))),
           "PYTHONHASHSEED": "0", "HF_HUB_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "2",
           "MKL_NUM_THREADS": "2", "XDG_CACHE_HOME": str(work / "xdg-cache")}
    freeze = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                          "--format=csv,noheader"], text=True, capture_output=True).stdout.strip() if stage in GPU_STAGES else ""
    receipt = {"identity": identity, "attempt": attempt, "status": "running", "gpu": gpu,
               "python": platform.python_version(), "platform": platform.platform(),
               "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(), "steps": []}
    write(expected, receipt)
    receipt_path = dest / f"attempt-{attempt}.json"
    try:
        for index, command in enumerate(command_list):
            started = time.monotonic()
            receipt["steps"].append({"command": command, "status": "running"})
            write(expected, receipt)
            log = dest / f"attempt-{attempt}-{index}.log"
            with log.open("wb") as output:
                result = subprocess.run([sys.executable, str(ROOT / "evaluation" / command[0]), *command[1:]],
                                        cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT,
                                        timeout=timeout)
            receipt["steps"][-1].update(seconds=round(time.monotonic() - started, 3), exit_code=result.returncode)
            result.check_returncode()
            receipt["steps"][-1]["status"] = "complete"
        if stage == "export":
            write(dest / "development-selection.json", development_selection(work))
        receipt["files"] = {file.relative_to(work).as_posix(): digest(file)
                            for file in artifacts(work, stage)}
        if stage == "prepare":
            corpus_receipts(work)
            if prior and prior["status"] == "complete" and prior["files"] != receipt["files"]:
                raise RuntimeError("Recreated corpus does not match the persisted receipts.")
        if stage == "tune":
            study = read(dest / "tune.json")
            if len(study["trials"]) < 6:
                receipt["status"] = "partial"
                return
            if not study["best"]:
                raise RuntimeError("No complete Optuna trial in the frozen budget.")
        receipt["status"] = "complete"
    except BaseException as error:
        receipt["status"] = type(error).__name__
        raise
    finally:
        receipt["seconds"] = round(time.monotonic() - attempt_started, 3)
        receipt["peak_child_rss_kib"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        write(receipt_path, receipt)
        write(expected, receipt)


def artifacts(work: Path, stage: str) -> list[Path]:
    dest = work / stage
    files = [file for file in dest.glob("*.json") if file.name != "stage.json"
             and not file.name.startswith("attempt-")]
    if stage == "prepare":
        files.extend(file for name in CORPORA for file in (work / "corpora" / name).glob("*.json"))
        files.extend(dest.glob("*/corpus-audit.json"))
    if stage == "tune" and (dest / "optuna.jsonl").is_file():
        files.append(dest / "optuna.jsonl")
    for name in ("package", "checkpoint-seed0", "checkpoint-seed1", "checkpoint-seed2", "int8", "fp32"):
        model = dest / name
        # A spaCy package has had its training string store removed by train_ner.py.
        if (model / "provenance.json").is_file():
            files.extend(file for file in model.rglob("*") if file.is_file())
    return sorted(files)


def snapshot(work: Path, stage: str, output: Path) -> None:
    hosted_colab()
    verify_work(work)
    files = [*artifacts(work, stage), work / stage / "stage.json",
             *sorted((work / stage).glob("attempt-*.json"))]
    temporary = output.with_suffix(".pending")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(temporary, "w:gz") as archive:
        for path in files:
            archive.add(path, arcname=path.relative_to(work).as_posix(), recursive=False)
    temporary.replace(output)
    print(digest(output), flush=True)


def check_snapshot(path: Path, stage: str, expected: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or digest(path) != expected:
        raise SystemExit("Snapshot SHA-256 mismatch.")
    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            parts = member.name.split("/")
            corpus_meta = (stage == "prepare" and len(parts) == 3 and parts[0] == "corpora"
                           and parts[1] in CORPORA and parts[2] in {"prepare-receipt.json", "provenance.json"})
            stage_member = parts[0] == stage and (
                len(parts) == 2 and (parts[-1].endswith(".json") or
                                     stage == "tune" and parts[-1] == "optuna.jsonl")
                or stage == "prepare" and len(parts) == 3 and parts[1] in CORPORA
                and parts[-1] == "corpus-audit.json"
                or len(parts) >= 3 and (
                    stage == "spacy" and parts[1] == "package"
                    or stage in ("seed0", "seed1", "seed2") and parts[1] == f"checkpoint-{stage}"
                    or stage == "export" and parts[1] in ("fp32", "int8")))
            if (not member.isfile() or not re.fullmatch(r"[A-Za-z0-9_./-]+", member.name)
                    or any(p in {"", ".", ".."} or p.startswith(".") for p in parts)
                    or not (stage_member or corpus_meta)
                    or Path(member.name).suffix.lower() in
                    {".db", ".sqlite", ".sqlite3", ".pem", ".key", ".dpapi", ".pfx", ".p12"}):
                raise SystemExit("Unexpected snapshot member.")
        names = {member.name for member in members}
        if len(names) != len(members) or f"{stage}/stage.json" not in names:
            raise SystemExit("Duplicate member or missing stage receipt.")
        with archive.extractfile(f"{stage}/stage.json") as handle:
            receipt = json.load(handle)
        if receipt["identity"]["stage"] != stage:
            raise SystemExit("Snapshot stage mismatch.")
        if receipt["status"] == "complete":
            payload = {name for name in names if name != f"{stage}/stage.json"
                       and not re.fullmatch(rf"{stage}/attempt-\d+\.json", name)}
            if payload != set(receipt["files"]):
                raise SystemExit("Snapshot inventory does not match the stage receipt.")
            for rel, sha in receipt["files"].items():
                with archive.extractfile(rel) as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != sha:
                        raise SystemExit(f"Snapshot member does not match receipt: {rel}")
    return receipt


def persist(path: Path, stage: str, expected: str) -> None:
    from privacyguard.storage import CloudStorage, StorageError, resolve_storage_root

    receipt = check_snapshot(path, stage, expected)
    root = resolve_storage_root(repo_root=ROOT)
    if root is None:
        raise SystemExit("Configure the PrivacyGuard persistent storage root first.")
    source = receipt["identity"]["source"]
    commit = source["commit"]
    if source["src_modified"] or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("Snapshot has no clean source commit.")
    relative = f"colab-ru-ner/{commit}/{stage}-{expected}.tar.gz"
    storage = CloudStorage(root)
    try:
        storage.verify_file("experiments", relative, expected)
    except StorageError as error:
        if error.code != "STORAGE_NOT_FOUND":
            raise
        print(json.dumps(storage.put_file(path, "experiments", relative, expected_sha256=expected)))
    else:
        print(relative)


def run_job(name: str, root: Path, command: list[str]) -> int:
    hosted_colab()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,62}", name):
        raise SystemExit("Use a lower-case job name of letters, digits and hyphens.")
    root = root.resolve()
    if root.is_relative_to(ROOT) or not root.is_relative_to("/content"):
        raise SystemExit("Use a job root under /content outside the source tree.")
    if not command:
        raise SystemExit("Give the command after --.")
    out = root / name
    out.mkdir(parents=True, exist_ok=True)
    cache = root / "cache"
    args = [part.replace("@OUT", str(out)).replace("@ROOT", str(root)).replace("@CACHE", str(cache))
            for part in command]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (ROOT / "src", ROOT / "evaluation"))),
           "PYTHONHASHSEED": "0", "HF_HUB_DISABLE_TELEMETRY": "1", "XDG_CACHE_HOME": str(root / "xdg-cache")}
    freeze = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                         text=True, capture_output=True).stdout.strip() if Path("/usr/bin/nvidia-smi").exists() else ""
    started = time.time()
    with (out / "run.log").open("a", encoding="utf-8") as log:
        log.write(f"\n=== attempt {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}: {command}\n")
        log.flush()
        status = subprocess.run(args, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    record = {"provider": "Google Colab", "job": name, "python": platform.python_version(),
              "platform": platform.platform(), "cpus": os.cpu_count(), "gpu": gpu,
              "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
              "source": read(ROOT / "SOURCE.json"), "command": command,
              "seconds": round(time.time() - started, 1), "exit_code": status}
    previous = read(out / "environment.json") if (out / "environment.json").is_file() else None
    record["attempts"] = [*(previous or {}).get("attempts", []), {k: record[k] for k in ("gpu", "seconds", "exit_code")}]
    write(out / "environment.json", record)
    return status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("bundle", "stage", "snapshot", "restore", "persist"):
        action = actions.add_parser(name)
        if name == "bundle":
            action.add_argument("directory", type=Path)
        else:
            action.add_argument("stage", choices=STAGES)
            action.add_argument("--work", type=Path, default=Path("/content/privacyguard-run"))
            if name == "stage":
                action.add_argument("--timeout", type=int, default=4 * 60 * 60)
            elif name == "snapshot":
                action.add_argument("output", type=Path)
            else:
                action.add_argument("input", type=Path)
                action.add_argument("sha256")
    if len(sys.argv) > 1 and sys.argv[1] == "job":
        job = argparse.ArgumentParser(prog="colab_run.py job")
        job.add_argument("name")
        job.add_argument("--root", type=Path, default=Path("/content/privacyguard-jobs"))
        split = sys.argv.index("--") if "--" in sys.argv else len(sys.argv)
        options = job.parse_args(sys.argv[2:split])
        raise SystemExit(run_job(options.name, options.root, sys.argv[split + 1:]))
    args = parser.parse_args()
    if args.action == "bundle":
        prepare_bundle(args.directory)
    elif args.action == "stage":
        run_stage(args.stage, args.work, timeout=args.timeout)
    elif args.action == "snapshot":
        snapshot(args.work, args.stage, args.output)
    elif args.action == "persist":
        persist(args.input, args.stage, args.sha256)
    else:
        hosted_colab()
        verify_work(args.work)
        receipt = check_snapshot(args.input, args.stage, args.sha256)
        if receipt["identity"]["source"] != read(ROOT / "SOURCE.json"):
            raise SystemExit("Snapshot belongs to a different source bundle.")
        if (args.work / args.stage / "stage.json").exists():
            raise SystemExit("Restore into a run with no existing receipt for that stage.")
        with tarfile.open(args.input, "r:gz") as archive:
            archive.extractall(args.work, filter="data")


if __name__ == "__main__":
    main()
