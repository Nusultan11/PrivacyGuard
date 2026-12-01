"""Modal backend of the AI-assisted annotation workflow (evaluation/annotate_run.py, QR-15).

    modal run --detach evaluation/modal_annotate.py --job JOB --stage smoke|pilot|annotate

Stages and outputs are those of `annotate_run.execute`, with the `modal` profile of the registered
annotation models and `annotate_run.ROLES["modal"]`. The source bundle is the one
`evaluation/modal_run.py` builds (tracked files, SHA-256 verified in the container). The RusLawOD
shards come from the private volume `privacyguard-public-datasets`, the selection from
`privacyguard-runs/ru-admin-heldout-select-20261201`, and weights from their pinned Hugging Face
revisions into the private volume `privacyguard-annotation-models` (downloaded on CPU first). Each
model runs in its own GPU class with fallback GPU types. Documents, model responses and releases
stay in `privacyguard-runs/JOB` and `privacyguard-runs/annotation-cache`; only aggregate `*.json`
and `*.log` files return to the workstation.
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
SELECTION = "ru-admin-heldout-select-20261201/selection.json"
VLLM = ("vllm==0.11.0", "transformers==4.57.1")  # vLLM 0.11 predates the transformers 5 tokenizer API
FETCH_SUFFIXES = (".json", ".log")
MAX_FETCH = 4 * 1024 * 1024

app = modal.App("privacyguard-annotation")
gpu_image = modal.Image.debian_slim(python_version="3.12").pip_install(*VLLM).env(
    {"HF_HOME": "/models/hf", "HF_HUB_DISABLE_TELEMETRY": "1", "VLLM_NO_USAGE_STATS": "1",
     "DO_NOT_TRACK": "1"})
cpu_image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    str(ROOT / "tests" / "requirements-linux.lock")).pip_install("pyarrow==23.0.1")
data_volume = modal.Volume.from_name("privacyguard-public-datasets", create_if_missing=True)
runs_volume = modal.Volume.from_name("privacyguard-runs", create_if_missing=True)
models_volume = modal.Volume.from_name("privacyguard-annotation-models", create_if_missing=True)


# GPU types in order of preference per annotation model; equal to `runtime.gpu` in evaluation/models.json.
GPUS = {
    "gpt-oss-120b": ["H100:2", "H200", "B200", "A100-80GB:2"],
    "mistral-small-3.2-24b": ["H100", "H200", "A100-80GB", "B200"],
    "qwen3-32b": ["H100", "H200", "A100-80GB", "B200"],
    "qwen3-235b-a22b-instruct-2507-fp8": ["H100:4", "H200:4", "B200:2", "A100-80GB:4"],
}


class _Annotator:
    """vLLM chat inference of one pinned annotation model; tensor parallel over every granted GPU."""

    def _load(self):
        import torch
        from huggingface_hub import snapshot_download
        from vllm import LLM

        spec = json.loads(self.spec)
        runtime = spec["runtime"]["modal"]
        path = snapshot_download(spec["repo"], revision=spec["revision"],
                                 ignore_patterns=spec["runtime"].get("ignore_patterns"))
        self.chat = spec["runtime"].get("chat_kwargs", {})
        self.device = f"{torch.cuda.device_count()}x {torch.cuda.get_device_name(0)}"
        self.llm = LLM(model=path, tensor_parallel_size=torch.cuda.device_count(),
                       max_model_len=runtime.get("max_model_len", 16384), seed=0,
                       gpu_memory_utilization=0.9, **runtime.get("vllm_kwargs", {}))

    def _generate(self, conversations, max_tokens, temperature, seed):
        from vllm import SamplingParams

        params = SamplingParams(temperature=temperature, max_tokens=max_tokens, seed=seed)
        outputs = self.llm.chat(conversations, params, use_tqdm=False,
                                **({"chat_template_kwargs": self.chat} if self.chat else {}))
        return {"device": self.device, "texts": [output.outputs[0].text for output in outputs]}


def _annotator(gpus):
    return app.cls(image=gpu_image, gpu=gpus, volumes={"/models": models_volume}, timeout=4 * 3600,
                   scaledown_window=1500)


@_annotator(GPUS["gpt-oss-120b"])
class GptOss(_Annotator):
    spec: str = modal.parameter()

    @modal.enter()
    def load(self):
        self._load()

    @modal.method()
    def generate(self, conversations: list, max_tokens: int, temperature: float, seed: int) -> dict:
        return self._generate(conversations, max_tokens, temperature, seed)


@_annotator(GPUS["mistral-small-3.2-24b"])
class MistralSmall(_Annotator):
    spec: str = modal.parameter()

    @modal.enter()
    def load(self):
        self._load()

    @modal.method()
    def generate(self, conversations: list, max_tokens: int, temperature: float, seed: int) -> dict:
        return self._generate(conversations, max_tokens, temperature, seed)


@_annotator(GPUS["qwen3-32b"])
class Qwen32(_Annotator):
    spec: str = modal.parameter()

    @modal.enter()
    def load(self):
        self._load()

    @modal.method()
    def generate(self, conversations: list, max_tokens: int, temperature: float, seed: int) -> dict:
        return self._generate(conversations, max_tokens, temperature, seed)


@_annotator(GPUS["qwen3-235b-a22b-instruct-2507-fp8"])
class Qwen235(_Annotator):
    spec: str = modal.parameter()

    @modal.enter()
    def load(self):
        self._load()

    @modal.method()
    def generate(self, conversations: list, max_tokens: int, temperature: float, seed: int) -> dict:
        return self._generate(conversations, max_tokens, temperature, seed)


ANNOTATORS = {"gpt-oss-120b": GptOss, "mistral-small-3.2-24b": MistralSmall, "qwen3-32b": Qwen32,
              "qwen3-235b-a22b-instruct-2507-fp8": Qwen235}


@app.function(image=gpu_image, volumes={"/models": models_volume}, cpu=8.0, memory=16384, timeout=4 * 3600)
def prefetch(spec: str) -> dict:
    """Pinned weights of one annotation model into the private model volume, on CPU, so that GPU
    containers only load them. Returns the file list with the hub's SHA-256 of every weight file."""
    from huggingface_hub import HfApi, snapshot_download

    spec = json.loads(spec)
    ignore = spec["runtime"].get("ignore_patterns")
    snapshot_download(spec["repo"], revision=spec["revision"], ignore_patterns=ignore, max_workers=16)
    models_volume.commit()
    info = HfApi().model_info(spec["repo"], revision=spec["revision"], files_metadata=True)
    import fnmatch

    files = {s.rfilename: (s.lfs.sha256 if s.lfs else None) for s in info.siblings
             if not any(fnmatch.fnmatch(s.rfilename, pattern) for pattern in ignore or ())}
    return {"id": spec["id"], "revision": info.sha, "files": len(files),
            "weights_sha256": {name: sha for name, sha in sorted(files.items()) if sha}}


@app.function(image=cpu_image, volumes={"/data": data_volume, "/runs": runs_volume}, cpu=4.0, memory=32768,
              timeout=20 * 3600)
def pipeline(job: str, stage: str, archive: bytes, expected: str) -> dict:
    import gzip
    import io
    import platform
    import tarfile

    if hashlib.sha256(archive).hexdigest() != expected:
        raise SystemExit("source archive checksum mismatch")
    code = Path("/tmp/privacyguard")
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(archive))) as bundle:
        bundle.extractall(code, filter="data")
    sys.path[:0] = [str(code / "evaluation"), str(code / "src")]
    import annotate_run  # noqa: E402

    specs = annotate_run.registry_specs("modal")
    roles = annotate_run.ROLES["modal"]
    for model, spec in specs.items():
        if spec["runtime"]["modal"]["gpu"] != GPUS[model]:
            raise SystemExit(f"{model}: GPU types differ from the register")
    used = sorted(specs) if stage in {"smoke", "pilot"} else sorted(
        set(roles["extractors"]) | {roles["adjudicator"], roles["verifier"]})
    weights = {entry["id"]: entry for entry in prefetch.map([json.dumps(specs[m]) for m in used])}
    if any(entry["revision"] != specs[m]["revision"] for m, entry in weights.items()):
        raise SystemExit("a model revision differs from the register")

    def backend(model):
        worker = ANNOTATORS[model](spec=json.dumps(specs[model]))
        return lambda conversations, max_tokens, temperature, seed: worker.generate.remote(
            conversations, max_tokens, temperature, seed)

    out = Path("/runs") / job
    out.mkdir(parents=True, exist_ok=False)
    report = annotate_run.execute(stage, out, specs, roles, backend, cache=Path("/runs") / "annotation-cache",
                                  data_cache=Path("/data/cache"), shards=Path("/data"),
                                  selection=Path("/runs") / SELECTION, commit=runs_volume.commit)
    report["weights"] = weights
    report["environment"].update({"provider": "Modal", "vllm": VLLM, "source_sha256": expected,
                                  "cpu_python": platform.python_version()})
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    runs_volume.commit()
    return {path.name: path.read_bytes() for path in sorted(out.iterdir())
            if path.is_file() and path.suffix in FETCH_SUFFIXES and path.stat().st_size <= MAX_FETCH}


@app.local_entrypoint()
def main(job: str, stage: str, work: str = ""):
    sys.path.insert(0, str(ROOT / "evaluation"))
    import kaggle_run

    if stage not in {"smoke", "pilot", "annotate"}:
        raise SystemExit("stage is smoke, pilot or annotate")
    target = Path(work) if work else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / \
        "research" / "modal" / job
    if target.resolve().is_relative_to(ROOT):
        raise SystemExit("the work folder must be outside the repository")
    archive, source = kaggle_run.build_archive(data_only=True)
    expected = hashlib.sha256(archive).hexdigest()
    results = pipeline.remote(job, stage, archive, expected)
    target.mkdir(parents=True, exist_ok=False)
    for name, data in results.items():
        if not name.endswith(FETCH_SUFFIXES) or "/" in name or len(data) > MAX_FETCH:
            raise SystemExit("the runtime returned a file outside the aggregate allow-list")
        (target / name).write_bytes(data)
    receipt = {"provider": "Modal", "app": "privacyguard-annotation", "job": job, "stage": stage, "source": source,
               "source_archive_sha256": expected, "volumes": {"runs": f"privacyguard-runs/{job}",
                                                              "models": "privacyguard-annotation-models"},
               "fetched": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(results.items())}}
    (target / "modal-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"work": str(target), "fetched": sorted(results)}, indent=1))
