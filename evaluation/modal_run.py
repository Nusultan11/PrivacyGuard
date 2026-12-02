"""Run an ML research step on Modal and keep only its aggregate results (QUALITY.md QR-13, SR-16).

    modal run evaluation/modal_run.py --job JOB --datasets ID[,ID...] --command "python evaluation/... @DATA @OUT"

The source of `src/` (packaged models only with `--with-models`), `evaluation/` and `pyproject.toml`
is packed by `kaggle_run.build_archive` and verified by SHA-256 inside the container. The image
installs the hash-locked Linux runtime, so `evaluation/real_data.py` runs as on the workstation. The container fetches
only the pinned public files named by `--datasets`: admitted datasets of evaluation/datasets.json
by their URL and SHA-256, or the `reserve_shards` of an acquisition candidate whose
`approved_runtime_use` names this route. A registered private release (QUALITY.md QR-15) is read
from the mounted volume `privacyguard-runs` and verified against its register SHA-256. Files are cached in the private Modal volume
`privacyguard-public-datasets` under their published file name. In COMMAND, `@DATA` is that
folder, `@OUT` the job output folder in the private volume `privacyguard-runs` and `@RUNS/JOB` the
output of an earlier job. `--gpu` runs on one NVIDIA L4 with the training packages of the verified
Colab profile (transformer tuning, training and export).

Only `*.json`, `*.log` and `*.txt` output files of at most 4 MiB return to the workstation,
written to `--work` (default `%LOCALAPPDATA%/PrivacyGuard/research/modal/JOB`), never into the
repository. Commands must write aggregate results only to those file types.
"""

import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
PIP = ("pyarrow==23.0.1",)  # research dependency of the RusLawOD readers, as on Kaggle
FETCH = re.compile(r"^(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.(?:json|log|txt)$")
MAX_FETCH = 4 * 1024 * 1024

app = modal.App("privacyguard-research")
# The hash-locked Linux runtime (tests/requirements-linux.lock) lets evaluation/real_data.py run the detector.
image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    str(ROOT / "tests" / "requirements-linux.lock")).pip_install(*PIP)
# Training adds the research packages of the verified Colab profile (evaluation/colab-requirements.txt).
TRAINING = ("torch==2.14.1", "transformers==5.22.1", "optuna==5.1.0", "onnx==1.23.2", "safetensors==0.8.0",
            "huggingface-hub==1.33.0")
gpu_image = image.pip_install(*TRAINING)
data_volume = modal.Volume.from_name("privacyguard-public-datasets", create_if_missing=True)
runs_volume = modal.Volume.from_name("privacyguard-runs", create_if_missing=True)
VOLUMES = {"/data": data_volume, "/runs": runs_volume}


@app.function(image=image, volumes=VOLUMES, cpu=4.0, memory=32768, timeout=6 * 3600)
def execute(job: str, archive: bytes, expected: str, files: dict, command: list) -> dict:
    return _execute(job, archive, expected, files, command, gpu="")


@app.function(image=gpu_image, volumes=VOLUMES, gpu="L4", cpu=8.0, memory=49152, timeout=24 * 3600)
def execute_gpu(job: str, archive: bytes, expected: str, files: dict, command: list) -> dict:
    return _execute(job, archive, expected, files, command, gpu="L4")


def _execute(job: str, archive: bytes, expected: str, files: dict, command: list, gpu: str) -> dict:
    import gzip
    import io
    import platform
    import subprocess
    import tarfile
    import time
    import urllib.request

    if hashlib.sha256(archive).hexdigest() != expected:
        raise SystemExit("source archive checksum mismatch")
    code = Path("/tmp/privacyguard")
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(archive))) as bundle:
        bundle.extractall(code, filter="data")
    for name, (url, sha) in sorted(files.items()):
        target = Path("/data") / name
        if target.is_file() and _sha256(target) == sha:
            continue
        partial = target.with_suffix(".partial")
        request = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(request, timeout=600) as response, partial.open("wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
        if _sha256(partial) != sha:
            partial.unlink()
            raise SystemExit(f"checksum mismatch for {name}")
        partial.replace(target)
        data_volume.commit()
    runs_volume.reload()  # outputs of earlier jobs, read through @RUNS/JOB
    out = Path("/runs") / job
    out.mkdir(parents=True, exist_ok=False)
    args = [arg.replace("@DATA", "/data").replace("@OUT", str(out)).replace("@RUNS", "/runs") for arg in command]
    started = time.time()
    with (out / "run.log").open("w", encoding="utf-8") as log:
        status = subprocess.run(args, cwd=code, stdout=log, stderr=subprocess.STDOUT,
                                env={**os.environ, "PYTHONHASHSEED": "0", "PRIVACYGUARD_PRIVATE_RELEASES": "/runs",
                                     "PYTHONPATH": f"{code}/src:{code}/evaluation"}).returncode
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True).stdout
    environment = {"provider": "Modal", "python": platform.python_version(), "platform": platform.platform(),
                   "cpus": os.cpu_count(), "gpu": gpu, "pip": list(PIP) + (list(TRAINING) if gpu else []),
                   "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
                   "source_sha256": expected, "inputs": {name: sha for name, (_, sha) in files.items()},
                   "command": command, "seconds": round(time.time() - started, 1), "exit_code": status}
    (out / "environment.json").write_text(json.dumps(environment, indent=2), encoding="utf-8")
    runs_volume.commit()
    results = {}
    for path in sorted(out.rglob("*")):
        relative = path.relative_to(out).as_posix()
        if path.is_file() and FETCH.fullmatch(relative) and path.stat().st_size <= MAX_FETCH:
            results[relative] = path.read_bytes()
    return results


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def inputs(names):
    """Pinned public files for the named datasets (QR-01, SR-16)."""
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    admitted = {item["id"]: item for item in registry["datasets"]}
    candidates = {item["id"]: item for item in registry["acquisition_candidates"]}
    files = {}
    raw_entries: list[tuple[str, str, str]] = []
    for name in names:
        if name in admitted and admitted[name].get("private_release"):
            continue  # read from the mounted private runs volume and verified by real_data.private_fetch
        if name in admitted:
            item = admitted[name]
            raw_entries.append((item["url"].rsplit("/", 1)[1], item["url"], item["sha256"]))
        elif name in candidates and "modal" in candidates[name].get("approved_runtime_use", "").casefold():
            for entry in candidates[name]["reserve_shards"].values():
                raw_entries.append((entry["url"].rsplit("/", 1)[1], entry["url"], entry["sha256"]))
        else:
            raise SystemExit(f"{name} is not approved for a research runtime")
    from collections import Counter
    counts = Counter(base for base, _, _ in raw_entries)
    for base, url, sha in raw_entries:
        key = f"{sha[:12]}-{base}" if counts[base] > 1 else base
        files[key] = (url, sha)
    for filename, (url, sha) in files.items():
        if not re.fullmatch(r"[A-Za-z0-9._-]+", filename) or not url.startswith("https://") \
                or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise SystemExit("invalid pinned input")
    return files


@app.local_entrypoint()
def main(job: str, datasets: str, command: str, work: str = "", with_models: bool = False, gpu: bool = False):
    sys.path.insert(0, str(ROOT / "evaluation"))
    import kaggle_run

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,63}", job):
        raise SystemExit("job names are lowercase slugs")
    target = Path(work) if work else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / \
        "research" / "modal" / job
    if target.resolve().is_relative_to(ROOT):
        raise SystemExit("the work folder must be outside the repository")
    archive, source = kaggle_run.build_archive(data_only=not with_models)  # packaged models for --ner packaged
    files = inputs([name for name in datasets.split(",") if name])
    function = execute_gpu if gpu else execute
    results = function.remote(job, archive, hashlib.sha256(archive).hexdigest(), files, shlex.split(command))
    target.mkdir(parents=True, exist_ok=False)
    for relative, data in results.items():
        if not FETCH.fullmatch(relative) or len(data) > MAX_FETCH:
            raise SystemExit("the runtime returned a file outside the aggregate allow-list")
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    receipt = {"provider": "Modal", "app": "privacyguard-research", "job": job, "source": source,
               "source_archive_sha256": hashlib.sha256(archive).hexdigest(),
               "inputs": {name: {"url": url, "sha256": sha} for name, (url, sha) in sorted(files.items())},
               "volumes": {"data": "privacyguard-public-datasets", "runs": f"privacyguard-runs/{job}"},
               "fetched": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(results.items())}}
    (target / "modal-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"work": str(target), "fetched": sorted(results)}, indent=1))
    env_bytes = results.get("environment.json")
    if env_bytes is not None:
        env_doc = json.loads(env_bytes.decode("utf-8"))
        if env_doc.get("exit_code", 0) != 0:
            raise SystemExit(f"Modal job {job} exited with code {env_doc.get('exit_code')}")
