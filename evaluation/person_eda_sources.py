"""EDA of candidate PERSON data sources (InLegalNER + kk-legalrag-distant-v2 PERSON-rich acts).

Aggregate counts and hashes only (QR-04). Runs on Kaggle CPU.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import real_data  # noqa: E402

INLEGAL_FILES = {
    "train": "https://huggingface.co/datasets/opennyaiorg/InLegalNER/resolve/2e32a46e6714424979db8677b39dbc0aa7e308e7/data/train-00000-of-00001-de25c1ae1db42f79.parquet",
    "dev": "https://huggingface.co/datasets/opennyaiorg/InLegalNER/resolve/2e32a46e6714424979db8677b39dbc0aa7e308e7/data/dev-00000-of-00001-b148266485fd7aeb.parquet",
    "test": "https://huggingface.co/datasets/opennyaiorg/InLegalNER/resolve/2e32a46e6714424979db8677b39dbc0aa7e308e7/data/test-00000-of-00001-814a730def5e8488.parquet",
}

_ORG_STATE_HINT = re.compile(
    r"\b(?:State\s+of|Union\s+of|Government|Ltd\.?|Limited|Pvt\.?|Corp\.?|Corporation|Bank|Board|"
    r"Commission|Authority|Council|University|Company|Co\.|Inc\.?|LLP|LLC|Society|Trust|Association|"
    r"Committee|Ministry|Department|Municipal|Panchayat|Collector|Commissioner|Director|Secretary|"
    r"Inspector|Officer|Registrar|Tribunal|Court|Police|Railways|India)\b",
    re.IGNORECASE,
)

_KK_INIT = re.compile(r"(?-i:[А-ЯӘҒҚҢӨҰҮҺІЁ]\.\s*(?:[А-ЯӘҒҚҢӨҰҮҺІЁ]\.\s*)?[А-ЯӘҒҚҢӨҰҮҺІЁ][а-яәғқңөұүһіё]{2,})")
_KK_PATR = re.compile(r"[А-ЯӘҒҚҢӨҰҮҺІЁ][а-яәғқңөұүһіё]+(?:ұлы|улы|қызы|кызы|ович|евич|овна|евна)\b")
_KK_PERSON_ACT_CUE = re.compile(r"құрам|тағайында|төраға|хатшы|мүше|әкім|комиссия", re.IGNORECASE)


def eda_inlegal(cache: Path) -> dict:
    import pyarrow.parquet as pq

    report = {}
    for split, url in INLEGAL_FILES.items():
        path = cache / f"inlegal-{split}.parquet"
        if not path.is_file():
            req = urllib.request.Request(url, headers={"User-Agent": "PrivacyGuard-research"})
            path.write_bytes(urllib.request.urlopen(req, timeout=60).read())
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        table = pq.read_table(path)
        cols = table.column_names
        rows = table.to_pylist()
        label_counts = Counter()
        pet_resp_org_hint = Counter()
        has_person_rows = 0
        for row in rows:
            # Inspect schema dynamically
            ents = []
            if "annotations" in row and isinstance(row["annotations"], list):
                for ann in row["annotations"]:
                    for res in ann.get("result", []):
                        val = res.get("value", {})
                        lbls = val.get("labels", [])
                        txt = val.get("text", "")
                        if lbls:
                            ents.append((lbls[0], txt))
            elif "entities" in row and isinstance(row["entities"], list):
                for ent in row["entities"]:
                    ents.append((ent.get("label", ""), ent.get("text", "")))
            row_has_per = False
            for lbl, txt in ents:
                label_counts[lbl] += 1
                if lbl in ("JUDGE", "LAWYER", "WITNESS", "OTHER_PERSON"):
                    row_has_per = True
                if lbl in ("PETITIONER", "RESPONDENT"):
                    if _ORG_STATE_HINT.search(txt):
                        pet_resp_org_hint[f"{lbl}_looks_org_or_state"] += 1
                    else:
                        pet_resp_org_hint[f"{lbl}_looks_person"] += 1
            if row_has_per:
                has_person_rows += 1
        report[split] = {
            "url": url,
            "sha256": sha,
            "bytes": len(raw),
            "columns": cols,
            "rows": len(rows),
            "rows_with_unambiguous_person": has_person_rows,
            "label_counts": dict(label_counts.most_common()),
            "petitioner_respondent_heuristic": dict(pet_resp_org_hint),
        }
    return report


def eda_kk_legal_person(cache: Path) -> dict:
    item = next(d for d in real_data.load_registry()["datasets"] if d["id"] == "kk-legalrag-distant-v2")
    data = real_data.fetch(item, cache)
    excluded, regions, sentences = real_data.kk_legal_exclusions()
    acts = defaultdict(list)
    for record, text, _ in real_data.kk_legal_sentences(
        data, excluded, labels=False, exclude_regions=bool(regions),
        excluded_sentences=sentences, source_order=True,
    ):
        acts[record].append(text)
    stats = Counter()
    by_prefix = defaultdict(Counter)
    rich_acts = []
    for record, segs in acts.items():
        if not (3 <= len(segs) <= 60):
            continue
        stats["eligible_acts_3_60"] += 1
        joined = "\n".join(segs)
        n_init = len(_KK_INIT.findall(joined))
        n_patr = len(_KK_PATR.findall(joined))
        n_cue = len(_KK_PERSON_ACT_CUE.findall(joined))
        has_kk = not real_data.KAZAKH_LETTERS.isdisjoint(joined) if hasattr(real_data, "KAZAKH_LETTERS") else any(c in "әғқңөұүһіӘҒҚҢӨҰҮҺІ" for c in joined)
        if not has_kk:
            continue
        if n_init + n_patr >= 1:
            stats["acts_with_ge1_person_signal"] += 1
            by_prefix[record[0]]["acts_ge1"] += 1
            by_prefix[record[0]]["signals"] += n_init + n_patr
        if n_init + n_patr >= 3:
            stats["acts_with_ge3_person_signals"] += 1
            rich_acts.append((record, len(segs), n_init, n_patr, n_cue))
        if n_init + n_patr >= 5:
            stats["acts_with_ge5_person_signals"] += 1
    return {
        "total_acts": len(acts),
        "stats": dict(stats),
        "by_prefix": {k: dict(v) for k, v in sorted(by_prefix.items())},
        "rich_acts_ge3_count": len(rich_acts),
        "rich_acts_ge3_total_sentences": sum(x[1] for x in rich_acts),
        "rich_acts_ge3_total_init": sum(x[2] for x in rich_acts),
        "rich_acts_ge3_total_patr": sum(x[3] for x in rich_acts),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.cache.mkdir(parents=True, exist_ok=True)
    out = {
        "inlegalner": eda_inlegal(args.cache),
        "kk_legal_person_pool": eda_kk_legal_person(args.cache),
    }
    (args.out / "eda-sources.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
