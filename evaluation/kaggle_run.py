"""Run an ML research step on Kaggle and fetch its aggregate results (AGENTS.md §3, QUALITY.md QR-13).

    python evaluation/kaggle_run.py JOB [--gpu] [--source JOB ...] [--timeout S] [--replace] -- COMMAND ...

Every ML computation (data audit, preparation, training, tuning, candidate evaluation)
runs in a private Kaggle kernel; the workstation only packages the source and reads
results. The source of `src/`, `evaluation/` and `pyproject.toml` (tracked and new files,
never ignored ones) is uploaded as a private Kaggle dataset with a SOURCE.json naming the
commit; the kernel verifies its SHA-256, installs the pinned detection packages and runs
COMMAND from the source root. In COMMAND, `@OUT` is the kernel output folder and
`@IN/JOB` the output folder of an earlier job given with `--source JOB`.

The kernel fetches only the pinned public datasets of evaluation/datasets.json. Prepared
corpora stay in the kernel output on Kaggle (private); the download keeps only files
matching `--fetch` (aggregate JSON, logs, charts, packaged candidates), written to a work
folder outside the repository.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Each source archive is its own immutable private dataset, e.g. pg-src-<20 hex of its SHA-256>.
SOURCE_PREFIX = "pg-src-"
# Not *.tar.gz: Kaggle unpacks uploaded archives, which would lose the SHA-256 check.
ARCHIVE = "privacyguard-code.bin"
# Detection packages pinned to the versions the product ships (installer/requirements.lock).
PINNED = ("presidio-analyzer", "presidio-anonymizer", "spacy", "thinc", "phonenumbers", "regex", "tldextract",
          "onnxruntime", "tokenizers")
# Matched against the lower-cased CLI answer, e.g. "... has status "KernelWorkerStatus.COMPLETE"".
TERMINAL = {"complete", "error", "cancel", "cancelled", "canceled", "failed"}


# Aggregate results only: a spaCy pipeline's vocab/strings.json lists training tokens (dataset text).
FETCH = r"^(?!.*(?:^|/)(?:model-best|model-last|vocab)/).*\.(json|log|png|txt)$"


def worker_state(status: str) -> str:
    match = re.search(r'\bhas status\s+"?(?:kernelworkerstatus\.)?([a-z_]+)"?\s*$', status.lower())
    return match[1] if match else ""


def finished(status: str) -> bool:
    """Whether a `kernels status` answer is terminal; only the status after "has status" counts,
    because a kernel name can contain a status word (privacyguard-errors-6c)."""
    return worker_state(status) in TERMINAL

RUNNER = r'''
import glob, hashlib, json, os, platform, shutil, subprocess, sys, tarfile, time
EXPECTED, COMMAND, PIP, PRIVATE = {expected!r}, {command!r}, {pip!r}, {private!r}
ARTIFACTS = {artifacts!r}
OUT = "/kaggle/working"
# Research artifacts from the workstation or Colab (SR-16): one tar each, extracted after a SHA-256 check.
for name, digest in ARTIFACTS.items():
    for path in glob.glob("/kaggle/input/**/artifact-" + digest[:20] + ".bin", recursive=True):
        if hashlib.sha256(open(path, "rb").read()).hexdigest() == digest:
            with tarfile.open(path) as archive:
                archive.extractall("/kaggle/temp/artifacts/" + name, filter="data")
            break
    else:
        raise SystemExit("artifact " + name + " with the expected SHA-256 is not mounted")
# Registered private releases (SR-16): mirrored under the storage layout after a SHA-256 check.
MIRROR = "/kaggle/temp/private-releases"
for storage_path, digest in PRIVATE.items():
    for path in glob.glob("/kaggle/input/**/" + os.path.basename(storage_path), recursive=True):
        if hashlib.sha256(open(path, "rb").read()).hexdigest() == digest:
            os.makedirs(os.path.dirname(os.path.join(MIRROR, storage_path)), exist_ok=True)
            shutil.copyfile(path, os.path.join(MIRROR, storage_path))
            break
    else:
        raise SystemExit("private release " + storage_path + " with the expected SHA-256 is not mounted")
if PRIVATE:
    os.environ["PRIVACYGUARD_PRIVATE_RELEASES"] = MIRROR
archives = glob.glob("/kaggle/input/**/{archive}", recursive=True)
code = "/kaggle/temp/privacyguard"
os.makedirs(code, exist_ok=True)
for path in archives:
    data = open(path, "rb").read()
    if hashlib.sha256(data).hexdigest() == EXPECTED:
        with tarfile.open(path, mode="r:gz") as archive:
            archive.extractall(code, filter="data")
        break
else:
    print("mounted:", [p[len("/kaggle/input/"):] for p in glob.glob("/kaggle/input/**", recursive=True)][:50])
    raise SystemExit("source archive with the expected SHA-256 is not mounted yet")
subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PIP], check=True)

def source(job):
    for path in sorted(glob.glob("/kaggle/input/**/" + job + "/", recursive=True)) + ["/kaggle/input/" + job]:
        if os.path.isdir(path):
            return path.rstrip("/")
    raise SystemExit("input of job " + job + " is not mounted")

args = []
for arg in COMMAND:
    arg = arg.replace("@OUT", OUT).replace("@ART/", "/kaggle/temp/artifacts/")
    while "@IN/" in arg:
        head, _, tail = arg.partition("@IN/")
        job, slash, rest = tail.partition("/")
        arg = head + source("privacyguard-" + job) + slash + rest
    args.append(arg)
freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True).stdout
from importlib import metadata


def version(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                     capture_output=True, text=True).stdout.strip() if shutil.which("nvidia-smi") else ""
tpu = os.environ.get("TPU_NAME") or os.environ.get("PJRT_DEVICE") or ""
if not tpu:
    try:
        import torch_xla
        tpu = str(torch_xla.device())
    except Exception:
        tpu = ""
environment = {{"python": platform.python_version(), "platform": platform.platform(), "cpus": os.cpu_count(),
               "gpu": gpu, "tpu": tpu, "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
               "packages": {{name: version(name) for name in ("torch", "torch-xla", "transformers", "tokenizers", "optuna",
               "onnx", "onnxruntime", "spacy", "presidio-analyzer", "numpy", "scikit-learn", "matplotlib")}},
               "source_sha256": EXPECTED, "command": COMMAND}}
os.makedirs(OUT, exist_ok=True)
json.dump(environment, open(OUT + "/environment.json", "w"), indent=2)
started = time.time()
with open(OUT + "/run.log", "wb") as log_file:
    proc = subprocess.Popen(
        args, cwd=code,
        env={{**os.environ, "PYTHONHASHSEED": "0", "PYTHONPATH": code + "/src:" + code + "/evaluation"}},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    for chunk in iter(lambda: proc.stdout.read(4096), b""):
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        log_file.write(chunk)
        log_file.flush()
    code_status = proc.wait()
environment["seconds"] = round(time.time() - started, 1)
environment["exit_code"] = code_status
json.dump(environment, open(OUT + "/environment.json", "w"), indent=2)
raise SystemExit(code_status)
'''


def _kaggle_bin() -> str:
    import shutil
    found = shutil.which("kaggle")
    if found:
        return found
    for candidate in (Path(sys.executable).parent / "kaggle.exe", Path(sys.executable).parent / "kaggle"):
        if candidate.is_file():
            return str(candidate)
    return "kaggle"


def _kaggle(*args: str, check: bool = True, timeout: int = 900) -> str:
    try:
        result = subprocess.run([_kaggle_bin(), *args], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"kaggle {args[0]} {args[1]} did not finish in {timeout} s") from None
    if check and result.returncode != 0:
        raise SystemExit(f"kaggle {args[0]} {args[1]} failed (exit {result.returncode})")
    return result.stdout


def _user() -> str:
    match = re.search(r"username: (\S+)", _kaggle("config", "view"))
    if not match:
        raise SystemExit("Kaggle CLI has no configured user")
    return match.group(1)


def _source_files() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "--cached", "src", "evaluation",
                             "pyproject.toml"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    evaluation_metadata = {"evaluation/datasets.json", "evaluation/models.json", "evaluation/ner/config.cfg"}
    evaluation_metadata.add("evaluation/colab-requirements.txt")
    # Include aggregate-only leakage_verification receipts referenced by models.json so
    # provenance.verified_scan() passes inside the Kaggle runtime (QR-04, SR-16).
    receipts: set[str] = set()
    models_path = ROOT / "evaluation/models.json"
    if models_path.is_file():
        quality_root = (ROOT / "docs/quality").resolve()
        for entry in json.loads(models_path.read_text(encoding="utf-8")).get("models", ()):
            receipt = (entry.get("leakage_verification") or {}).get("receipt")
            if isinstance(receipt, str) and receipt.endswith(".json"):
                target = (ROOT / receipt).resolve()
                if target.is_file() and not target.is_symlink() and target.is_relative_to(quality_root):
                    receipts.add(target.relative_to(ROOT).as_posix())
    selected = [name for name in listed.splitlines()
                if (name.startswith("src/") or name in evaluation_metadata or name == "pyproject.toml"
                    or name.startswith("evaluation/") and name.endswith(".py"))
                and "__pycache__" not in name and (ROOT / name).is_file()
                and not (ROOT / name).is_symlink() and (ROOT / name).resolve().is_relative_to(ROOT)]
    return sorted(set(selected) | receipts)


def _baseline_files(ref: str) -> tuple[dict[str, bytes], dict]:
    """`src/` of a committed baseline (without packaged models, which must equal this checkout's)."""
    commit = subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=ROOT, capture_output=True,
                            text=True)
    if commit.returncode != 0:
        raise SystemExit(f"baseline {ref} is not a commit")
    commit = commit.stdout.strip()
    names = subprocess.run(["git", "ls-tree", "-r", "--name-only", commit, "src"], cwd=ROOT, capture_output=True,
                           text=True, check=True).stdout.split()
    files = {name: subprocess.run(["git", "show", f"{commit}:{name}"], cwd=ROOT, capture_output=True,
                                  check=True).stdout
             for name in names if not name.startswith("src/privacyguard/models/") and "__pycache__" not in name}
    tree = hashlib.sha256()
    for name in sorted(files):
        tree.update(name.encode() + b"\0" + hashlib.sha256(files[name]).hexdigest().encode() + b"\n")
    return files, {"commit": commit, "ref": ref, "src_tree_sha256": tree.hexdigest()}


def build_archive(*, data_only: bool = False, baseline: str | None = None) -> tuple[bytes, dict]:
    files = _source_files()
    if data_only:
        files = [name for name in files if not name.startswith("src/privacyguard/models/")]
    tree = hashlib.sha256()
    for name in files:
        with (ROOT / name).open("rb") as handle:
            checksum = hashlib.file_digest(handle, "sha256").hexdigest()
        tree.update(f"{name}\0{checksum}\n".encode())
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "src", "evaluation",
                                 "pyproject.toml", "installer/requirements.lock", "docs/quality"], cwd=ROOT, check=True,
                                capture_output=True, text=True).stdout.strip())
    source = {"commit": commit, "src_modified": dirty, "source_tree_sha256": tree.hexdigest()}
    extra: dict[str, bytes] = {}
    if baseline is not None:
        baseline_files, source["baseline"] = _baseline_files(baseline)
        extra = {f"baseline/{name}": data for name, data in baseline_files.items()}
        extra["baseline/BASELINE.json"] = json.dumps(source["baseline"], indent=2).encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, data in sorted(extra.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for name in files:
            info = archive.gettarinfo(str(ROOT / name), arcname=name)
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            with open(ROOT / name, "rb") as handle:
                archive.addfile(info, handle)
        data = json.dumps(source, indent=2).encode()
        info = tarfile.TarInfo("SOURCE.json")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return gzip.compress(buffer.getvalue(), mtime=0), source  # mtime 0: the same source gives the same bytes


def _pins() -> list[str]:
    lock = (ROOT / "installer" / "requirements.lock").read_text(encoding="utf-8")
    pins = []
    for name in PINNED:
        match = re.search(rf"^{re.escape(name)}==(\S+)", lock, re.MULTILINE)
        if not match:
            raise SystemExit(f"{name} is not in installer/requirements.lock")
        pins.append(f"{name}=={match.group(1)}")
    return pins


def source_dataset(expected: str) -> str:
    """Slug of the immutable private dataset holding exactly one source archive (content-addressed)."""
    return f"{SOURCE_PREFIX}{expected[:20]}"


def upload_source(work: Path, user: str, data: bytes) -> str:
    """Publish the archive as its own private dataset named by its SHA-256, or reuse that dataset.

    One dataset per archive makes a job's source immutable: concurrent jobs never share a mutable
    dataset, no local marker can go stale, and an identical source is uploaded once."""
    expected = hashlib.sha256(data).hexdigest()
    reference = f"{user}/{source_dataset(expected)}"
    if "ready" in _kaggle("datasets", "status", reference, check=False).lower():
        return reference
    meta = {"title": f"PrivacyGuard source {expected[:12]}", "id": reference,
            "licenses": [{"name": "other"}], "isPrivate": True}
    stage_dataset(work, ARCHIVE, data, meta)
    for _ in range(90):
        if "ready" in _kaggle("datasets", "status", reference, check=False).lower():
            return reference
        time.sleep(10)
    raise SystemExit("the source dataset did not become ready")


def stage_dataset(work: Path, name: str, data: bytes, meta: dict) -> None:
    """Only upload these two files. Never clear or reuse an existing staging directory."""
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        (folder / name).write_bytes(data)
        (folder / "dataset-metadata.json").write_text(json.dumps(meta), encoding="utf-8")
        _kaggle("datasets", "create", "-p", str(folder), "-q")


def upload_private_releases(work: Path, user: str, ids: list[str]) -> tuple[list[str], dict[str, str]]:
    """Upload registered private releases (evaluation/datasets.json `private_release`) from persistent
    storage, each as its own private dataset named by its SHA-256 (SR-16: derived from approved public
    text, kept in the private runtime). Returns the dataset references and {storage path: SHA-256}."""
    sys.path.insert(0, str(ROOT / "src"))
    from privacyguard.storage import resolve_storage_root  # noqa: PLC0415

    registry = {item["id"]: item for item in json.loads(
        (ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))["datasets"]}
    root = resolve_storage_root(None, repo_root=ROOT)
    references, mirror = [], {}
    for dataset_id in ids:
        item = registry.get(dataset_id)
        if item is None or "private_release" not in item:
            raise SystemExit(f"{dataset_id} is not a registered private release")
        if root is None:
            raise SystemExit("persistent storage is not configured (PRIVACYGUARD_STORAGE_ROOT)")
        storage_path = item["private_release"]["storage"]
        data = (root / storage_path).read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise SystemExit(f"{dataset_id}: private release differs from its registered SHA-256")
        reference = f"{user}/pg-rel-{item['sha256'][:20]}"
        if "ready" not in _kaggle("datasets", "status", reference, check=False).lower():
            meta = {"title": f"PrivacyGuard release {item['sha256'][:12]}", "id": reference,
                    "licenses": [{"name": "other"}], "isPrivate": True}
            stage_dataset(work, Path(storage_path).name, data, meta)
            for _ in range(90):
                if "ready" in _kaggle("datasets", "status", reference, check=False).lower():
                    break
                time.sleep(10)
            else:
                raise SystemExit(f"{dataset_id}: the private release dataset did not become ready")
        references.append(reference)
        mirror[storage_path] = item["sha256"]
    return references, mirror


def upload_artifacts(work: Path, user: str, folders: list[Path]) -> tuple[list[str], dict[str, str]]:
    """Upload research artifact folders (an exported candidate trained on Colab, for example), each
    as a private dataset holding one tar (named *.bin) by its SHA-256. A folder must carry an intact
    `provenance.json` (QR-14); the job reads it as `@ART/<folder name>`. Returns the dataset
    references and {folder name: tar SHA-256}."""
    sys.path.insert(0, str(ROOT / "src"))
    import provenance  # noqa: PLC0415

    references, digests = [], {}
    for folder in folders:
        folder = folder.resolve()
        if not folder.is_dir() or folder.name in digests or not re.fullmatch(r"[A-Za-z0-9_.+-]+", folder.name):
            raise SystemExit(f"{folder}: an artifact is a uniquely named folder")
        try:
            prov_path = folder / "provenance.json"
            prov_stage = json.loads(prov_path.read_text(encoding="utf-8")).get("stage") if prov_path.is_file() else None
            if prov_stage == "corpus":
                provenance.require_corpus_integrity(folder, allow_research=True, require_fresh=True)
            else:
                provenance.require_parent_integrity(folder, allow_research=True)
        except (provenance.ProvenanceError, OSError, ValueError) as exc:
            raise SystemExit(f"{folder.name}: artifact provenance gate: {exc}") from None
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                info = archive.gettarinfo(str(path), arcname=path.relative_to(folder).as_posix())
                info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
                with path.open("rb") as handle:
                    archive.addfile(info, handle)
        data = buffer.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        # A tar named *.bin: Kaggle unpacks uploaded *.tar files, which would lose the SHA-256 check.
        reference = f"{user}/pg-artifact-{digest[:20]}"
        if "ready" not in _kaggle("datasets", "status", reference, check=False).lower():
            meta = {"title": f"PrivacyGuard artifact {digest[:12]}", "id": reference,
                    "licenses": [{"name": "other"}], "isPrivate": True}
            stage_dataset(work, f"artifact-{digest[:20]}.bin", data, meta)
            for _ in range(90):
                if "ready" in _kaggle("datasets", "status", reference, check=False).lower():
                    break
                time.sleep(10)
            else:
                raise SystemExit(f"{folder.name}: the artifact dataset did not become ready")
        references.append(reference)
        digests[folder.name] = digest
    return references, digests


def _exists(kernel: str) -> bool:
    return subprocess.run([_kaggle_bin(), "kernels", "status", kernel], capture_output=True).returncode == 0


def run(job: str, command: list[str], *, gpu: bool, tpu: bool = False, sources: list[str], timeout: int | None, fetch: str,
        work_root: Path, extra_pip: list[str], replace: bool = False, data_only: bool = False,
        baseline: str | None = None, private_releases: list[str] | None = None,
        artifacts: list[Path] | None = None, accelerator: str | None = None) -> Path:
    if gpu and tpu:
        raise SystemExit("choose at most one of --gpu or --tpu")
    if work_root.resolve().is_relative_to(ROOT):
        raise SystemExit("the work folder must be outside the repository")
    user = _user()
    # A job's output holds its checkpoints and studies (evaluation/models.json); a new push replaces it.
    if not replace and _exists(f"{user}/privacyguard-{job}"):
        raise SystemExit(f"job {job} already exists: choose a new job name, or pass --replace after "
                         "its outputs are preserved (evaluation/models.json)")
    work = work_root / job
    data, source = build_archive(data_only=data_only, baseline=baseline)
    if source["src_modified"]:
        raise SystemExit("Use a clean checkout for research submissions.")
    expected = hashlib.sha256(data).hexdigest()
    dataset = upload_source(work, user, data)
    releases, mirror = upload_private_releases(work, user, private_releases or [])
    artifact_sets, artifact_digests = upload_artifacts(work, user, artifacts or [])
    kernel = work / "kernel"
    kernel.mkdir(parents=True, exist_ok=True)
    script = RUNNER.format(expected=expected, command=command, pip=_pins() + extra_pip, archive=ARCHIVE,
                           private=mirror, artifacts=artifact_digests)
    (kernel / "run.py").write_text(script, encoding="utf-8", newline="\n")
    slug = f"privacyguard-{job}"
    meta = {"id": f"{user}/{slug}", "title": f"privacyguard-{job}", "code_file": "run.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": gpu, "enable_tpu": tpu,
            "enable_internet": True, "dataset_sources": [dataset, *releases, *artifact_sets],
            "kernel_sources": [f"{user}/privacyguard-{name}" for name in sources],
            "competition_sources": [], "model_sources": []}
    acc = accelerator
    if acc is None:
        if tpu:
            acc = "TpuV5E8"
        elif gpu:
            acc = "NvidiaTeslaT4"
    if acc:
        meta["machine_shape"] = acc
    (kernel / "kernel-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    push = ["kernels", "push", "-p", str(kernel)] + (["-t", str(timeout)] if timeout else []) + (
        ["--accelerator", acc] if acc else []
    )
    response = _kaggle(*push).strip()
    print(response, flush=True)
    match = re.search(r"\bKernel version ([1-9][0-9]*) successfully\b", response)
    if match is None:
        raise SystemExit(f"job {job}: Kaggle did not report the pushed version")
    # The account name stays out of records: collect() adds the configured user again.
    pushed = {"job": job, "kernel": slug, "version": int(match[1]), "source": source,
              "source_dataset": source_dataset(expected),
              "source_archive_sha256": expected, "command": command,
              "gpu": gpu, "tpu": tpu, "accelerator": acc, "sources": sources, "private_releases": sorted(mirror.values()),
              "artifacts": artifact_digests,
              "started": time.time()}
    pushed_json = json.dumps(pushed, indent=2) + "\n"
    (work / "pushed.json").write_text(pushed_json, encoding="utf-8")
    (work / f"pushed-v{pushed['version']}.json").write_text(pushed_json, encoding="utf-8")
    return collect(job, fetch, work_root)


def collect(job: str, fetch: str, work_root: Path, *, version: int | None = None) -> Path:
    """Collect exactly the pushed version and bind its output to the submitted source archive."""
    work = work_root / job
    pushed = json.loads((work / "pushed.json").read_text(encoding="utf-8"))
    recorded = pushed.get("version")
    if version is not None and recorded is not None and version != recorded:
        raise SystemExit(f"job {job}: version does not match the recorded submission")
    version = version if version is not None else recorded
    if type(version) is not int or version < 1:
        raise SystemExit(f"job {job}: specify --version for an older submission without a recorded version")
    kernel = pushed.pop("kernel")
    kernel = kernel if "/" in kernel else f"{_user()}/{kernel}"
    exact_kernel = f"{kernel}/{version}"
    started = pushed.pop("started")
    poll_wait = 15
    deadline = time.monotonic() + 24 * 3600
    while True:
        status = _kaggle("kernels", "status", exact_kernel).strip().lower()
        print(f"{int(time.time() - started)} s: {status[-80:]}", flush=True)
        if finished(status):
            break
        if not worker_state(status) or time.monotonic() >= deadline:
            raise SystemExit(f"job {job}: status unresolved, retry --collect --version {version}")
        time.sleep(poll_wait)
        poll_wait = min(60, poll_wait * 2)
    complete = worker_state(status) == "complete"
    standard_layout = version == 1 and recorded == 1
    output = work / ("output" if standard_layout else f"output-v{version}")
    # A partial download must never inherit receipts or artifacts from an earlier transfer.
    try:
        output.mkdir()
    except FileExistsError:
        output = Path(tempfile.mkdtemp(prefix=f"output-v{version}-", dir=work))
    # Always fetch runtime provenance, even if the caller requests a narrower artifact pattern.
    _kaggle("kernels", "output", exact_kernel, "-p", str(output), "-o", "-q",
            "--file-pattern", rf"(?:{fetch})|(?:^|/)environment\.json$", check=complete)
    pulled = work / output.name.replace("output", "pulled", 1)
    _kaggle("kernels", "pull", exact_kernel, "-p", str(pulled), "-m", check=complete)
    metadata = pulled / "kernel-metadata.json"
    environment = output / "environment.json"
    if complete:
        try:
            runtime = json.loads(environment.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SystemExit(f"job {job}: missing or unreadable runtime receipt for version {version}") from None
        if (not isinstance(runtime, dict) or runtime.get("source_sha256") != pushed["source_archive_sha256"]
                or type(runtime.get("exit_code")) is not int or runtime["exit_code"] != 0
                or ("command" in pushed and runtime.get("command") != pushed["command"])):
            raise SystemExit(f"job {job}: runtime receipt does not match the successful submission")
    # The account name stays out of receipts: the kernel slug and version suffice.
    slug = kernel.split("/")[-1]
    receipt = {**pushed, "kernel": slug, "version": version, "status": status.replace(kernel, slug),
               "docker_image": json.loads(metadata.read_text(encoding="utf-8")).get("docker_image")
               if metadata.is_file() else None, "wall_seconds": round(time.time() - started)}
    (output / "kaggle-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    if not complete:
        raise SystemExit(f"job {job} ended with status {status}")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("job", help="job name, e.g. audit; the kernel is privacyguard-JOB")
    parser.add_argument("--gpu", action="store_true", help="NVIDIA T4 (transformer training only)")
    parser.add_argument("--tpu", action="store_true", help="Kaggle TPU v5e-8 (PyTorch/XLA training and evaluation)")
    parser.add_argument("--accelerator", default=None, help="explicit Kaggle accelerator shape (e.g. TpuV5E8, NvidiaTeslaT4)")
    parser.add_argument("--data-only", action="store_true",
                        help="audit and preparation source bundle without packaged model files")
    parser.add_argument("--baseline", default=None,
                        help="also ship src/ of this commit as baseline/src (evaluation/before_after.py)")
    parser.add_argument("--source", nargs="*", default=[], help="earlier jobs whose output this job reads")
    parser.add_argument("--timeout", type=int, default=None, help="seconds; Kaggle's own limit applies anyway")
    parser.add_argument("--pip", nargs="*", default=[], help="extra pinned packages (name==version)")
    parser.add_argument("--private-release", nargs="*", default=[], metavar="DATASET",
                        help="registered private releases to mount (SHA-256 checked, SR-16)")
    parser.add_argument("--artifact", nargs="*", default=[], type=Path, metavar="DIR",
                        help="research artifact folders with provenance.json (e.g. a Colab export), read as @ART/<name>")
    parser.add_argument("--replace", action="store_true", help="push over an existing job and replace its output")
    parser.add_argument("--fetch", default=FETCH,
                        help="regex of output files to download (never prepared corpora or trained pipelines)")
    parser.add_argument("--work", type=Path,
                        default=Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "kaggle")
    parser.add_argument("--version", type=int, help="collect: exact version of a legacy submission")
    parser.add_argument("--collect", action="store_true",
                        help="do not push; wait for the job pushed last and download its outputs")
    parser.epilog = "COMMAND follows a literal --; everything before it are options of this script."
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args, command = parser.parse_args(argv[:split]), argv[split + 1:]
    if args.collect:
        if command:
            parser.error("--collect takes no COMMAND")
        if args.version is None:
            collect(args.job, args.fetch, args.work)
        else:
            collect(args.job, args.fetch, args.work, version=args.version)
        return 0
    if args.version is not None:
        parser.error("--version requires --collect")
    if not command:
        parser.error("COMMAND is required after --")
    if any(not re.fullmatch(r"[A-Za-z0-9_.+-]+==[A-Za-z0-9_.+-]+", pin) for pin in args.pip):
        parser.error("--pip takes exact pins name==version")
    run(args.job, command, gpu=args.gpu, tpu=args.tpu, sources=args.source, timeout=args.timeout, fetch=args.fetch,
        work_root=args.work, extra_pip=args.pip, replace=args.replace, data_only=args.data_only,
        baseline=args.baseline, private_releases=args.private_release, artifacts=args.artifact,
        accelerator=args.accelerator)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
