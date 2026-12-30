"""V29 ONNX export (opset 17), INT8 per-row embedding quantization, provenance stamping, and parity verification."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch
from tokenizers import Tokenizer

import provenance as pv
import v29 as v
from train_transformer import quantize_embeddings_per_row
from v29_dev import decode_all, load_trained, predict_raw_scores
from v29_train import _pad2d


def export_arm(root: Path, arm: str, *, thresholds: tuple[float, float, float] | None = None) -> dict:
    model, manifest, source = load_trained(root, arm)
    backbone = manifest["backbone"]
    spec = v.BACKBONES[backbone]
    v.verify(backbone, include_partial=(manifest["profile"] == "v29_partial"))

    if thresholds is None:
        dev_path = root / "dev" / f"{arm}.json"
        if dev_path.is_file():
            thresholds = tuple(v.read(dev_path)["best_thresholds"])
        else:
            thresholds = (0.0, 0.0, 0.0)

    tok_path = spec["path"] / "tokenizer.json"
    tok = Tokenizer.from_file(str(tok_path))
    pad_id = tok.token_to_id("<pad>") if tok.token_to_id("<pad>") is not None else 0

    # Dummy trace inputs from verified corpus
    sample_texts = ["Alpha Beta Corp met Jane Doe in Astana.", "ТОО Алатау ЖШС 2026."]
    _, ids, first, last = v.encode(tok, sample_texts)
    ids_np = _pad2d(ids, pad_id)
    mask_np = (np.arange(ids_np.shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]).astype(np.int64)
    first_np = _pad2d(first, 0)
    last_np = _pad2d(last, 0)
    dummy = tuple(torch.from_numpy(x) for x in (ids_np, mask_np, first_np, last_np))

    export_root = root / "exports" / arm
    export_root.mkdir(parents=True, exist_ok=True)
    result = {"arm": arm, "backbone": backbone, "thresholds": list(thresholds), "variants": {}}

    cfg_payload = {
        "schema": "privacyguard.v29_span_model.v1",
        "backbone": backbone,
        "labels": list(v.LABELS),
        "width": v.WIDTH,
        "thresholds": list(thresholds),
        "pad_id": pad_id,
    }

    prev_source = source
    for variant, stage in (("fp32", "export"), ("int8", "quantize")):
        folder = export_root / variant
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        onnx_path = folder / "model.onnx"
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
        else:
            quantize_embeddings_per_row(export_root / "fp32" / "model.onnx", onnx_path)
        shutil.copyfile(tok_path, folder / "tokenizer.json")
        (folder / "span_config.json").write_text(json.dumps(cfg_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        pv.stamp(
            folder,
            pv.derive(
                stage,
                source=prev_source,
                settings={
                    "variant": variant,
                    "opset": 17,
                    "thresholds": list(thresholds),
                    "code": pv.file_sha256(Path(__file__)),
                },
            ),
        )
        prev_source = pv.require_parent_integrity(folder, allow_research=False)
        assessment = pv.assess(prev_source)
        total_bytes = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
        result["variants"][variant] = {
            "sha256": prev_source["artifact"]["sha256"],
            "provenance": pv.file_sha256(folder / pv.FILE),
            "model_sha256": pv.file_sha256(onnx_path),
            "bytes": total_bytes,
            "mb": round(total_bytes / (1024 * 1024), 2),
            "ancestry": assessment["ancestry_status"],
            "deployable": assessment["deployable"],
            "obligations": assessment["obligations"],
        }
        print(f"[export:{arm}:{variant}] {result['variants'][variant]['mb']} MB sha={result['variants'][variant]['sha256'][:12]}", flush=True)

    # Verify ONNX inference parity against PyTorch on all 3,909 dev lines
    rows, _ = v.select_dev()
    texts = [r["text"] for r in rows]
    pt_scores = predict_raw_scores(model, tok, texts)
    pt_preds = decode_all(pt_scores, thresholds)

    import v29_runtime as rt

    parity = {}
    for variant in ("fp32", "int8"):
        pred_fn = rt.session(export_root / variant, expected_sha256=result["variants"][variant]["sha256"])
        ort_preds = pred_fn(texts)
        exact_match = sum(a == b for a, b in zip(pt_preds, ort_preds, strict=True))
        v27_match = sum(
            a == b
            for r, a, b in zip(rows, pt_preds, ort_preds, strict=True)
            if r["dataset"] in v.DEV[:5]
        )
        v27_total = sum(1 for r in rows if r["dataset"] in v.DEV[:5])
        ext_match = sum(
            a == b
            for r, a, b in zip(rows, pt_preds, ort_preds, strict=True)
            if r["dataset"] not in v.DEV[:5]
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
