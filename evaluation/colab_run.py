"""Run one research job in a hosted Colab runtime (QR-13).

    colab_run.py bundle DIRECTORY [--data-only]        (workstation: verified source bundle)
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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "privacyguard-code.bin"
PYTHON = (3, 13, 16)
LOCK = ROOT / "evaluation" / "colab-requirements.txt"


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


def prepare_bundle(directory: Path, *, data_only: bool = False) -> None:
    """`data_only` leaves the packaged models out (training, tuning and export do not read them), which
    keeps the upload small: the Colab CLI fails on uploads of about 100 MB."""
    from kaggle_run import _pins, build_archive

    status = subprocess.check_output(["git", "status", "--porcelain", "--", "src", "evaluation",
                                      "installer/requirements.lock"], cwd=ROOT, text=True)
    if status.strip():
        raise SystemExit("Commit the source and configuration before creating the Colab bundle.")
    pins = [line for line in LOCK.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    if not set(_pins()) <= set(pins):
        raise SystemExit("Update the Colab package lock to match the product detection pins.")
    source, info = build_archive(data_only=data_only)
    if info["src_modified"]:
        raise SystemExit("Use a clean checkout for research submissions.")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ARCHIVE).write_bytes(source)
    write(directory / "bundle.json", {**info, "archive_sha256": digest(directory / ARCHIVE),
                                      "python": list(PYTHON), "packages": pins})


def hosted_colab() -> None:
    if not os.environ.get("COLAB_RELEASE_TAG") or not Path("/content").is_dir():
        raise SystemExit("This command requires a hosted Google Colab runtime.")


def check_resume(out: Path, source: dict, command: list[str]) -> dict | None:
    """Bind retries to their exact recipe, including interrupted first attempts."""
    plan = out / "plan.json"
    receipt = out / "environment.json"
    expected = {"source": source, "command": command}
    previous = None
    for path in (plan, receipt):
        if path.exists():
            try:
                existing = read(path)
            except (OSError, ValueError):
                raise SystemExit("Cannot resume an unreadable job record.") from None
            if not isinstance(existing, dict) or any(existing.get(k) != v for k, v in expected.items()):
                raise SystemExit("Changed source or command requires a new job.")
            if path == receipt:
                previous = existing
    if not plan.exists():
        if previous is None and any(out.iterdir()):
            raise SystemExit("Cannot resume unbound outputs.")
        write(plan, expected)
    return previous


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
    source = read(ROOT / "SOURCE.json")
    previous = check_resume(out, source, command)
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
              "source": source, "command": command,
              "seconds": round(time.time() - started, 1), "exit_code": status}
    record["attempts"] = [*(previous or {}).get("attempts", []), {k: record[k] for k in ("gpu", "seconds", "exit_code")}]
    write(out / "environment.json", record)
    return status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    bundle = actions.add_parser("bundle")
    bundle.add_argument("directory", type=Path)
    bundle.add_argument("--data-only", action="store_true", help="leave the packaged models out")
    job = actions.add_parser("job")
    job.add_argument("name")
    job.add_argument("--root", type=Path, default=Path("/content/privacyguard-jobs"))
    split = sys.argv.index("--") if "--" in sys.argv else len(sys.argv)
    args = parser.parse_args(sys.argv[1:split])
    if args.action == "bundle":
        prepare_bundle(args.directory, data_only=args.data_only)
    else:
        raise SystemExit(run_job(args.name, args.root, sys.argv[split + 1:]))


if __name__ == "__main__":
    main()
