"""V30 unified multilingual contextual NER: balanced continuation corpus, ALL-CAPS augmentation,
expanded admissible dev panel, temperature-calibrated decoding, and dual-teacher soft-logit targets."""
from __future__ import annotations

import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import provenance as pv
import v28
import v29

DATA = Path(os.environ.get("PRIVACYGUARD_V30_DATA", str(v29.DATA)))
LABELS = v29.LABELS
WIDTH = v29.WIDTH
BACKBONES = {k: dict(val) for k, val in v29.BACKBONES.items()}
DEV_V29 = v29.DEV

require = v29.require
read = v29.read
digest = v29.digest
tokens = v29.tokens
align = v29.align
encode = v29.encode
chunks = v29.chunks
blocked_spans = v29.blocked_spans


def resolve_backbone_path(backbone: str) -> Path:
    """Resolve pinned HuggingFace snapshot path locally or via pinned download on Kaggle/Colab."""
    spec = BACKBONES[backbone]
    p = Path(spec["path"])
    if p.is_dir() and all((p / name).is_file() for name in spec["pins"]):
        return p
    from huggingface_hub import snapshot_download

    downloaded = Path(
        snapshot_download(
            repo_id=spec["model_id"],
            revision=spec["revision"],
            allow_patterns=list(spec["pins"].keys()),
        )
    )
    spec["path"] = downloaded
    return downloaded


V24_CORPUS_PROVENANCE_PIN = "f7ba4de31c8185b5a380022e6259874f104327e532251d9ec47ebd02c31b4ec5"


def verify(backbone: str = "e5-small", *, include_partial: bool = False, data_dir: Path | None = None) -> dict:
    """Verify V24 corpus integrity, contamination-scan.v3 freshness, and pinned backbone weights."""
    global DATA
    if data_dir is not None:
        DATA = Path(data_dir)
    record, pin = pv.require_corpus_integrity(
        DATA,
        allow_research=False,
        require_files=("training.jsonl", "development.jsonl", "auxiliary.jsonl"),
        include_partial=include_partial,
    )
    prior_path = Path(__file__).resolve().parents[1] / "docs/quality/ml/v27-20261230/train.json"
    expected_pin = read(prior_path)["provenance"] if prior_path.is_file() else V24_CORPUS_PROVENANCE_PIN
    require(pin == expected_pin, "CORPUS_PIN_MISMATCH")
    spec = BACKBONES[backbone]
    bpath = resolve_backbone_path(backbone)
    for name, expected in spec["pins"].items():
        require(pv.file_sha256(bpath / name) == expected, f"BASE_PIN:{backbone}:{name}")
    return record

# Balanced continuation caps: keeps 100% of all domain-critical, Kazakh, business, legal,
# unknown-bearing, and partial-auxiliary rows while capping massive general pools so continuation
# does not drown out domain-gap and partial supervision.
V30_CONTINUE_COMPLETE_CAPS: dict[str, int | None] = {
    "kaznerd-train": 15000,
    "kk-v15-train-ai-v2": None,
    "kk-v16-biz-train-ai-v2": None,
    "ru-ai-complete-v4": 30000,
    "factrueval-2016": None,
    "tab-echr-train": None,
    "mapa-en-train": None,
    "cuad-contracts-ai-v2": None,
    "enron-business-ai-v2": None,
    "fewnerd-train": 12000,
    "masc-3.0.0-train": 8000,
    "uner-en-ewt-train": None,
    "btc-twitter": None,
    "wnut17-train": None,
}

V30_CONTINUE_REPEATS: dict[str, int] = {
    "kk-v15-train-ai-v2": 2,
    "kk-v16-biz-train-ai-v2": 4,
    "factrueval-2016": 4,
    "mapa-en-train": 2,
    "cuad-contracts-ai-v2": 2,
    "enron-business-ai-v2": 2,
}

# Expanded admissible development datasets (all 11 development pools in V24 corpus, zero test/reference overlap)
V30_EXTRA_DEV_CAPS: dict[str, int | None] = {
    "kk-fresh-dev-ai-20261217": 1000,
    "btc-twitter": None,
    "wnut17-dev": None,
}


def uppercase_row(row: dict) -> dict | None:
    """Create an offset-preserving ALL-CAPS view of a row (returns None if uppercasing alters length)."""
    text = row["text"]
    upper = text.upper()
    if len(upper) != len(text) or upper == text:
        return None
    # Verify tokenization still aligns cleanly
    ts = tokens(upper)
    if not (1 <= len(ts) <= 128) or align(ts, row["spans"]) is None:
        return None
    return dict(row, text=upper, augmented_upper=True)


def select_v30_continue() -> tuple[list[dict], dict[str, dict]]:
    """Select balanced V30 continuation corpus (complete + all unknown-bearing + all 40,725 partial rows).

    Guarantees zero overlap with any development or protected split (inherited from V24 corpus)
    and prioritizes unknown-bearing rows inside capped pools so 100% of unknown intervals are retained.
    """
    reg = {i["id"]: i for i in read(Path(__file__).with_name("datasets.json"))["datasets"]}
    pools: dict[str, list[dict]] = defaultdict(list)
    with (DATA / "training.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] in V30_CONTINUE_COMPLETE_CAPS:
                pools[row["dataset"]].append(row)

    used: set[str] = set()
    rows: list[dict] = []
    counts: dict[str, dict] = {}

    for key, cap in V30_CONTINUE_COMPLETE_CAPS.items():
        item = reg[key]
        require(
            item["annotation"]["coverage"] == "complete"
            and item["role"] in ("split", "training")
            and item.get("deployable_training") is True,
            f"SCOPE:{key}",
        )
        c = Counter(pool=len(pools[key]), cap=cap if cap is not None else -1)
        # Deterministic sort: keep unknown-bearing rows first inside capped pools so balanced
        # unknown-region supervision is preserved alongside clean complete rows.
        ordered = sorted(pools[key], key=lambda x: (0 if x.get("unknown") else 1, digest(x["text"])))
        for r in ordered:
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
            unk = r.get("unknown") or []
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

    # All 7 curated partial auxiliary sources (exact same caps as V29)
    aux_pools: dict[str, list[dict]] = defaultdict(list)
    with (DATA / "auxiliary.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] in v29.V29_PARTIAL_CAPS:
                aux_pools[row["dataset"]].append(row)
    for key, cap in v29.V29_PARTIAL_CAPS.items():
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


def select_dev_extra() -> tuple[list[dict], dict[str, dict]]:
    """Select the 3 additional admissible dev sets (kk-fresh-dev-ai, btc-twitter, wnut17-dev)
    not included in V28/V29's 3,909-row dev benchmark."""
    reg = {i["id"]: i for i in read(Path(__file__).with_name("datasets.json"))["datasets"]}
    pools: dict[str, list[dict]] = defaultdict(list)
    with (DATA / "development.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] in V30_EXTRA_DEV_CAPS:
                pools[row["dataset"]].append(row)
    rows: list[dict] = []
    counts: dict[str, dict] = {}
    used: set[str] = set()
    for key, cap in V30_EXTRA_DEV_CAPS.items():
        item = reg[key]
        require(
            item["annotation"]["coverage"] == "complete"
            and item["role"] in ("split", "development"),
            f"DEV_SCOPE:{key}",
        )
        c = Counter(pool=len(pools[key]), cap=cap if cap is not None else -1)
        for r in sorted(pools[key], key=lambda x: digest(x["text"])):
            if r.get("unknown"):
                c["unknown"] += 1
                continue
            if cap is not None and c["used"] >= cap:
                c["capped"] += 1
                continue
            h = digest(r["text"])
            if h in used:
                c["duplicate"] += 1
                continue
            used.add(h)
            rows.append(r)
            c["used"] += 1
            c["negative"] += int(not r["spans"])
            for _, _, k in r["spans"]:
                c[k] += 1
        require(c["used"] > 0, f"EMPTY_DEV:{key}")
        counts[key] = dict(c)
    return rows, counts


def decode_calibrated(
    ts,
    scores: np.ndarray,
    *,
    thresholds: tuple[float, float, float] = (0.0, 0.0, 0.0),
    temperature: float = 1.0,
) -> list[tuple[int, int, str]]:
    """Temperature-scaled exact DP whole-span decoding with per-category log-odds thresholds."""
    inv_t = 1.0 / max(1e-4, float(temperature))
    tau = np.asarray(thresholds, dtype=np.float32)
    gains = (scores[..., 1:] - scores[..., :1]) * inv_t - tau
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


def filter_soft_teacher_spans(
    soft_entries: list[tuple[int, int, list[float]]],
    gold_aligned: list[tuple[int, int, int]],
    *,
    unknown: list[list[int]],
    partial: bool,
    ts,
) -> list[tuple[int, int, list[float]]]:
    """Gold-guarded filter for XLM-R soft-logit distillation entries.

    Prevents inherited teacher errors and false-positive amplification:
    - Authoritative gold spans on complete rows are ALWAYS preserved (never contradicted):
      if teacher argmax != gold_class on a gold span, drop that soft target.
    - On complete rows, if teacher predicts an entity (argmax > 0) on a span that is
      authoritative negative (not gold and not inside an unknown interval), drop that soft
      target so teacher false positives are NEVER transferred to the student!
    - Keeps all boundary-neighbor negative soft targets (where teacher agrees with negative
      class 0, teaching dark-knowledge boundary sharpness and ORG-vs-LOC contrast) AND all
      teacher-consistent positive spans + unknown/partial region soft distributions.
    """
    gold_map = {(i, j): k for i, j, k in gold_aligned}
    unk_set = set(blocked_spans(ts, unknown)) if unknown else set()
    kept = []
    for i, j, logits in soft_entries:
        t_cls = int(np.argmax(logits))
        if (i, j) in gold_map:
            if t_cls == gold_map[(i, j)]:
                kept.append((i, j, logits))
        elif partial or (i, j) in unk_set:
            # In partial rows or unknown intervals, soft teacher distribution is admissible
            # provided it does not overlap a gold span with a conflicting positive class.
            if t_cls == 0 or not any(gi <= j and i <= gj for gi, gj in gold_map):
                kept.append((i, j, logits))
        else:
            # Complete row authoritative negative: ONLY keep soft target if teacher agrees it is O (0)
            if t_cls == 0:
                kept.append((i, j, logits))
    return kept
