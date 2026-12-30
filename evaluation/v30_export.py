"""V30 ONNX export (opset 17), Latin+Cyrillic vocabulary pruning, per-row INT8 embedding quantization,
optional FP16 linear weight compression, provenance stamping, and QR-07 parity verification."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import onnx
import torch
from onnx import TensorProto, helper, numpy_helper
from tokenizers import Tokenizer

import provenance as pv
import train_transformer as tt
import v29_dev as v29d
import v30 as v
from v29_train import _pad2d
from v30_dev import decode_all_cal, load_trained_v30


def prune_unigram_tokenizer(tok_path: Path) -> tuple[dict, list[int]]:
    tok_json = json.loads(tok_path.read_text(encoding="utf-8"))
    had_type = "type" in tok_json["model"]
    if not had_type and "unk_id" in tok_json["model"]:
        tok_json["model"]["type"] = "Unigram"
    pruned, keep = tt.prune_vocabulary(tok_json)
    if not had_type:
        pruned["model"].pop("type", None)
    return pruned, keep


def compress_linear_weights_fp16(source: Path, target: Path, min_elements: int = 16384) -> int:
    """Store large FP32 2D weight initializers (transformer MatMul/Gemm weights) as FP16 with
    Cast-to-FP32 on load. Halves disk/deployment footprint while preserving FP32 CPU compute."""
    model = onnx.load(str(source))
    graph = model.graph
    inits = {item.name: item for item in graph.initializer}
    converted = 0
    for name, init in list(inits.items()):
        if init.data_type != TensorProto.FLOAT or len(init.dims) != 2:
            continue
        if int(np.prod(init.dims)) < min_elements:
            continue
        if "embedding" in name.lower():
            continue
        arr = numpy_helper.to_array(init).astype(np.float16)
        fp16_name = f"{name}_fp16"
        graph.initializer.remove(init)
        graph.initializer.append(numpy_helper.from_array(arr, fp16_name))
        cast_node = helper.make_node("Cast", [fp16_name], [name], to=TensorProto.FLOAT)
        graph.node.insert(0, cast_node)
        converted += 1
    onnx.checker.check_model(model)
    onnx.save(model, str(target))
    return converted


def export_arm(
    root: Path,
    arm: str,
    *,
    variants: tuple[str, ...] = ("fp32", "pruned_int8", "pruned_int8_fp16"),
) -> dict:
    model, manifest, source = load_trained_v30(root, arm)
    backbone = manifest["backbone"]
    spec = v.BACKBONES[backbone]
    v.verify(backbone, include_partial=True)

    dev_rec = v.read(root / "dev" / f"{arm}.json")
    thresholds = tuple(dev_rec["best_thresholds"])
    temperature = float(dev_rec.get("temperature", 1.0))

    tok_path = spec["path"] / "tokenizer.json"
    tok = Tokenizer.from_file(str(tok_path))
    pad_id = tok.token_to_id("<pad>") if tok.token_to_id("<pad>") is not None else 0

    pruned_tok_json, keep = prune_unigram_tokenizer(tok_path)
    pruned_pad_id = keep.index(pad_id)

    sample_texts = ["Alpha Beta Corp met Jane Doe in Astana.", "ТОО Алатау ЖШС 2026."]
    _, ids, first, last = v.encode(tok, sample_texts)
    ids_np = _pad2d(ids, pad_id)
    mask_np = (np.arange(ids_np.shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]).astype(np.int64)
    first_np = _pad2d(first, 0)
    last_np = _pad2d(last, 0)
    dummy = tuple(torch.from_numpy(x) for x in (ids_np, mask_np, first_np, last_np))

    export_root = root / "exports" / arm
    export_root.mkdir(parents=True, exist_ok=True)
    result = {
        "arm": arm,
        "backbone": backbone,
        "num_layers": manifest.get("num_layers"),
        "thresholds": list(thresholds),
        "temperature": temperature,
        "vocab_pruned": {"orig": len(tok.get_vocab()), "pruned": len(keep)},
        "variants": {},
    }

    fp32_dir = export_root / "fp32"
    prev_fp32_source = None

    for variant in variants:
        folder = export_root / variant
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        onnx_path = folder / "model.onnx"
        is_pruned = variant.startswith("pruned_")
        v_pad_id = pruned_pad_id if is_pruned else pad_id

        if variant == "fp32":
            names = ["ids", "mask", "first", "last"]
            axes = {name: {0: "batch", 1: "pieces" if i < 2 else "words"} for i, name in enumerate(names)}
            torch.onnx.export(
                model.cpu().eval(),
                dummy,
                str(onnx_path),
                input_names=names,
                output_names=["scores"],
                dynamic_axes={**axes, "scores": {0: "batch", 1: "words", 2: "words"}},
                opset_version=17,
                dynamo=False,
            )
            shutil.copyfile(tok_path, folder / "tokenizer.json")
            stage = "export"
            parent_src = source
            extra_meta = {}
        elif variant == "pruned_int8":
            tt.quantize_embeddings_per_row(fp32_dir / "model.onnx", onnx_path, rows=keep)
            (folder / "tokenizer.json").write_text(
                json.dumps(pruned_tok_json, ensure_ascii=False), encoding="utf-8"
            )
            stage = "quantize"
            parent_src = prev_fp32_source
            extra_meta = {"vocab_pruned": len(keep)}
        elif variant == "pruned_int8_fp16":
            stage_tmp = folder / "stage.onnx"
            tt.quantize_embeddings_per_row(fp32_dir / "model.onnx", stage_tmp, rows=keep)
            n_conv = compress_linear_weights_fp16(stage_tmp, onnx_path)
            stage_tmp.unlink()
            (folder / "tokenizer.json").write_text(
                json.dumps(pruned_tok_json, ensure_ascii=False), encoding="utf-8"
            )
            stage = "quantize"
            parent_src = prev_fp32_source
            extra_meta = {"vocab_pruned": len(keep), "fp16_linear_tensors": n_conv}
        else:
            raise ValueError(f"Unknown variant: {variant}")

        cfg_payload = {
            "schema": "privacyguard.v30_span_model.v1",
            "backbone": backbone,
            "num_layers": manifest.get("num_layers"),
            "labels": list(v.LABELS),
            "width": v.WIDTH,
            "thresholds": list(thresholds),
            "temperature": temperature,
            "pad_id": v_pad_id,
            "variant": variant,
        }
        (folder / "span_config.json").write_text(
            json.dumps(cfg_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        pv.stamp(
            folder,
            pv.derive(
                stage,
                source=parent_src,
                settings={
                    "variant": variant,
                    "opset": 17,
                    "thresholds": list(thresholds),
                    "temperature": temperature,
                    "code": pv.file_sha256(Path(__file__)),
                    **extra_meta,
                },
            ),
        )
        cur_src = pv.require_parent_integrity(folder, allow_research=False)
        if variant == "fp32":
            prev_fp32_source = cur_src
        assessment = pv.assess(cur_src)
        total_bytes = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
        result["variants"][variant] = {
            "sha256": cur_src["artifact"]["sha256"],
            "provenance": pv.file_sha256(folder / pv.FILE),
            "model_sha256": pv.file_sha256(onnx_path),
            "bytes": total_bytes,
            "mb": round(total_bytes / (1024 * 1024), 2),
            "ancestry": assessment["ancestry_status"],
            "deployable": assessment["deployable"],
            "obligations": assessment["obligations"],
            **extra_meta,
        }
        print(
            f"[export:{arm}:{variant}] {result['variants'][variant]['mb']} MB "
            f"sha={result['variants'][variant]['sha256'][:12]} ancestry={assessment['ancestry_status']}",
            flush=True,
        )

    # Verify ONNX parity against PyTorch FP32 on ALL 3,909 dev lines (QR-07 criterion 5 >= 99%)
    rows, _ = v.v29.select_dev()
    texts = [r["text"] for r in rows]
    pt_scores = v29d.predict_raw_scores(model, tok, texts)
    pt_preds = decode_all_cal(pt_scores, thresholds, temperature=temperature)

    import v30_runtime as rt

    parity = {}
    for variant in variants:
        pred_fn = rt.session(export_root / variant, expected_sha256=result["variants"][variant]["sha256"])
        ort_preds = pred_fn(texts)
        exact_match = sum(a == b for a, b in zip(pt_preds, ort_preds, strict=True))
        v27_match = sum(
            a == b for r, a, b in zip(rows, pt_preds, ort_preds, strict=True) if r["dataset"] in v.DEV_V29[:5]
        )
        v27_total = sum(1 for r in rows if r["dataset"] in v.DEV_V29[:5])
        ext_match = sum(
            a == b for r, a, b in zip(rows, pt_preds, ort_preds, strict=True) if r["dataset"] not in v.DEV_V29[:5]
        )
        ext_total = len(rows) - v27_total
        parity[variant] = {
            "all_exact": exact_match,
            "all_total": len(rows),
            "all_rate": round(exact_match / len(rows), 6),
            "v27_exact": v27_match,
            "v27_total": v27_total,
            "ext_exact": ext_match,
            "ext_total": ext_total,
            "qr07_pass": (exact_match / len(rows)) >= 0.99,
        }
        print(f"[parity:{arm}:{variant}] {exact_match}/{len(rows)} ({100.0 * exact_match / len(rows):.2f}%)", flush=True)

    result["parity"] = parity
    (export_root / "export.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--arm", required=True)
    args = ap.parse_args()
    export_arm(args.root, args.arm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
