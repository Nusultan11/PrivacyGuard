"""Continue the preselected span head, controlling for steps and unknown-region masking."""
import json
import random
import sys
from collections import Counter
from pathlib import Path

import torch
from safetensors.torch import save_file
from torch import nn

from v28_export import Graph, encoder, load, Tokenizer
from v28_train import pad, targets
import v28 as v
from v28 import pv

ARMS = ("continued", "tuned", "masked")


def partial(rows):
    used = {v.digest(r["text"]) for r in rows}
    counts = Counter()
    extra = []
    with (v.DATA/"training.jsonl").open("rb") as stream:
        for r in map(json.loads, stream):
            if r["dataset"] != v.KK[2] or not r.get("unknown"):
                continue
            text = r["text"]
            ts = v.tokens(text)
            if not 1 <= len(ts) <= 128 or v.align(ts, r["spans"]) is None or v.digest(text) in used:
                counts["excluded"] += 1
                continue
            if any(a < y and x < b for a, b, _ in r["spans"] for x, y in r["unknown"]):
                counts["conflict"] += 1
                continue
            if not r["spans"]:
                counts["no_positive"] += 1
                continue
            used.add(v.digest(text))
            extra.append(r)
            counts.update(k for _, _, k in r["spans"])
    counts["used"] = len(extra)
    return extra, counts


def blocked(ts, unknown):
    for x, y in unknown:
        v.require(0 <= x < y, "UNKNOWN")
        for i in range(len(ts)):
            for j in range(i, min(len(ts), i+v.WIDTH)):
                if ts[i].start() < y and x < ts[j].end():
                    yield i, j


def prepare(tok, rows):
    batches = []
    for offset in range(0, len(rows), 32):
        group = rows[offset:offset+32]
        lines, ids, a, b = v.encode(tok, [r["text"] for r in group])
        mask = [[1]*len(seq) for seq in ids]
        batch = [torch.from_numpy(pad(data)) for data in (ids, mask, a, b)]
        n = batch[2].size(1)
        y = torch.full((len(group), n, n), -100)
        for i, (ts, row) in enumerate(zip(lines, group, strict=True)):
            spans = v.align(ts, row["spans"])
            v.require(all(b <= len(row["text"]) for a, b in row.get("unknown", [])), "OFFSET")
            z = targets(ts, spans, "span")
            for x, end in blocked(ts, row.get("unknown", [])):
                v.require(z[x, end] <= 0, "MASKED_GOLD")
                z[x, end] = -100
            y[i, :len(ts), :len(ts)] = z
        batches.append((batch, y, v.digest(json.dumps(group, sort_keys=True))))
    return batches


def run(root):
    v.verify()
    rows, _ = v.select(True)
    extra, counts = partial(rows)
    v.require(extra, "EMPTY")
    print(counts, flush=True)
    tok = Tokenizer.from_file(str(v.BASE/"tokenizer.json"))
    base = [r for r in rows for _ in range({v.KK[1]: 2, v.KK[2]: 4}.get(r["dataset"], 1))]
    control = [r for r in rows if r["dataset"] == v.KK[2]]
    random.Random(29).shuffle(base)
    base.sort(key=lambda r: len(r["text"]))
    common = prepare(tok, base)
    tail = {True: prepare(tok, extra), False: prepare(tok, [control[i % len(control)] for i in range(len(extra))])}
    meta = dict(partial=counts, seed=29, epochs=3, batch=32, head_lr=.00025, encoder_lr=.00004,
                code=pv.file_sha256(Path(__file__)), models={})
    for arm in ARMS:
        torch.manual_seed(29)
        head, source = load(root, "span")
        model = encoder().requires_grad_(False)
        if arm != "continued":
            model.encoder.layer[-3:].requires_grad_(True)
        graph = Graph(model, head).cuda().train()
        model.eval()
        if arm != "continued":
            model.encoder.layer[-3:].train()
        params = [p for p in model.parameters() if p.requires_grad]
        opt = torch.optim.AdamW([{"params": head.parameters(), "lr": .00025}, {"params": params, "lr": .00004}])
        batches = common + tail[arm == "masked"]
        weights = torch.tensor([1., 4., 4., 4.], device="cuda")
        scaler = torch.amp.GradScaler("cuda", init_scale=128, growth_interval=100000)
        losses, order = [], []
        for epoch in range(3):
            total = torch.zeros((), device="cuda")
            indices = list(range(len(batches)))
            random.Random(29+epoch).shuffle(indices)
            for i in indices:
                batch, y, h = batches[i]
                order.append(h)
                opt.zero_grad(set_to_none=True)
                with torch.autocast("cuda"):
                    z = graph(*(x.cuda() for x in batch))
                    loss = nn.functional.cross_entropy(z.reshape(-1, 4), y.cuda().flatten(), weights)
                scaler.scale(loss).backward()
                scaler.unscale_(opt)
                nn.utils.clip_grad_norm_(graph.parameters(), 1., error_if_nonfinite=True)
                scaler.step(opt)
                scaler.update()
                total += loss.detach()
            losses.append(float(total)/len(indices))
            print(arm, epoch, losses[-1], flush=True)
        folder = root/arm
        folder.mkdir()
        save_file({n: p.detach().cpu() for n, p in graph.named_parameters() if p.requires_grad},
                  folder/"delta.safetensors")
        settings = dict(arm=arm, order=v.digest("".join(order)), losses=losses, rows=len(base)+len(extra),
                        **{k: x for k, x in meta.items() if k != "models"})
        record = pv.stamp(folder, pv.derive("continue", source=source, corpus=v.verify(), settings=settings))
        meta["models"][arm] = dict(order=settings["order"], losses=losses, rows=settings["rows"],
                                    sha256=record["artifact"]["sha256"], provenance=pv.file_sha256(folder/pv.FILE),
                                    ancestry=pv.assess(record)["ancestry_status"])
        (root/"tune.json").write_text(json.dumps(meta))
        del graph, opt, model, params, head


if __name__ == "__main__":
    run(Path(sys.argv[1]))
