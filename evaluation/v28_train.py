"""Frozen multilingual E5 probes, trained locally without network or development feedback."""
import json
import random
import sys
import time
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import torch
from torch import nn
from tokenizers import Tokenizer
from transformers import BertConfig, BertModel
import v28 as v
from v28 import pv

CONFIG = dict(seed=28, epochs=6, batch=64, lr=.002, layers=8, width=v.WIDTH, positive=4,
              repeats={v.KK[1]: 2, v.KK[2]: 4})


class Head(nn.Module):
    def __init__(self, bio):
        super().__init__()
        self.bio = bio
        self.net = nn.Sequential(nn.LayerNorm(768), nn.Dropout(.15), nn.Linear(768, 192),
                                 nn.GELU(), nn.Dropout(.15), nn.Linear(192, 7 if bio else 512))

    def forward(self, x):
        z = self.net(x)
        if self.bio:
            return z
        a, b = z.chunk(2, -1)
        a, b = (t.reshape(t.size(0), t.size(1), 4, 64).transpose(1, 2) for t in (a, b))
        return (a @ b.transpose(-1, -2)).permute(0, 2, 3, 1)/8


def encoder():
    cfg = BertConfig.from_json_file(str(v.BASE/"config.json"))
    cfg._attn_implementation = "eager"
    model = BertModel.from_pretrained(v.BASE, config=cfg, local_files_only=True, use_safetensors=True)
    model.encoder.layer = model.encoder.layer[:CONFIG["layers"]]
    return model.eval()


def pad(seqs):
    import numpy as np
    data = np.zeros((len(seqs), max(map(len, seqs))), dtype=np.int64)
    for i, seq in enumerate(seqs):
        data[i, :len(seq)] = seq
    return data


def tensors(tok, texts):
    ts, *arr = v.encode(tok, texts)
    ids, a, b = [torch.from_numpy(pad(x)).cuda() for x in arr]
    return ts, (ids, (torch.arange(ids.size(1), device="cuda")[None, :] <
                 torch.tensor(list(map(len, arr[0])), device="cuda")[:, None]).long(), a, b)


def features(model, args, static=False):
    ids, mask, a, b = args
    h = model.embeddings.word_embeddings(ids) if static else model(ids, attention_mask=mask).last_hidden_state
    return torch.cat([h.gather(1, p.unsqueeze(-1).expand(-1, -1, 384)) for p in (a, b)], -1)


def targets(line, spans, arm):
    import numpy as np
    n = len(line)
    if arm == "bio":
        y = np.zeros(n, dtype=np.int64)
    else:
        d = np.arange(n)[None, :]-np.arange(n)[:, None]
        y = np.where((d >= 0) & (d < v.WIDTH), 0, -100).astype(np.int64)
    for i, j, k in spans:
        if arm == "bio":
            y[i] = 2*k-1
            y[i+1:j+1] = 2*k
        elif arm != "org" or k == 2:
            y[i, j] = k
    return torch.from_numpy(y)


def batches(rows, arm):
    order = [i for i, r in enumerate(rows) if r["dataset"] in v.ARMS[arm]
             for _ in range(CONFIG["repeats"].get(r["dataset"], 1))]
    rng = random.Random(CONFIG["seed"])
    rng.shuffle(order)
    order.sort(key=lambda i: len(v.tokens(rows[i]["text"])))
    return [order[i:i+64] for i in range(0, len(order), 64)]


def train(out):
    corpus = v.verify()
    rows, counts = v.select(True)
    out.mkdir()
    info = dict(config=CONFIG, counts=counts, models={}, revision=v.REV, base=v.PINS,
                corpus=pv.file_sha256(v.DATA/pv.FILE), code={p.name: pv.file_sha256(p) for p in
                (Path(__file__), Path(v.__file__))}, packages={p: version(p) for p in
                ("torch", "transformers", "tokenizers", "safetensors", "numpy", "onnx", "onnxruntime")})
    tok = Tokenizer.from_file(str(v.BASE/"tokenizer.json"))
    model = encoder().half().cuda()
    cache = {}
    tic = time.monotonic()
    order = sorted(range(len(rows)), key=lambda i: len(rows[i]["text"]))
    for j in range(0, len(rows), 64):
        ids = order[j:j+64]
        ts, args = tensors(tok, [rows[i]["text"] for i in ids])
        with torch.no_grad():
            x, static = [features(model, args, flag).cpu() for flag in (False, True)]
        for idx, i in enumerate(ids):
            line = ts[idx]
            cache[i] = (x[idx, :len(line)].clone(), static[idx, :len(line)].clone(),
                        v.align(line, rows[i]["spans"]))
        if j % 4096 == 0:
            print(j, len(rows), round(time.monotonic()-tic), flush=True)
    del model
    hashes = [v.digest(json.dumps(r, sort_keys=True)) for r in rows]
    for arm, sources in v.ARMS.items():
        torch.manual_seed(28)
        head = Head(arm == "bio").cuda()
        opt = torch.optim.AdamW(head.parameters(), lr=CONFIG["lr"])
        groups = batches(rows, arm)
        sample = [i for group in groups for i in group]
        draws = Counter(rows[i]["dataset"] for i in sample)
        v.require(set(draws) == set(sources) and all(draws[k] == counts[k]["used"] *
                  CONFIG["repeats"].get(k, 1) for k in sources), "DRAWS")
        prepared = []
        for group in groups:
            x = torch.nn.utils.rnn.pad_sequence([cache[i][int(arm == "static")] for i in group], True)
            y = torch.full(x.shape[:2] if arm == "bio" else (*x.shape[:2], x.size(1)), -100)
            for j, i in enumerate(group):
                line, _, spans = cache[i]
                n = len(line)
                y[j, :n, ...] = targets(line, spans, arm) if arm == "bio" else nn.functional.pad(
                    targets(line, spans, arm), (0, x.size(1)-n), value=-100)
            prepared.append((x, y))
        weights = torch.tensor([1.]+[4.]*(6 if arm == "bio" else 3), device="cuda")
        losses, sequence = [], []
        for epoch in range(CONFIG["epochs"]):
            indices = list(range(len(groups)))
            random.Random(28+epoch).shuffle(indices)
            sequence.extend(hashes[i] for j in indices for i in groups[j])
            total = torch.zeros((), device="cuda")
            for j in indices:
                x, y = prepared[j]
                opt.zero_grad(set_to_none=True)
                z = head(x.cuda().float())
                loss = nn.functional.cross_entropy(z.reshape(-1, len(weights)), y.cuda().flatten(), weights)
                loss.backward()
                nn.utils.clip_grad_norm_(head.parameters(), 1.)
                opt.step()
                total += loss.detach()
            losses.append(float(total)/len(indices))
            print(arm, epoch, round(losses[-1], 5), flush=True)
        folder = out/arm
        folder.mkdir()
        from safetensors.torch import save_file
        save_file(head.cpu().state_dict(), folder/"head.safetensors")
        settings = dict(arm=arm, draws=draws, order=v.digest("".join(sequence)), losses=losses,
                        **{k: val for k, val in info.items() if k not in ("models", "counts")})
        record = pv.stamp(folder, pv.derive("train", source=None, corpus=corpus,
                          base_model="intfloat/multilingual-e5-small", settings=settings))
        assessment = pv.assess(record)
        info["models"][arm] = dict(draws=draws, order=settings["order"], losses=losses,
                                    sha256=record["artifact"]["sha256"], provenance=pv.file_sha256(folder/pv.FILE),
                                    ancestry=assessment["ancestry_status"], obligations=assessment["obligations"])
        (out/"train.json").write_text(json.dumps(info, sort_keys=True), encoding="utf8")


if __name__ == "__main__":
    train(Path(sys.argv[1]))
