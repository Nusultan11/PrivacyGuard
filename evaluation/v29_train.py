"""V29 unified multilingual contextual span trainer: full 12-layer fine-tuning, large-scale corpus,
balanced unknown-region masking, partial auxiliary supervision, and gold-priority V20 knowledge transfer."""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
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
import v29 as v


class SpanHead(nn.Module):
    def __init__(self, hidden: int, mid: int = 256):
        super().__init__()
        self.net = nn.Sequential(
            nn.LayerNorm(hidden * 2),
            nn.Dropout(0.15),
            nn.Linear(hidden * 2, mid),
            nn.GELU(),
            nn.Dropout(0.15),
            nn.Linear(mid, 512),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        z = self.net(x)
        a, b = z.chunk(2, -1)
        a, b = (t.reshape(t.size(0), t.size(1), 4, 64).transpose(1, 2) for t in (a, b))
        return (a @ b.transpose(-1, -2)).permute(0, 2, 3, 1) / 8.0


class UnifiedSpanModel(nn.Module):
    def __init__(self, encoder: nn.Module, head: SpanHead, hidden: int):
        super().__init__()
        self.encoder = encoder
        self.head = head
        self.hidden = hidden

    def forward(self, ids: torch.Tensor, mask: torch.Tensor, first: torch.Tensor, last: torch.Tensor) -> torch.Tensor:
        h = self.encoder(input_ids=ids, attention_mask=mask).last_hidden_state
        x = torch.cat([h.gather(1, p.unsqueeze(-1).expand(-1, -1, self.hidden)) for p in (first, last)], -1)
        return self.head(x)


def load_encoder(backbone: str, *, attn: str = "sdpa", grad_ckpt: bool = False) -> nn.Module:
    spec = v.BACKBONES[backbone]
    cfg = AutoConfig.from_pretrained(spec["path"], local_files_only=True)
    cfg._attn_implementation = attn
    model = AutoModel.from_pretrained(spec["path"], config=cfg, local_files_only=True, use_safetensors=True)
    if grad_ckpt:
        model.gradient_checkpointing_enable()
    return model


def _pad2d(seqs: list[list[int]], pad_val: int = 0) -> np.ndarray:
    width = max(len(s) for s in seqs)
    arr = np.full((len(seqs), width), pad_val, dtype=np.int64)
    for i, s in enumerate(seqs):
        arr[i, : len(s)] = s
    return arr


def _make_targets(
    ts,
    aligned: list[tuple[int, int, int]],
    *,
    unknown: list[list[int]],
    partial: bool,
    teacher_spans: list[tuple[int, int, int]] | None = None,
    is_ai_source: bool = False,
    teacher_pos_weight: float = 0.35,
    teacher_neg_weight: float = 0.15,
    partial_weight: float = 0.25,
) -> tuple[np.ndarray, np.ndarray]:
    """Build (target_ids, sample_weights) matrices of shape (n_tok, n_tok).

    - Complete rows: valid spans default to 0 (weight 1.0); unknown intervals masked to -100;
      gold spans set to k (weight 1.0).
    - Partial rows: all spans default to -100; gold spans set to k (weight partial_weight).
    - Knowledge transfer (when teacher_spans is provided):
      * Gold spans ALWAYS retain their exact gold label and weight.
      * On complete AI rows, non-gold teacher spans mask the negative target to -100 (preventing
        noisy negative penalties without amplifying teacher FPs).
      * On unknown-masked intervals and partial rows, non-conflicting teacher spans (PERSON/ORG)
        provide soft-weighted positive targets (teacher_pos_weight).
      * On partial rows, spans disjoint from both gold and teacher spans receive soft negative
        contrast (0, teacher_neg_weight).
    """
    n = len(ts)
    d = np.arange(n)[None, :] - np.arange(n)[:, None]
    valid = (d >= 0) & (d < v.WIDTH)

    if partial:
        y = np.full((n, n), -100, dtype=np.int64)
        w = np.zeros((n, n), dtype=np.float32)
    else:
        y = np.where(valid, 0, -100).astype(np.int64)
        w = np.where(valid, 1.0, 0.0).astype(np.float32)

    unk_mask = np.zeros((n, n), dtype=bool)
    if unknown:
        for i, j in v.blocked_spans(ts, unknown):
            y[i, j] = -100
            w[i, j] = 0.0
            unk_mask[i, j] = True

    gold_set = set()
    gold_occ = np.zeros(n, dtype=bool)
    for i, j, k in aligned:
        y[i, j] = k
        w[i, j] = partial_weight if partial else 1.0
        gold_set.add((i, j))
        gold_occ[i : j + 1] = True

    if teacher_spans is not None:
        teacher_occ = np.zeros(n, dtype=bool)
        for ti, tj, tk in teacher_spans:
            teacher_occ[ti : tj + 1] = True
            if (ti, tj) in gold_set:
                continue
            if partial or unk_mask[ti, tj]:
                # Only supervise non-conflicting teacher spans in genuinely unknown regions
                if not gold_occ[ti : tj + 1].any():
                    y[ti, tj] = tk
                    w[ti, tj] = teacher_pos_weight
            elif is_ai_source and y[ti, tj] == 0:
                # Mask teacher-vs-gold negative disagreement on AI rows rather than flipping to positive
                y[ti, tj] = -100
                w[ti, tj] = 0.0
        if partial:
            # Soft negative contrast on spans disjoint from both gold and V20 teacher
            occ = gold_occ | teacher_occ
            # Prefix sum of occupied tokens for O(1) span occupancy check
            pref = np.concatenate([[0], np.cumsum(occ.astype(np.int32))])
            for i in range(n):
                for j in range(i, min(n, i + v.WIDTH)):
                    if y[i, j] == -100 and (pref[j + 1] - pref[i]) == 0:
                        y[i, j] = 0
                        w[i, j] = teacher_neg_weight

    return y, w


def _preencode(tok: Tokenizer, rows: list[dict], teacher_map: dict[str, list] | None, reg: dict) -> list[dict]:
    items = []
    batch_sz = 256
    for start in range(0, len(rows), batch_sz):
        chunk = rows[start : start + batch_sz]
        ts_list, ids_list, first_list, last_list = v.encode(tok, [r["text"] for r in chunk])
        for r, ts, ids, first, last in zip(chunk, ts_list, ids_list, first_list, last_list, strict=True):
            aligned = v.align(ts, r["spans"])
            v.require(aligned is not None, "ALIGN_FAILED")
            h = v.digest(r["text"])
            t_aligned = None
            if teacher_map is not None:
                raw_t = teacher_map.get(h, [])
                if raw_t:
                    # Align teacher spans individually (skip unalignable)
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
            is_ai = not reg[r["dataset"]]["annotation"].get("human_verified", False)
            items.append({
                "dataset": r["dataset"],
                "hash": v.digest(json.dumps(r, sort_keys=True)),
                "ids": ids,
                "first": first,
                "last": last,
                "ts": ts,
                "aligned": aligned,
                "unknown": r.get("unknown") or [],
                "partial": bool(r.get("partial", False)),
                "teacher": t_aligned,
                "is_ai": is_ai,
            })
    return items


def _make_epoch_batches(items: list[dict], indices: list[int], batch_size: int, seed: int) -> list[list[int]]:
    rng = random.Random(seed)
    order = list(indices)
    rng.shuffle(order)
    mega = batch_size * 64
    batches = []
    for start in range(0, len(order), mega):
        chunk = order[start : start + mega]
        chunk.sort(key=lambda idx: len(items[idx]["ids"]))
        for j in range(0, len(chunk), batch_size):
            batches.append(chunk[j : j + batch_size])
    rng.shuffle(batches)
    return batches


def train_arm(
    root: Path,
    arm: str,
    *,
    backbone: str = "e5-small",
    profile: str = "v29_complete",
    epochs: int = 3,
    batch_size: int = 32,
    grad_accum: int = 1,
    encoder_lr: float = 3e-5,
    head_lr: float = 3e-4,
    pos_weight: float = 1.5,
    partial_weight: float = 0.25,
    freeze_embeddings: bool = True,
    grad_ckpt: bool = True,
    init_arm: str | None = None,
    teacher_path: Path | None = None,
    seed: int = 29,
) -> dict:
    include_partial = profile == "v29_partial"
    corpus = v.verify(backbone, include_partial=include_partial)
    spec = v.BACKBONES[backbone]
    reg = {i["id"]: i for i in v.read(Path(__file__).with_name("datasets.json"))["datasets"]}

    rows, counts = v.select_v29(profile=profile)
    teacher_map = None
    teacher_meta = None
    if teacher_path is not None:
        teacher_meta = v.read(teacher_path.with_suffix(".meta.json"))
        teacher_map = {}
        with teacher_path.open("rb") as fh:
            for line in fh:
                rec = json.loads(line)
                teacher_map[rec["h"]] = rec["spans"]
        print(f"[{arm}] Loaded {len(teacher_map)} teacher span records from {teacher_path}", flush=True)

    tok = Tokenizer.from_file(str(spec["path"] / "tokenizer.json"))
    t0 = time.monotonic()
    items = _preencode(tok, rows, teacher_map, reg)
    print(f"[{arm}] Pre-encoded {len(items)} distinct rows in {time.monotonic() - t0:.1f}s", flush=True)

    repeats = (
        {"kk-v15-train-ai-v2": 2, "kk-v16-biz-train-ai-v2": 4}
        if profile == "v28"
        else v.V29_COMPLETE_REPEATS
    )
    epoch_indices = [
        idx
        for idx, it in enumerate(items)
        for _ in range(1 if it["partial"] else repeats.get(it["dataset"], 1))
    ]
    draws = Counter(items[idx]["dataset"] for idx in epoch_indices)
    print(f"[{arm}] Draws/epoch: {len(epoch_indices)} (distinct={len(items)})", flush=True)

    torch.manual_seed(seed)
    np.random.seed(seed)
    encoder = load_encoder(backbone, attn="sdpa", grad_ckpt=grad_ckpt)
    if freeze_embeddings:
        encoder.embeddings.requires_grad_(False)
    head = SpanHead(spec["hidden"])
    model = UnifiedSpanModel(encoder, head, spec["hidden"])
    parent_record = None
    if init_arm is not None:
        parent_folder = root / init_arm
        parent_record = pv.require_parent_integrity(parent_folder, allow_research=False)
        model.load_state_dict(load_file(parent_folder / "model.safetensors"))
        print(f"[{arm}] Initialized from parent {init_arm} (sha={parent_record['artifact']['sha256'][:12]})", flush=True)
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
    order_hash = v.hashlib.sha256()
    torch.cuda.reset_peak_memory_stats()
    train_start = time.monotonic()

    for epoch in range(epochs):
        batches = _make_epoch_batches(items, epoch_indices, batch_size, seed + epoch * 17)
        ep_loss = 0.0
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

            ids_t = torch.from_numpy(ids_np).cuda(non_blocking=True)
            mask_t = torch.from_numpy(mask_np).cuda(non_blocking=True)
            first_t = torch.from_numpy(first_np).cuda(non_blocking=True)
            last_t = torch.from_numpy(last_np).cuda(non_blocking=True)
            y_t = torch.from_numpy(y_np).cuda(non_blocking=True).reshape(-1)
            w_t = torch.from_numpy(w_np).cuda(non_blocking=True).reshape(-1)

            with torch.amp.autocast("cuda"):
                logits = model(ids_t, mask_t, first_t, last_t).reshape(-1, 4)
                per_el = nn.functional.cross_entropy(logits, y_t, weight=class_weights, ignore_index=-100, reduction="none")
                denom = w_t.sum().clamp_min(1.0)
                loss = (per_el * w_t).sum() / denom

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
                    f"loss={ep_loss / (step_idx + 1):.5f} elapsed={time.monotonic() - ep_tic:.0f}s",
                    flush=True,
                )

        mean_loss = ep_loss / max(1, len(batches))
        losses.append(mean_loss)
        print(
            f"[{arm}] Epoch {epoch} done: loss={mean_loss:.5f} "
            f"time={time.monotonic() - ep_tic:.1f}s peak_cuda_mb={torch.cuda.max_memory_allocated() / 1e6:.1f}",
            flush=True,
        )

    elapsed = round(time.monotonic() - train_start, 1)
    peak_mb = round(torch.cuda.max_memory_allocated() / 1e6, 1)
    folder = root / arm
    folder.mkdir(parents=True, exist_ok=True)
    # Save full model + head state cleanly as safetensors
    state = {k: tensor.detach().cpu().contiguous() for k, tensor in model.state_dict().items()}
    save_file(state, folder / "model.safetensors")

    cfg_meta = {
        "arm": arm,
        "backbone": backbone,
        "model_id": spec["model_id"],
        "revision": spec["revision"],
        "base_pins": spec["pins"],
        "profile": profile,
        "epochs": epochs,
        "batch_size": batch_size,
        "grad_accum": grad_accum,
        "encoder_lr": encoder_lr,
        "head_lr": head_lr,
        "pos_weight": pos_weight,
        "partial_weight": partial_weight,
        "freeze_embeddings": freeze_embeddings,
        "init_arm": init_arm,
        "distilled": teacher_path is not None,
        "teacher_meta": teacher_meta,
        "seed": seed,
        "distinct_rows": len(items),
        "draws_per_epoch": len(epoch_indices),
        "draws": dict(draws),
        "order_sha256": order_hash.hexdigest(),
        "losses": losses,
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
            include_partial=include_partial,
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
    # Update root train_manifest.json (keep folder contents immutable after pv.stamp)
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
    ap.add_argument("--profile", choices=("v28", "v29_complete", "v29_partial"), default="v29_complete")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--encoder-lr", type=float, default=3e-5)
    ap.add_argument("--head-lr", type=float, default=3e-4)
    ap.add_argument("--pos-weight", type=float, default=1.5)
    ap.add_argument("--partial-weight", type=float, default=0.25)
    ap.add_argument("--unfreeze-embeddings", action="store_true")
    ap.add_argument("--no-grad-ckpt", action="store_true")
    ap.add_argument("--init-arm", default=None)
    ap.add_argument("--teacher", type=Path, default=None)
    ap.add_argument("--seed", type=int, default=29)
    args = ap.parse_args()
    train_arm(
        args.root,
        args.arm,
        backbone=args.backbone,
        profile=args.profile,
        epochs=args.epochs,
        batch_size=args.batch_size,
        grad_accum=args.grad_accum,
        encoder_lr=args.encoder_lr,
        head_lr=args.head_lr,
        pos_weight=args.pos_weight,
        partial_weight=args.partial_weight,
        freeze_embeddings=not args.unfreeze_embeddings,
        grad_ckpt=not args.no_grad_ckpt,
        init_arm=args.init_arm,
        teacher_path=args.teacher,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
