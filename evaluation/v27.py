"""V27 offline structured ORG learning on pinned, complete V24 lines."""
import hashlib
import json
import re
import sys
import tarfile
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from v25 import ORG, check, features, fp

KK = ("kaznerd-train", "kk-v15-train-ai-v2", "kk-v16-biz-train-ai-v2")
OTHER = ("ru-ai-complete-v4", "tab-echr-train", "mapa-en-train")
ARMS = {"bio": KK, "ends": KK, "news": KK[:1], "joint": KK + OTHER}
DEV = ("kaznerd-valid", "kk-v16-biz-dev-ai-20261222", "ru-v24-dev-e1ai-20261228",
       "tab-echr-dev", "mapa-en-dev")
PARAM = {"max_iterations": 30, "c2": 0.25, "feature.minfreq": 2., "feature.possible_transitions": True}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def corpus(part):
    import provenance
    import real_data
    from privacyguard.storage import resolve_storage_root
    from v25_recipe import PIN
    path = resolve_storage_root(None, repo_root=fp.ROOT) / "datasets/processed/v24-unified-corpus-20261228.tar.gz"
    check(provenance.file_sha256(path) == PIN, "ARCHIVE")
    reg = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(path) as archive:
        folder = Path(tmp)
        files = ("training.jsonl", "development.jsonl", "auxiliary.jsonl")
        for name in (*files, "provenance.json", "prepare-receipt.json"):
            (folder / name).write_bytes(archive.extractfile(name).read())
        record, digest = provenance.require_corpus_integrity(
            folder, allow_research=False, require_files=files, include_partial=True)
        meta = json.loads((folder / "prepare-receipt.json").read_bytes())
        check(meta["leakage_audit"]["datasets_register_sha256"] ==
              provenance.file_sha256(Path(__file__).with_name("datasets.json")), "REGISTER")
        keys = KK + OTHER if part == "training" else DEV
        sources = {}
        for key in keys:
            item = reg[key]
            real_data.check_admission(item)
            check(item["sha256"] == meta["datasets"][key]["sha256"] and
                  item["annotation"]["coverage"] == "complete" and
                  (item["role"] == part or (part == "training" and key == KK[0] and item["role"] == "split")),
                  "SCOPE")
            sources[key] = dict(sha256=item["sha256"], domain=item["domain"], language=item["language"],
                                licence=item["licence"], evidence="E1" if item["annotation"]["human_verified"] else "E1-AI")
        pools = defaultdict(list)
        with (folder / (part+".jsonl")).open("rb") as stream:
            for row in map(json.loads, stream):
                if row["dataset"] in keys:
                    pools[row["dataset"]].append(row)
        check(set(keys) == set(pools), "MISSING")
        return pools, dict(sources=sources, archive=PIN, provenance=digest, audit=meta["leakage_audit"])


def tokens(text):
    return list(re.finditer(r"\w+|[^\w\s]", text))


def encode(ts, spans, ends):
    starts = {t.start(): i for i, t in enumerate(ts)}
    stops = {t.end(): i for i, t in enumerate(ts)}
    tags = ["O"] * len(ts)
    for a, b, kind in spans:
        if kind != ORG:
            continue
        if a not in starts or b not in stops:
            return None
        i, j = starts[a], stops[b]
        check(i <= j and all(t == "O" for t in tags[i:j+1]), "OVERLAP")
        tags[i:j+1] = ["B"] + ["I"] * (j-i)
        if ends:
            tags[j] = "S" if j == i else "E"
    return tags


def inputs(ts):
    local = []
    for token in ts:
        w = token.group()
        low = w.casefold()
        shape = re.sub(r"(.)\1+", r"\1", "".join("X" if c.isupper() else "x" if c.islower()
                                                else "0" if c.isdigit() else c for c in w))
        local.append(["w"+sha(low.encode())[:16], "s"+shape, "p"+sha(low[:3].encode())[:12],
                      "e"+sha(low[-3:].encode())[:12], "t"+sha(low[-2:].encode())[:12]])
    return [["bias"] + [str(d)+f for d in (-2, -1, 0, 1, 2)
                        for f in (local[i+d] if 0 <= i+d < len(ts) else ["edge"])]
            for i in range(len(ts))]


def decode(ts, tags):
    start = None
    for i, (t, tag) in enumerate(zip(ts, tags, strict=True)):
        if start is not None and tag in ("O", "B", "S"):
            yield start, ts[i-1].end()
            start = None
        if tag != "O" and start is None:
            start = t.start()
        if tag in ("S", "E"):
            yield start, t.end()
            start = None
    if start is not None:
        yield start, ts[-1].end()


def train(folder):
    import pycrfsuite
    import importlib.metadata
    pools, info = corpus("training")
    info.update(params=PARAM, version=importlib.metadata.version("python-crfsuite"),
                code=sha(Path(__file__).read_bytes()), models={})
    rows = []
    for key, pool in pools.items():
        stats = Counter(pool=len(pool))
        info["sources"][key]["counts"] = stats
        for row in sorted(pool, key=lambda r: sha(r["text"].encode())):
            text = row["text"]
            if row.get("unknown"):
                stats["unknown"] += 1
                continue
            ts = tokens(text)
            if not 1 <= len(ts) <= 128 or encode(ts, row["spans"], True) is None:
                stats["unaligned_or_length"] += 1
                continue
            if stats["used"] >= 7000:
                break
            stats["used"] += 1
            stats["negative"] += not any(k == ORG for _, _, k in row["spans"])
            for a, b, k in row["spans"]:
                stats[k] += 1
                if k == ORG:
                    stats.update(features(text[a:b], text))
                    stats["long4"] += len(text[a:b].split()) >= 4
            rows.append((sha(text.encode()), key, row))
        check(stats["used"] and stats[ORG], "EMPTY:"+key)
        print(key, stats, flush=True)
    rows.sort(key=lambda x: x[:2])
    for arm, keys in ARMS.items():
        trainer = pycrfsuite.Trainer(verbose=False)
        trainer.set_params(PARAM)
        order = hashlib.sha256()
        for _, key, row in rows:
            if key in keys:
                ts = tokens(row["text"])
                trainer.append(inputs(ts), encode(ts, row["spans"], arm != "bio"))
                order.update(json.dumps(row, sort_keys=True).encode()+b"\n")
        path = folder / (arm+".crf")
        check(not path.exists(), "EXISTS")
        trainer.train(str(path))
        info["models"][arm] = dict(keys=keys, order=order.hexdigest(), bytes=path.stat().st_size,
                                   sha256=sha(path.read_bytes()))
        print(arm, info["models"][arm]["bytes"], flush=True)
    (folder/"train.json").write_text(json.dumps(info, indent=2))


if __name__ == "__main__":
    train(Path(sys.argv[1]))
