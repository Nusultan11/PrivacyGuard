"""Local V28 complete-line selection and shared train/runtime decoding."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import provenance as pv

DATA = Path.home() / "AppData/Local/PrivacyGuard/v24-unified-corpus-20261228"
REV = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
BASE = Path.home() / ".cache/huggingface/hub/models--intfloat--multilingual-e5-small/snapshots" / REV
PINS = {"model.safetensors": "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477",
        "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        "config.json": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959"}
LABELS = ("PERSON", "ORGANIZATION", "LOCATION")
KK = ("kaznerd-train", "kk-v15-train-ai-v2", "kk-v16-biz-train-ai-v2")
CORE = KK + ("ru-ai-complete-v4", "tab-echr-train", "mapa-en-train")
EXTRA = ("factrueval-2016", "fewnerd-train", "uner-en-ewt-train", "btc-twitter", "wnut17-train",
         "masc-3.0.0-train", "cuad-contracts-ai-v2", "enron-business-ai-v2")
DEV = ("kaznerd-valid", "kk-v16-biz-dev-ai-20261222", "ru-v24-dev-e1ai-20261228",
       "tab-echr-dev", "mapa-en-dev", "factrueval-2016", "uner-en-ewt-dev", "fewnerd-dev")
ARMS = {"span": CORE+EXTRA, "bio": CORE+EXTRA, "static": CORE+EXTRA,
        "org": CORE+EXTRA, "core": CORE, "kk": KK}
WIDTH = 20


def require(ok, code):
    if not ok:
        raise ValueError(code)


def read(p):
    return json.loads(p.read_bytes())


def digest(x):
    return hashlib.sha256(x.encode()).hexdigest()


def verify():
    record, pin = pv.require_corpus_integrity(
        DATA, allow_research=False, require_files=("training.jsonl", "development.jsonl", "auxiliary.jsonl"))
    prior = read(Path(__file__).resolve().parents[1]/"docs/quality/ml/v27-20261230/train.json")
    require(pin == prior["provenance"], "CORPUS")
    for name, value in PINS.items():
        require(pv.file_sha256(BASE/name) == value, "BASE")
    return record


def tokens(text):
    return list(re.finditer(r"\w+|[^\w\s]", text))


def align(ts, spans):
    first = {t.start(): i for i, t in enumerate(ts)}
    last = {t.end(): i for i, t in enumerate(ts)}
    result = []
    for a, b, k in sorted(spans):
        require(k in LABELS, "TYPE")
        if a not in first or b not in last or not 0 <= last[b]-first[a] < WIDTH:
            return None
        if result and first[a] <= result[-1][1]:
            return None
        result.append((first[a], last[b], LABELS.index(k)+1))
    return result


def select(train):
    reg = {i["id"]: i for i in read(Path(__file__).with_name("datasets.json"))["datasets"]}
    keys = CORE+EXTRA if train else DEV
    pools = defaultdict(list)
    with (DATA/("training.jsonl" if train else "development.jsonl")).open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] in keys:
                pools[row["dataset"]].append(row)
    used, rows, counts = set(), [], {}
    for key in keys:
        item = reg[key]
        require(item["annotation"]["coverage"] == "complete" and
                item["role"] in ("split", "training" if train else "development"), "SCOPE")
        cap = (5000 if key in (KK[0], CORE[3]) else 2400 if key in CORE else 1250) if train else (
            2048 if key == DEV[0] else 1024 if key in DEV[:5] else 256)
        c = counts[key] = Counter(pool=len(pools[key]), cap=cap)
        for r in sorted(pools[key], key=lambda x: digest(x["text"])):
            if r.get("unknown"):
                c["unknown"] += 1
                continue
            if c["used"] >= cap:
                c["capped"] += 1
                continue
            h = digest(r["text"])
            if train:
                ts = tokens(r["text"])
                if not 1 <= len(ts) <= 128 or align(ts, r["spans"]) is None:
                    c["unrepresentable"] += 1
                    continue
                if h in used:
                    c["duplicate"] += 1
                    continue
            used.add(h)
            rows.append(r)
            c["used"] += 1
            c["negative"] += not r["spans"]
            for a, b, k in r["spans"]:
                c[k] += 1
                c["long_org"] += k == LABELS[1] and len(r["text"][a:b].split()) >= 4
        require(c["used"] > 0, "EMPTY:"+key)
    return rows, counts


def encode(tok, texts):
    ts = [tokens(t) for t in texts]
    enc = tok.encode_batch([[t.group() for t in line] for line in ts], is_pretokenized=True)
    starts, ends = [], []
    for n, (line, e) in enumerate(zip(ts, enc, strict=True)):
        positions = [e.word_to_tokens(i) for i in range(len(line))]
        if not all(positions):
            e = enc[n] = tok.encode([t.group() if p else "<unk>" for t, p in zip(line, positions)],
                                    is_pretokenized=True)
            positions = [e.word_to_tokens(i) for i in range(len(line))]
        require(all(positions) and len(e.ids) <= 512, "ENCODING")
        starts.append([p[0] for p in positions])
        ends.append([p[1]-1 for p in positions])
    return ts, [e.ids for e in enc], starts, ends


def chunks(text):
    line = tokens(text)
    for i in range(0, len(line), 96):
        start = line[i].start()
        yield start, text[start:line[min(i+95, len(line)-1)].end()]


def decode(ts, scores, bio=False):
    import numpy as np
    if bio:
        result = []
        for i, tag in enumerate(scores[:len(ts)].argmax(-1)):
            if tag:
                k = LABELS[(tag-1)//2]
                if tag % 2 == 0 and result and result[-1][1] == ts[i-1].end() and result[-1][2] == k:
                    result[-1] = (result[-1][0], ts[i].end(), k)
                else:
                    result.append((ts[i].start(), ts[i].end(), k))
        return result
    # Maximum total positive log odds against the empty segmentation.
    gains = scores[..., 1:] - scores[..., :1]
    best = [(0., [])]
    for j in range(len(ts)):
        winner = best[-1]
        for i in range(max(0, j-WIDTH+1), j+1):
            g = gains[i, j]
            k = int(np.argmax(g))
            score = best[i][0]+float(g[k])
            if score > winner[0]:
                winner = (score, best[i][1]+[(ts[i].start(), ts[j].end(), LABELS[k])])
        best.append(winner)
    return best[-1][1]
