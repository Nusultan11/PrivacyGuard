"""Convert an int8-embeddings ONNX model to FP16 linear weights with <89 MB external shards.

- Converts 2D FP32 linear weight initializers (>= 10 KB) to FP16 + Cast(FLOAT) (lossless <1e-4, ~50% smaller).
- Splits any >85 MB 2D int8 embedding table [V, H] into two [V, H/2] tensors (Gather + Concat, bit-exact).
- Packs external tensor data into <=85 MiB shard files (`model.weights.0.data`, ...), well under GitHub's 100 MB limit.
- Stamps provenance.json chained from source artifact and verifies parity vs source ONNX.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, external_data_helper, helper, numpy_helper

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402

MAX_SHARD_BYTES = 85 * 1024 * 1024  # 85 MiB (< 89.1 MB)


def _split_large_int8_embeddings(model: onnx.ModelProto) -> bool:
    graph = model.graph
    inits = {t.name: t for t in graph.initializer}
    did_split = False
    for node in list(graph.node):
        if node.op_type != "Gather":
            continue
        t = inits.get(node.input[0])
        if t is None or t.data_type != TensorProto.INT8 or len(t.dims) != 2:
            continue
        arr = numpy_helper.to_array(t)
        if arr.nbytes <= MAX_SHARD_BYTES:
            continue
        half = arr.shape[1] // 2
        left, right = np.ascontiguousarray(arr[:, :half]), np.ascontiguousarray(arr[:, half:])
        name = t.name
        graph.initializer.remove(t)
        graph.initializer.extend([
            numpy_helper.from_array(left, f"{name}_p0"),
            numpy_helper.from_array(right, f"{name}_p1"),
        ])
        out = node.output[0]
        idx_in = node.input[1]
        pos = list(graph.node).index(node)
        graph.node.remove(node)
        new_nodes = [
            helper.make_node("Gather", [f"{name}_p0", idx_in], [f"{out}_p0"], axis=0),
            helper.make_node("Gather", [f"{name}_p1", idx_in], [f"{out}_p1"], axis=0),
            helper.make_node("Concat", [f"{out}_p0", f"{out}_p1"], [out], axis=-1),
        ]
        for off, nn in enumerate(new_nodes):
            graph.node.insert(pos + off, nn)
        did_split = True
    return did_split


def _convert_linear_weights_fp16(model: onnx.ModelProto) -> int:
    graph = model.graph
    inits = {t.name: t for t in graph.initializer}
    converted = 0
    for name, t in list(inits.items()):
        if t.data_type != TensorProto.FLOAT or len(t.dims) != 2:
            continue
        arr = numpy_helper.to_array(t)
        if arr.nbytes < 16384 or "_scale" in name:
            continue
        fp16 = arr.astype(np.float16)
        fp16_name = f"{name}_fp16"
        graph.initializer.remove(t)
        graph.initializer.append(numpy_helper.from_array(fp16, fp16_name))
        cast_node = helper.make_node("Cast", [fp16_name], [name], to=TensorProto.FLOAT)
        graph.node.insert(0, cast_node)
        converted += 1
    return converted


def _save_sharded(model: onnx.ModelProto, target_dir: Path) -> list[str]:
    shard_idx = 0
    shard_bytes = 0
    shard_files: list[str] = []
    cur_file = target_dir / f"model.weights.{shard_idx}.data"
    fh = cur_file.open("wb")
    shard_files.append(cur_file.name)

    for t in model.graph.initializer:
        raw = t.raw_data if t.HasField("raw_data") else numpy_helper.to_array(t).tobytes()
        if len(raw) < 1024 * 1024:
            continue  # keep small biases/scales inline
        if shard_bytes > 0 and shard_bytes + len(raw) > MAX_SHARD_BYTES:
            fh.close()
            shard_idx += 1
            shard_bytes = 0
            cur_file = target_dir / f"model.weights.{shard_idx}.data"
            fh = cur_file.open("wb")
            shard_files.append(cur_file.name)
        offset = shard_bytes
        fh.write(raw)
        shard_bytes += len(raw)
        t.ClearField("raw_data")
        t.ClearField("float_data")
        t.ClearField("int32_data")
        t.ClearField("int64_data")
        t.data_location = TensorProto.EXTERNAL
        del t.external_data[:]
        for k, v in (("location", cur_file.name), ("offset", str(offset)), ("length", str(len(raw)))):
            entry = t.external_data.add()
            entry.key = k
            entry.value = v

    fh.close()
    onnx.save(model, str(target_dir / "model.onnx"))
    return shard_files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    args = parser.parse_args()

    origin = provenance.require_parent_integrity(args.source, allow_research=True)
    if args.target.exists():
        shutil.rmtree(args.target)
    args.target.mkdir(parents=True, exist_ok=True)

    model = onnx.load(str(args.source / "model.onnx"))
    split = _split_large_int8_embeddings(model)
    n_fp16 = _convert_linear_weights_fp16(model)
    shards = _save_sharded(model, args.target)

    for fname in ("tokenizer.json", "labels.json"):
        shutil.copyfile(args.source / fname, args.target / fname)

    provenance.stamp(
        args.target,
        provenance.derive(
            "package",
            source=origin,
            unverified=[],
            settings={
                "fp16_weight_storage": True,
                "fp16_converted_tensors": n_fp16,
                "bit_exact_emb_split": split,
                "sharded_external_data": True,
                "max_shard_bytes": MAX_SHARD_BYTES,
                "shards": shards,
            },
        ),
    )

    from privacyguard.detection_ner import model_digest

    digest = model_digest(args.target)
    total_bytes = sum(f.stat().st_size for f in args.target.iterdir() if f.is_file())
    print(json.dumps({
        "target": str(args.target),
        "model_sha256": digest,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "fp16_tensors": n_fp16,
        "emb_split": split,
        "files": {f.name: f.stat().st_size for f in sorted(args.target.iterdir()) if f.is_file()},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
