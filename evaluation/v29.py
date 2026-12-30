"""V29 large-scale corpus consolidation, backbone verification, and calibrated whole-span decoding."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import provenance as pv
import v28

DATA = v28.DATA
LABELS = v28.LABELS
WIDTH = v28.WIDTH
DEV = v28.DEV

BACKBONES = {
    "e5-small": {
        "model_id": "intfloat/multilingual-e5-small",
        "revision": v28.REV,
        "path": v28.BASE,
        "hidden": 384,
        "layers": 12,
        "pins": dict(v28.PINS),
    },
    "xlmr-base": {
        "model_id": "FacebookAI/xlm-roberta-base",
        "revision": "e73636d4f797dec63c3081bb6ed5c7b0bb3f2089",
        "path": Path.home() / ".cache/huggingface/hub/models--FacebookAI--xlm-roberta-base/snapshots/e73636d4f797dec63c3081bb6ed5c7b0bb3f2089",
        "hidden": 768,
        "layers": 12,
        "pins": {
            "model.safetensors": "6fd4797bc397c3b8b55d6bb5740366b57e6a3ce91c04c77f22aafc0c128e6feb",
            "tokenizer.json": "a898ea75433890f6610f4e470b8ebeb0c21dce5c8dd61f892eb09eb5919d2e2c",
            "config.json": "d66ed8cd4f2a93b358c245e50736fa389ed4f35c0bae7aad0b32abb20c62b579",
        },
    },
}

# Complete training sources (all 14 LOCATION-complete V24 sources)
V29_COMPLETE_CAPS: dict[str, int | None] = {
    "kaznerd-train": 30000,
    "kk-v15-train-ai-v2": None,
    "kk-v16-biz-train-ai-v2": None,
    "ru-ai-complete-v4": 65000,
    "factrueval-2016": None,
    "tab-echr-train": None,
    "mapa-en-train": None,
    "cuad-contracts-ai-v2": None,
    "enron-business-ai-v2": None,
    "fewnerd-train": 25000,
    "masc-3.0.0-train": 15000,
    "uner-en-ewt-train": None,
    "btc-twitter": None,
    "wnut17-train": None,
}

V29_COMPLETE_REPEATS: dict[str, int] = {
    "kk-v15-train-ai-v2": 2,
    "kk-v16-biz-train-ai-v2": 4,
    "factrueval-2016": 5,
    "mapa-en-train": 2,
    "cuad-contracts-ai-v2": 2,
    "enron-business-ai-v2": 2,
}

# Curated domain-gap partial auxiliary sources (never treat unmarked spans as negatives)
V29_PARTIAL_CAPS: dict[str, int | None] = {
    "ruslawod-09-business": 10000,
    "ruslawod-10": 8000,
    "wikiner-ru-wp3": 10000,
    "opennyai-legal-train": 6000,
    "kk-legal-person-ai-v3": None,
    "kk-legalrag-distant-v2": 4000,
    "wikiann-kk-train": None,
}


def require(ok: bool, code: str) -> None:
    if not ok:
        raise ValueError(code)


def read(path: Path):
    return json.loads(path.read_bytes())


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify(backbone: str = "e5-small", *, include_partial: bool = False) -> dict:
    """Verify V24 corpus integrity, contamination-scan.v3 freshness, and pinned backbone weights."""
    record, pin = pv.require_corpus_integrity(
        DATA,
        allow_research=False,
        require_files=("training.jsonl", "development.jsonl", "auxiliary.jsonl"),
        include_partial=include_partial,
    )
    prior = read(Path(__file__).resolve().parents[1] / "docs/quality/ml/v27-20261230/train.json")
    require(pin == prior["provenance"], "CORPUS_PIN_MISMATCH")
    spec = BACKBONES[backbone]
    for name, expected in spec["pins"].items():
        require(pv.file_sha256(spec["path"] / name) == expected, f"BASE_PIN:{backbone}:{name}")
    return record


tokens = v28.tokens
align = v28.align
encode = v28.encode
chunks = v28.chunks


def blocked_spans(ts, unknown: list[list[int]]):
    """Yield (i, j) token-index pairs overlapping any uncertain character interval."""
    for x, y in unknown:
        require(0 <= x < y, "UNKNOWN_INTERVAL")
        for i in range(len(ts)):
            if ts[i].start() >= y:
                break
            for j in range(i, min(len(ts), i + WIDTH)):
                if ts[j].end() > x:
                    yield i, j


def select_v29(
    *,
    profile: str = "v29_complete",
    include_unknown: bool = True,
    include_partial: bool = False,
) -> tuple[list[dict], dict[str, dict]]:
    """Select consolidated V29 training rows with exact provenance, deduplication, and counts.

    Profiles:
      - 'v28': exact V28 23,631 complete rows (for controlled depth/loss ablations).
      - 'v29_complete': consolidated 14-source complete + balanced unknown-masked rows.
      - 'v29_partial': 'v29_complete' + curated partial auxiliary rows (marked partial=True).
    """
    if profile == "v28":
        rows, counts = v28.select(True)
        out_rows = [dict(r, partial=False) for r in rows]
        return out_rows, {k: dict(c) for k, c in counts.items()}

    require(profile in ("v29_complete", "v29_partial"), f"PROFILE:{profile}")
    if profile == "v29_partial":
        include_partial = True

    reg = {i["id"]: i for i in read(Path(__file__).with_name("datasets.json"))["datasets"]}
    pools: dict[str, list[dict]] = defaultdict(list)
    with (DATA / "training.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] in V29_COMPLETE_CAPS:
                pools[row["dataset"]].append(row)

    used: set[str] = set()
    rows: list[dict] = []
    counts: dict[str, dict] = {}

    for key, cap in V29_COMPLETE_CAPS.items():
        item = reg[key]
        require(
            item["annotation"]["coverage"] == "complete"
            and item["role"] in ("split", "training")
            and item.get("deployable_training") is True,
            f"SCOPE:{key}",
        )
        c = Counter(pool=len(pools[key]), cap=cap if cap is not None else -1)
        for r in sorted(pools[key], key=lambda x: digest(x["text"])):
            unk = r.get("unknown") or []
            if unk and not include_unknown:
                c["unknown_dropped"] += 1
                continue
            if cap is not None and c["used"] >= cap:
                c["capped"] += 1
                continue
            text = r["text"]
            ts = tokens(text)
            if not (1 <= len(ts) <= 128):
                c["too_long"] += 1
                continue
            aligned = align(ts, r["spans"])
            if aligned is None:
                c["unrepresentable"] += 1
                continue
            if unk:
                if any(b > len(text) or a < 0 or a >= b for a, b in unk):
                    c["bad_unknown"] += 1
                    continue
                if any(a < y and x < b for a, b, _ in r["spans"] for x, y in unk):
                    c["unknown_conflict"] += 1
                    continue
            h = digest(text)
            if h in used:
                c["duplicate"] += 1
                continue
            used.add(h)
            rows.append(dict(r, partial=False))
            c["used"] += 1
            if unk:
                c["unknown_used"] += 1
            c["negative"] += int(not r["spans"])
            for a, b, k in r["spans"]:
                c[k] += 1
                c["long_org"] += int(k == LABELS[1] and len(text[a:b].split()) >= 4)
        require(c["used"] > 0, f"EMPTY:{key}")
        counts[key] = dict(c)

    if include_partial:
        aux_pools: dict[str, list[dict]] = defaultdict(list)
        with (DATA / "auxiliary.jsonl").open("rb") as stream:
            for row in map(json.loads, stream):
                if row["dataset"] in V29_PARTIAL_CAPS:
                    aux_pools[row["dataset"]].append(row)
        for key, cap in V29_PARTIAL_CAPS.items():
            item = reg[key]
            require(
                item["annotation"]["coverage"] == "partial"
                and item["role"] in ("split", "training")
                and item.get("deployable_training") is True,
                f"PARTIAL_SCOPE:{key}",
            )
            c = Counter(pool=len(aux_pools[key]), cap=cap if cap is not None else -1, partial=1)
            for r in sorted(aux_pools[key], key=lambda x: digest(x["text"])):
                if cap is not None and c["used"] >= cap:
                    c["capped"] += 1
                    continue
                if not r.get("spans"):
                    c["no_positive"] += 1
                    continue
                text = r["text"]
                ts = tokens(text)
                if not (1 <= len(ts) <= 128):
                    c["too_long"] += 1
                    continue
                if align(ts, r["spans"]) is None:
                    c["unrepresentable"] += 1
                    continue
                h = digest(text)
                if h in used:
                    c["duplicate"] += 1
                    continue
                used.add(h)
                rows.append(dict(r, partial=True))
                c["used"] += 1
                for a, b, k in r["spans"]:
                    c[k] += 1
                    c["long_org"] += int(k == LABELS[1] and len(text[a:b].split()) >= 4)
            require(c["used"] > 0, f"EMPTY_PARTIAL:{key}")
            counts[key] = dict(c)

    return rows, counts


def select_dev() -> tuple[list[dict], dict]:
    """Use the exact V28 development set (3,909 lines across 8 sources) for apples-to-apples comparison."""
    return v28.select(False)


def decode(ts, scores, thresholds: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> list[tuple[int, int, str]]:
    """Exact dynamic-programming whole-span decoding with per-category log-odds thresholds."""
    import numpy as np

    tau = np.asarray(thresholds, dtype=np.float32)
    gains = scores[..., 1:] - scores[..., :1] - tau
    best = [(0.0, [])]
    for j in range(len(ts)):
        winner = best[-1]
        for i in range(max(0, j - WIDTH + 1), j + 1):
            g = gains[i, j]
            k = int(np.argmax(g))
            score = best[i][0] + float(g[k])
            if score > winner[0]:
                winner = (score, best[i][1] + [(ts[i].start(), ts[j].end(), LABELS[k])])
        best.append(winner)
    return best[-1][1]


def make_targets(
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
):
    """Build (target_ids, sample_weights) matrices of shape (n_tok, n_tok) using pure NumPy."""
    import numpy as np

    n = len(ts)
    d = np.arange(n)[None, :] - np.arange(n)[:, None]
    valid = (d >= 0) & (d < WIDTH)

    if partial:
        y = np.full((n, n), -100, dtype=np.int64)
        w = np.zeros((n, n), dtype=np.float32)
    else:
        y = np.where(valid, 0, -100).astype(np.int64)
        w = np.where(valid, 1.0, 0.0).astype(np.float32)

    unk_mask = np.zeros((n, n), dtype=bool)
    if unknown:
        for i, j in blocked_spans(ts, unknown):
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
                if not gold_occ[ti : tj + 1].any():
                    y[ti, tj] = tk
                    w[ti, tj] = teacher_pos_weight
            elif is_ai_source and y[ti, tj] == 0:
                y[ti, tj] = -100
                w[ti, tj] = 0.0
        if partial:
            occ = gold_occ | teacher_occ
            pref = np.concatenate([[0], np.cumsum(occ.astype(np.int32))])
            for i in range(n):
                for j in range(i, min(n, i + WIDTH)):
                    if y[i, j] == -100 and (pref[j + 1] - pref[i]) == 0:
                        y[i, j] = 0
                        w[i, j] = teacher_neg_weight

    return y, w
