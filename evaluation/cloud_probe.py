"""Bounded QR-13 transfer and restart rehearsal. No fitting or evaluation."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from colab_run import ROOT, digest, read, write


def check(condition):
    if not condition:
        raise SystemExit("Cloud rehearsal integrity check failed.")


def reduce_lengths(values, device):
    if device == "tpu":
        import jax
        import jax.numpy as jnp

        chip = jax.devices("tpu")[0]
        batch = jax.device_put(jnp.array(values, dtype=jnp.int32), chip)
        result = batch.sum()
        check(result.devices() == {chip} and chip.platform == "tpu")
        return int(result), chip.device_kind, jax.__version__
    import torch

    target = "cuda" if device == "gpu" else "cpu"
    batch = torch.tensor(values, dtype=torch.int64, device=target)
    result = batch.sum()
    check(result.device.type == target)
    return int(result.item()), torch.cuda.get_device_name() if target == "cuda" else target, torch.__version__


def verify(out, source, device, item):
    """Check the complete transfer against the submitted plan, without opening the corpus."""
    names = ("checkpoint.json", "probe.json")
    check(read(out / "outputs.json") == {name: digest(out / name) for name in names})
    state = read(out / names[0])
    report = read(out / names[1])
    check(state["source"] == source and state["input"] == item["sha256"] and state["device"] == device
          and state["offset"] == item["parsed_samples"] // 2 and report["samples"] == item["parsed_samples"]
          and report["checkpoint_sha256"] == digest(out / names[0])
          and report["characters"] >= state["subtotal"] > 0 and report["hardware"] and report["backend_version"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("device", choices=("cpu", "gpu", "tpu"))
    parser.add_argument("--first-stage", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    check(bool(os.environ.get("COLAB_RELEASE_TAG")) and out.is_relative_to("/content")
          or Path("/kaggle/input").is_dir() and out == Path("/kaggle/working"))
    marker = out / "checkpoint.json"
    report = out / "probe.json"
    check(not report.exists())
    if not args.first_stage and not marker.exists():
        # End the worker after a durable checkpoint and resume in a different process.
        first = subprocess.run([sys.executable, __file__, str(out), args.device, "--first-stage"], timeout=240)
        check(first.returncode == 75 and marker.is_file())
    import real_data

    item = next(row for row in read(ROOT / "evaluation/datasets.json")["datasets"] if row["id"] == "wnut17-train")
    real_data.check_admission(item)
    check(item["role"] == "training" and item["public_redistribution"] is True and "split" not in item)
    data = real_data.fetch(item, None)
    lengths = [len(text) for text, _ in real_data.iter_samples(item, data)]
    check(len(lengths) == item["parsed_samples"])
    mid = len(lengths) // 2
    expected = {"source": read(ROOT / "SOURCE.json"), "device": args.device, "input": item["sha256"],
                "offset": mid, "subtotal": sum(lengths[:mid])}
    if args.first_stage:
        check(not marker.exists())
        write(marker, expected)
        return 75
    saved = read(marker)
    check(saved == expected)
    value, hardware, version = reduce_lengths(lengths[saved["offset"]:], args.device)
    total = saved["subtotal"] + value
    check(total == sum(lengths))
    write(report, {"samples": len(lengths), "characters": total, "hardware": hardware,
                   "backend_version": version, "checkpoint_sha256": digest(marker)})
    write(out / "outputs.json", {p.name: digest(p) for p in (marker, report)})
    verify(out, expected["source"], args.device, item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
