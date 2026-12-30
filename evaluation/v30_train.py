"""V30 unified multilingual contextual span trainer:
- Balanced continuation with ALL-CAPS augmentation and calibrated class weights (pos_weight=1.25)
- Gold-priority V20 hard-span transfer
- Cross-architecture gold-guarded span-level soft-logit KL distillation (XLM-R -> E5)
- Optional depth-pruned 8-layer student initialization for quality-efficiency frontier
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from tokenizers import Tokenizer
from torch import nn
from transformers import AutoConfig, AutoModel

import provenance as pv
import v29
import v30 as v
from v29_train import SpanHead, UnifiedSpanModel, _make_epoch_batches, _make_targets, _pad2d


def load_encoder_v30(
    backbone: str,
    *,
    num_layers: int | None = None,
    attn: str = "sdpa",
    grad_ckpt: bool = False,
) -> nn.Module:
    bpath = v.resolve_backbone_path(backbone)
    cfg = AutoConfig.from_pretrained(bpath, local_files_only=True)
    if num_layers is not None:
        cfg.num_hidden_layers = num_layers
    cfg._attn_implementation = attn
    model = AutoModel.from_pretrained(bpath, config=cfg, local_files_only=True, use_safetensors=True)
    if grad_ckpt:
        model.gradient_checkpointing_enable()
    return model


def _preencode_v30(
    tok: Tokenizer,
    rows: list[dict],
    teacher_map: dict[str, list] | None,
    soft_map: dict[str, list] | None,
    reg: dict,
    *,
    uppercase_prob: float = 0.06,
    seed: int = 30,
) -> tuple[list[dict], dict]:
    rng = random.Random(seed + 101)
    augmented: list[dict] = []
    aug_stats = Counter()
    for r in rows:
        augmented.append(r)
        if not r.get("partial") and uppercase_prob > 0.0:
            has_target = any(k in v.LABELS[:2] for _, _, k in r["spans"])
            p = uppercase_prob if has_target else uppercase_prob * 0.5
            if rng.random() < p:
                up = v.uppercase_row(r)
                if up is not None:
                    augmented.append(up)
                    aug_stats["upper_pos" if has_target else "upper_neg"] += 1

    items = []
    batch_sz = 256
    soft_kept_total = 0
    soft_dropped_total = 0
    for start in range(0, len(augmented), batch_sz):
        chunk = augmented[start : start + batch_sz]
        ts_list, ids_list, first_list, last_list = v.encode(tok, [r["text"] for r in chunk])
        for r, ts, ids, first, last in zip(chunk, ts_list, ids_list, first_list, last_list, strict=True):
            aligned = v.align(ts, r["spans"])
            v.require(aligned is not None, "ALIGN_FAILED")
            h = v.digest(r["text"])
            t_aligned = None
            if teacher_map is not None:
                raw_t = teacher_map.get(h, [])
                if raw_t:
                    first_map = {t.start(): idx for idx, t in enumerate(ts)}
                    last_map = {t.end(): idx for idx, t in enumerate(ts)}
                    t_aligned = []
                    for a, b, k in raw_t:
                        if k in v.LABELS[:2] and a in first_map and b in last_map:
                            ti, tj = first_map[a], last_map[b]
                            if 0 <= tj - ti < v.WIDTH:
                                t_aligned.append((ti, tj, v.LABELS.index(k) + 1))
                else:
                    t_aligned = []

            soft_kept = None
            if soft_map is not None and not r.get("augmented_upper"):
                raw_soft = soft_map.get(h)
                if raw_soft:
                    soft_kept = v.filter_soft_teacher_spans(
                        raw_soft,
                        aligned,
                        unknown=r.get("unknown") or [],
                        partial=bool(r.get("partial", False)),
                        ts=ts,
                    )
                    soft_kept_total += len(soft_kept)
                    soft_dropped_total += len(raw_soft) - len(soft_kept)

            is_ai = not reg[r["dataset"]]["annotation"].get("human_verified", False)
            items.append({
                "dataset": r["dataset"],
                "hash": v.digest(json.dumps({"d": r["dataset"], "t": r["text"], "p": bool(r.get("partial"))}, sort_keys=True)),
                "ids": ids,
                "first": first,
                "last": last,
                "ts": ts,
                "aligned": aligned,
                "unknown": r.get("unknown") or [],
                "partial": bool(r.get("partial", False)),
                "augmented_upper": bool(r.get("augmented_upper", False)),
                "teacher": t_aligned,
                "soft": soft_kept,
                "is_ai": is_ai,
            })
    aug_stats["soft_spans_kept"] = soft_kept_total
    aug_stats["soft_spans_filtered_by_gold_guard"] = soft_dropped_total
    return items, dict(aug_stats)


def train_arm(
    root: Path,
    arm: str,
    *,
    backbone: str = "e5-small",
    num_layers: int | None = None,
    epochs: int = 1,
    batch_size: int = 32,
    grad_accum: int = 1,
    encoder_lr: float = 1.5e-5,
    head_lr: float = 1.5e-4,
    pos_weight: float = 1.25,
    partial_weight: float = 0.25,
    uppercase_prob: float = 0.06,
    kd_alpha: float = 0.35,
    kd_temp: float = 2.0,
    freeze_embeddings: bool = True,
    grad_ckpt: bool = True,
    init_dir: Path | None = None,
    teacher_path: Path | None = None,
    soft_teacher_path: Path | None = None,
    data_dir: Path | None = None,
    seed: int = 30,
) -> dict:
    corpus = v.verify(backbone, include_partial=True, data_dir=data_dir)
    spec = v.BACKBONES[backbone]
    bpath = v.resolve_backbone_path(backbone)
    reg = {i["id"]: i for i in v.read(Path(__file__).with_name("datasets.json"))["datasets"]}

    rows, counts = v.select_v30_continue()

    teacher_map = None
    teacher_meta = None
    if teacher_path is not None:
        teacher_meta = v.read(teacher_path.with_suffix(".meta.json"))
        teacher_map = {}
        with teacher_path.open("rb") as fh:
            for line in fh:
                rec = json.loads(line)
                teacher_map[rec["h"]] = rec["spans"]
        print(f"[{arm}] Loaded {len(teacher_map)} V20 hard teacher records", flush=True)

    soft_map = None
    soft_meta = None
    if soft_teacher_path is not None:
        soft_meta = v.read(soft_teacher_path.with_suffix(".meta.json"))
        soft_map = {}
        with soft_teacher_path.open("rb") as fh:
            for line in fh:
                rec = json.loads(line)
                soft_map[rec["h"]] = rec["soft"]
        print(f"[{arm}] Loaded {len(soft_map)} XLM-R soft-logit teacher records", flush=True)

    tok = Tokenizer.from_file(str(bpath / "tokenizer.json"))
    t0 = time.monotonic()
    items, aug_stats = _preencode_v30(
        tok, rows, teacher_map, soft_map, reg, uppercase_prob=uppercase_prob, seed=seed
    )
    print(f"[{arm}] Pre-encoded {len(items)} rows in {time.monotonic() - t0:.1f}s | aug={aug_stats}", flush=True)

    epoch_indices = [
        idx
        for idx, it in enumerate(items)
        for _ in range(1 if (it["partial"] or it["augmented_upper"]) else v.V30_CONTINUE_REPEATS.get(it["dataset"], 1))
    ]
    draws = Counter(items[idx]["dataset"] for idx in epoch_indices)
    print(f"[{arm}] Draws/epoch: {len(epoch_indices)} (distinct={len(items)})", flush=True)

    torch.manual_seed(seed)
    np.random.seed(seed)
    encoder = load_encoder_v30(backbone, num_layers=num_layers, attn="sdpa", grad_ckpt=grad_ckpt)
    if freeze_embeddings:
        encoder.embeddings.requires_grad_(False)
    head = SpanHead(spec["hidden"])
    model = UnifiedSpanModel(encoder, head, spec["hidden"])

    parent_record = None
    if init_dir is not None:
        parent_record = pv.require_parent_integrity(init_dir, allow_research=False)
        state_in = load_file(init_dir / "model.safetensors")
        if num_layers is not None and num_layers < spec["layers"]:
            # Depth-pruned initialization: copy embeddings, first `num_layers` encoder layers, pooler, and head
            filtered = {}
            own_keys = set(model.state_dict().keys())
            for k, tensor in state_in.items():
                if k in own_keys:
                    filtered[k] = tensor
            missing, unexpected = model.load_state_dict(filtered, strict=True)
            print(f"[{arm}] Depth-pruned init ({num_layers}L) from {init_dir.name} (copied {len(filtered)} tensors)", flush=True)
        else:
            model.load_state_dict(state_in, strict=True)
            print(f"[{arm}] Initialized from parent {init_dir.name} (sha={parent_record['artifact']['sha256'][:12]})", flush=True)

    model = model.cuda().train()

    enc_params = [p for p in model.encoder.parameters() if p.requires_grad]
    head_params = list(model.head.parameters())
    opt = torch.optim.AdamW(
        [
            {"params": enc_params, "lr": encoder_lr, "weight_decay": 0.01},
            {"params": head_params, "lr": head_lr, "weight_decay": 0.01},
        ]
    )
    steps_per_epoch = math.ceil(math.ceil(len(epoch_indices) / batch_size) / grad_accum)
    total_steps = steps_per_epoch * epochs
    warmup_steps = max(1, int(0.1 * total_steps))

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        progress = float(step - warmup_steps) / float(max(1, total_steps - warmup_steps))
        return 0.5 * (1.0 + math.cos(math.pi * progress))

    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda)
    class_weights = torch.tensor([1.0, pos_weight, pos_weight, pos_weight], device="cuda", dtype=torch.float32)
    scaler = torch.amp.GradScaler("cuda")
    pad_id = tok.token_to_id("<pad>") if tok.token_to_id("<pad>") is not None else 0

    losses: list[float] = []
    kd_losses: list[float] = []
    order_hash = v.hashlib.sha256()
    torch.cuda.reset_peak_memory_stats()
    train_start = time.monotonic()

    for epoch in range(epochs):
        batches = _make_epoch_batches(items, epoch_indices, batch_size, seed + epoch * 17)
        ep_loss = 0.0
        ep_kd = 0.0
        ep_tic = time.monotonic()
        opt.zero_grad(set_to_none=True)

        for step_idx, group in enumerate(batches):
            for idx in group:
                order_hash.update(items[idx]["hash"].encode("ascii"))
            ids_np = _pad2d([items[i]["ids"] for i in group], pad_id)
            mask_np = (
                np.arange(ids_np.shape[1])[None, :]
                < np.array([len(items[i]["ids"]) for i in group])[:, None]
            ).astype(np.int64)
            first_np = _pad2d([items[i]["first"] for i in group], 0)
            last_np = _pad2d([items[i]["last"] for i in group], 0)
            max_w = first_np.shape[1]
            y_np = np.full((len(group), max_w, max_w), -100, dtype=np.int64)
            w_np = np.zeros((len(group), max_w, max_w), dtype=np.float32)

            soft_b, soft_i, soft_j, soft_logits = [], [], [], []
            for b_idx, i in enumerate(group):
                it = items[i]
                n_tok = len(it["ts"])
                yi, wi = _make_targets(
                    it["ts"],
                    it["aligned"],
                    unknown=it["unknown"],
                    partial=it["partial"],
                    teacher_spans=it["teacher"],
                    is_ai_source=it["is_ai"],
                    partial_weight=partial_weight,
                )
                y_np[b_idx, :n_tok, :n_tok] = yi
                w_np[b_idx, :n_tok, :n_tok] = wi
                if it["soft"]:
                    for si, sj, lg in it["soft"]:
                        if si < n_tok and sj < n_tok:
                            soft_b.append(b_idx)
                            soft_i.append(si)
                            soft_j.append(sj)
                            soft_logits.append(lg)

            ids_t = torch.from_numpy(ids_np).cuda(non_blocking=True)
            mask_t = torch.from_numpy(mask_np).cuda(non_blocking=True)
            first_t = torch.from_numpy(first_np).cuda(non_blocking=True)
            last_t = torch.from_numpy(last_np).cuda(non_blocking=True)
            y_t = torch.from_numpy(y_np).cuda(non_blocking=True).reshape(-1)
            w_t = torch.from_numpy(w_np).cuda(non_blocking=True).reshape(-1)

            with torch.amp.autocast("cuda"):
                raw_logits = model(ids_t, mask_t, first_t, last_t)
                logits_flat = raw_logits.reshape(-1, 4)
                per_el = nn.functional.cross_entropy(
                    logits_flat, y_t, weight=class_weights, ignore_index=-100, reduction="none"
                )
                denom = w_t.sum().clamp_min(1.0)
                ce_loss = (per_el * w_t).sum() / denom

                if soft_b and kd_alpha > 0.0:
                    sb = torch.tensor(soft_b, device="cuda", dtype=torch.long)
                    si = torch.tensor(soft_i, device="cuda", dtype=torch.long)
                    sj = torch.tensor(soft_j, device="cuda", dtype=torch.long)
                    t_lg = torch.tensor(soft_logits, device="cuda", dtype=torch.float32)
                    s_lg = raw_logits[sb, si, sj].float()
                    t_prob = torch.softmax(t_lg / kd_temp, dim=-1)
                    s_logp = torch.log_softmax(s_lg / kd_temp, dim=-1)
                    # Confidence weighting: sharper teacher distributions get higher weight
                    t_conf = t_prob.max(dim=-1).values
                    kl_vec = nn.functional.kl_div(s_logp, t_prob, reduction="none").sum(dim=-1)
                    kd_loss = (kl_vec * t_conf).mean() * (kd_temp * kd_temp)
                    loss = ce_loss + kd_alpha * kd_loss
                    ep_kd += float(kd_loss.detach())
                else:
                    loss = ce_loss

            scaler.scale(loss / grad_accum).backward()
            ep_loss += float(loss.detach())

            if (step_idx + 1) % grad_accum == 0 or (step_idx + 1) == len(batches):
                scaler.unscale_(opt)
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(opt)
                scaler.update()
                opt.zero_grad(set_to_none=True)
                sched.step()

            if (step_idx + 1) % 1000 == 0:
                print(
                    f"[{arm}] ep={epoch} step={step_idx + 1}/{len(batches)} "
                    f"loss={ep_loss / (step_idx + 1):.5f} kd={ep_kd / (step_idx + 1):.5f} "
                    f"elapsed={time.monotonic() - ep_tic:.0f}s",
                    flush=True,
                )

        mean_loss = ep_loss / max(1, len(batches))
        mean_kd = ep_kd / max(1, len(batches))
        losses.append(mean_loss)
        kd_losses.append(mean_kd)
        print(
            f"[{arm}] Epoch {epoch} done: loss={mean_loss:.5f} kd={mean_kd:.5f} "
            f"time={time.monotonic() - ep_tic:.1f}s peak_cuda_mb={torch.cuda.max_memory_allocated() / 1e6:.1f}",
            flush=True,
        )

    elapsed = round(time.monotonic() - train_start, 1)
    peak_mb = round(torch.cuda.max_memory_allocated() / 1e6, 1)
    folder = root / arm
    folder.mkdir(parents=True, exist_ok=True)
    state = {k: tensor.detach().cpu().contiguous() for k, tensor in model.state_dict().items()}
    save_file(state, folder / "model.safetensors")

    eff_layers = num_layers if num_layers is not None else spec["layers"]
    cfg_meta = {
        "arm": arm,
        "backbone": backbone,
        "num_layers": eff_layers,
        "model_id": spec["model_id"],
        "revision": spec["revision"],
        "base_pins": spec["pins"],
        "profile": "v30_continue",
        "epochs": epochs,
        "batch_size": batch_size,
        "grad_accum": grad_accum,
        "encoder_lr": encoder_lr,
        "head_lr": head_lr,
        "pos_weight": pos_weight,
        "partial_weight": partial_weight,
        "uppercase_prob": uppercase_prob,
        "kd_alpha": kd_alpha if soft_teacher_path is not None else 0.0,
        "kd_temp": kd_temp if soft_teacher_path is not None else None,
        "freeze_embeddings": freeze_embeddings,
        "init_dir": str(init_dir.name) if init_dir is not None else None,
        "v20_hard_teacher": teacher_path is not None,
        "xlmr_soft_teacher": soft_teacher_path is not None,
        "teacher_spans_sha256": teacher_meta["spans_sha256"] if teacher_meta else None,
        "soft_teacher_sha256": soft_meta["soft_sha256"] if soft_meta else None,
        "aug_stats": aug_stats,
        "seed": seed,
        "distinct_rows": len(items),
        "draws_per_epoch": len(epoch_indices),
        "draws": dict(draws),
        "order_sha256": order_hash.hexdigest(),
        "losses": losses,
        "kd_losses": kd_losses,
        "seconds": elapsed,
        "peak_cuda_mb": peak_mb,
        "corpus": pv.file_sha256(v.DATA / pv.FILE),
        "code": {p.name: pv.file_sha256(p) for p in (Path(__file__), Path(v.__file__))},
        "packages": {p: version(p) for p in ("torch", "transformers", "tokenizers", "safetensors", "numpy")},
    }
    record = pv.stamp(
        folder,
        pv.derive(
            "continue" if parent_record is not None else "train",
            source=parent_record,
            corpus=corpus,
            include_partial=True,
            base_model=None if parent_record is not None else spec["model_id"],
            settings=cfg_meta,
        ),
    )
    assessment = pv.assess(record)
    summary = {
        **cfg_meta,
        "sha256": record["artifact"]["sha256"],
        "provenance": pv.file_sha256(folder / pv.FILE),
        "ancestry": assessment["ancestry_status"],
        "obligations": assessment["obligations"],
        "deployable": assessment["deployable"],
    }
    manifest_path = root / "train_manifest.json"
    manifest = v.read(manifest_path) if manifest_path.is_file() else {"arms": {}}
    manifest["arms"][arm] = summary
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[{arm}] Saved & stamped: sha256={summary['sha256'][:12]} ancestry={summary['ancestry']} time={elapsed}s", flush=True)
    del model, opt, encoder, head
    torch.cuda.empty_cache()
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--backbone", choices=tuple(v.BACKBONES), default="e5-small")
    ap.add_argument("--num-layers", type=int, default=None)
    ap.add_argument("--epochs", type=int, default=1)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--encoder-lr", type=float, default=1.5e-5)
    ap.add_argument("--head-lr", type=float, default=1.5e-4)
    ap.add_argument("--pos-weight", type=float, default=1.25)
    ap.add_argument("--partial-weight", type=float, default=0.25)
    ap.add_argument("--uppercase-prob", type=float, default=0.06)
    ap.add_argument("--kd-alpha", type=float, default=0.35)
    ap.add_argument("--kd-temp", type=float, default=2.0)
    ap.add_argument("--no-grad-ckpt", action="store_true")
    ap.add_argument("--init-dir", type=Path, default=None)
    ap.add_argument("--teacher", type=Path, default=None)
    ap.add_argument("--soft-teacher", type=Path, default=None)
    ap.add_argument("--data-dir", type=Path, default=None)
    ap.add_argument("--seed", type=int, default=30)
    args = ap.parse_args()
    train_arm(
        args.root,
        args.arm,
        backbone=args.backbone,
        num_layers=args.num_layers,
        epochs=args.epochs,
        batch_size=args.batch_size,
        grad_accum=args.grad_accum,
        encoder_lr=args.encoder_lr,
        head_lr=args.head_lr,
        pos_weight=args.pos_weight,
        partial_weight=args.partial_weight,
        uppercase_prob=args.uppercase_prob,
        kd_alpha=args.kd_alpha,
        kd_temp=args.kd_temp,
        grad_ckpt=not args.no_grad_ckpt,
        init_dir=args.init_dir,
        teacher_path=args.teacher,
        soft_teacher_path=args.soft_teacher,
        data_dir=args.data_dir,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
