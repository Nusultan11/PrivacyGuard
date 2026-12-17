"""Scalable, resumable acquisition and calibrated AI annotation of diverse Kazakh documents (QR-01..QR-15).

Downloads pinned, rights-cleared Kazakh public datasets from Hugging Face:
- `kaa-ml/kknews-dataset` (CC BY 4.0, rev fcbaf27b9150...): Kazakh news across business, finance,
  economy, government, courts, universities, and corporate announcements.
- `ffatty/plaintext-wikipedia-full-kazakh` (CC BY-SA 4.0, rev 8a0d9d5f016a...): Kazakh Wikipedia
  articles covering companies (ЖШС/АҚ), banks, universities, ministries, courts, and mixed-language
  institutions.

Selects organization-rich multi-paragraph original documents, deduplicates and partitions 70/15/15
by source_group hash (QR-03), annotates with the 3 registered deployable KazNERD teachers
(`h7_annotate_v3.predict_docs`, `unglue-v1`, 2-of-3 quorum + uncertain masking), curates training
boundaries & repeats with `kk_annotation_curate.py`, and verifies every output via
`annotation.release_rows` (`ai_documents_v1`).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import ai_annotation as ai  # noqa: E402
import annotation  # noqa: E402
import h7_annotate_v3 as h7  # noqa: E402
import kk_annotation_curate as curate  # noqa: E402
from privacyguard.detection_ner import KAZAKH_LETTERS  # noqa: E402


KKNEWS_URL = (
    "https://huggingface.co/datasets/kaa-ml/kknews-dataset/resolve/"
    "fcbaf27b91509fb8a42ec2851ef7759de5d4f6ff/data/train-00000-of-00004.parquet"
)
KKWIKI_URL = (
    "https://huggingface.co/datasets/ffatty/plaintext-wikipedia-full-kazakh/resolve/"
    "8a0d9d5f016a78503ef2c5a0638cc2292d9c3544/data/kkwiki_01_of_02_part01_of_03.txt.gz"
)

_ORG_CUE_RE = re.compile(
    r"(?:ЖШС|АҚ|КММ|МКҚК|РММ|РМК|ҰК|ҚҚ|ҚБ|ТОО|АО|"
    r"министрліг|комитет|департамент|басқарма|әкімдіг|мәслихат|агенттіг|"
    r"университет|институт|академия|банк|қор|корпорация|холдинг|компания|"
    r"кәсіпорн|зауыт|сот|прокуратура|палата|орталығ)",
    re.IGNORECASE,
)

_DOMAIN_RULES = (
    ("kk-corporate-finance", re.compile(r"(?:ЖШС|АҚ|банк|қор|холдинг|корпорация|компания|кәсіпорн|зауыт|инвестиц|биржа|қаржы)", re.IGNORECASE)),
    ("kk-education-science", re.compile(r"(?:университет|институт|академия|колледж|мектеп|ғылыми)", re.IGNORECASE)),
    ("kk-judicial-admin", re.compile(r"(?:сот|прокуратура|министрліг|комитет|департамент|әкімдіг|мәслихат|агенттіг|палата)", re.IGNORECASE)),
)


def _download_cached(url: str, dest: Path) -> tuple[Path, str]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()
        return dest, sha
    req = urllib.request.Request(url, headers={"User-Agent": "privacyguard-research"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
    tmp.replace(dest)
    return dest, h.hexdigest()


def _classify_domain(text: str, default: str) -> str:
    for dom, rx in _DOMAIN_RULES:
        if rx.search(text):
            return dom
    return default


def _split_segments(text: str, max_chars: int = 1200) -> list[str]:
    paras = [p.strip() for p in re.split(r"\r?\n+", text) if p.strip()]
    segs = []
    for p in paras:
        if len(p) <= max_chars:
            segs.append(p)
        else:
            # Split long paragraphs on sentence boundaries
            parts = re.split(r"(?<=[.!?])\s+", p)
            buf = ""
            for part in parts:
                if buf and len(buf) + 1 + len(part) > max_chars:
                    segs.append(buf.strip())
                    buf = part
                else:
                    buf = (buf + " " + part).strip() if buf else part
            if buf.strip():
                segs.append(buf.strip())
    return [s for s in segs if len(s) >= 20][:40]


def _bucket_split(source_group: str) -> str:
    val = int(hashlib.sha256(source_group.encode("utf-8")).hexdigest()[:8], 16) % 100
    if val < 70:
        return "training"
    if val < 85:
        return "development"
    return "held_out"


def _select_kknews(parquet_path: Path, source_sha: str, limit: int) -> list[dict]:
    import pyarrow.parquet as pq

    table = pq.read_table(parquet_path)
    cols = table.column_names
    text_col = next((c for c in ("content_text", "text", "content", "article", "body") if c in cols), cols[0])
    title_col = next((c for c in ("title", "headline") if c in cols), None)

    docs = []
    seen_hashes: set[str] = set()
    for idx in range(table.num_rows):
        raw = str(table[text_col][idx].as_py() or "").strip()
        if title_col:
            t = str(table[title_col][idx].as_py() or "").strip()
            if t and t not in raw[:len(t) + 20]:
                raw = f"{t}\n{raw}"
        if not (450 <= len(raw) <= 6000):
            continue
        if KAZAKH_LETTERS.isdisjoint(raw):
            continue
        if len(_ORG_CUE_RE.findall(raw)) < 2:
            continue
        norm_h = hashlib.sha256(re.sub(r"\s+", " ", raw.casefold()).encode("utf-8")).hexdigest()
        if norm_h in seen_hashes:
            continue
        seen_hashes.add(norm_h)
        segs = _split_segments(raw)
        if len(segs) < 2:
            continue
        doc_id = f"kknews-{norm_h[:12]}"
        raw_doc_sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        docs.append({
            "document_id": doc_id,
            "source_group": f"kknews-{norm_h[:12]}",
            "source_record": f"kknews-00000-{idx}",
            "source_sha256": raw_doc_sha,
            "domain": _classify_domain(raw, "kk-news-general"),
            "language": "kk",
            "segments": segs,
        })
        if len(docs) >= limit:
            break
    return docs


def _select_kkwiki(gz_path: Path, source_sha: str, limit: int) -> list[dict]:
    docs = []
    seen_hashes: set[str] = set()
    buf: list[str] = []
    art_idx = 0

    def _flush():
        nonlocal art_idx
        if not buf:
            return
        raw = "\n".join(buf).strip()
        buf.clear()
        art_idx += 1
        if not (500 <= len(raw) <= 5000):
            return
        if KAZAKH_LETTERS.isdisjoint(raw):
            return
        if len(_ORG_CUE_RE.findall(raw)) < 2:
            return
        norm_h = hashlib.sha256(re.sub(r"\s+", " ", raw.casefold()).encode("utf-8")).hexdigest()
        if norm_h in seen_hashes:
            return
        seen_hashes.add(norm_h)
        segs = _split_segments(raw)
        if len(segs) < 2:
            return
        raw_doc_sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        docs.append({
            "document_id": f"kkwiki-{norm_h[:12]}",
            "source_group": f"kkwiki-{norm_h[:12]}",
            "source_record": f"kkwiki-p01-{art_idx}",
            "source_sha256": raw_doc_sha,
            "domain": _classify_domain(raw, "kk-encyclopedia"),
            "language": "kk",
            "segments": segs,
        })

    with gzip.open(gz_path, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s:
                if sum(len(x) for x in buf) >= 500:
                    _flush()
                    if len(docs) >= limit:
                        break
            else:
                buf.append(s)
        if len(docs) < limit:
            _flush()
    return docs


def _annotate_and_write(
    docs: list[dict],
    teachers_specs: dict[str, dict],
    teacher_paths: dict[str, str],
    out_path: Path,
    *,
    curate_orgs: bool,
    batch_size: int = 32,
) -> dict:
    passes = {}
    for tid, path in teacher_paths.items():
        passes[tid] = h7.predict_docs(path, teachers_specs[tid], docs, unglue=True, batch_size=batch_size)

    compiled_rules = curate._compiled_kk_rules()
    raw_rows = []
    for idx, doc in enumerate(docs):
        acc, unc = ai.ensemble({tid: passes[tid][idx] for tid in passes}, need=2)
        # Keep only PERSON and ORGANIZATION mentions; link PERSONs deterministically
        mentions = []
        person_links: dict[str, int] = {}
        next_pid = 1
        for seg_i, s, e, cat in sorted(acc):
            if cat not in ("PERSON", "ORGANIZATION"):
                continue
            seg_txt = doc["segments"][seg_i]
            s, e = curate._trim_non_blank(seg_txt, s, e)
            if s >= e or "\n" in seg_txt[s:e]:
                continue
            if cat == "PERSON":
                key = seg_txt[s:e].strip().casefold()
                if key not in person_links:
                    person_links[key] = next_pid
                    next_pid += 1
                mentions.append([seg_i, s, e, "PERSON", person_links[key]])
            else:
                mentions.append([seg_i, s, e, "ORGANIZATION", None])
        unc_list = []
        for seg_i, s, e in sorted(unc):
            seg_txt = doc["segments"][seg_i]
            s, e = curate._trim_non_blank(seg_txt, s, e)
            if s < e and "\n" not in seg_txt[s:e]:
                if not any(m[0] == seg_i and m[1] < e and s < m[2] for m in mentions):
                    unc_list.append([seg_i, s, e])
        raw_rows.append({
            "format": annotation.AI_FORMAT,
            "categories": ["ORGANIZATION", "PERSON"],
            "document": {
                "document_id": doc["document_id"],
                "source_group": doc["source_group"],
                "source_record": doc["source_record"],
                "source_sha256": doc["source_sha256"],
                "domain": doc["domain"],
                "language": doc["language"],
                "segments": doc["segments"],
            },
            "mentions": mentions,
            "uncertain": unc_list,
        })

    before_audit = curate.audit_release(raw_rows, compiled_rules)
    curation_stats = Counter()
    final_rows = (
        [curate.curate_document(r, compiled_rules, curation_stats) for r in raw_rows]
        if curate_orgs else raw_rows
    )
    after_audit = curate.audit_release(final_rows, compiled_rules)

    out_bytes = b"".join(annotation.encode(r) for r in final_rows)
    verified = list(annotation.release_rows(out_bytes, release_format=annotation.AI_FORMAT))
    if len(verified) != len(final_rows):
        raise SystemExit(f"release_rows count mismatch: {len(verified)} != {len(final_rows)}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_bytes)
    return {
        "file": out_path.name,
        "sha256": hashlib.sha256(out_bytes).hexdigest(),
        "documents": len(final_rows),
        "domains": dict(sorted(Counter(r["document"]["domain"] for r in final_rows).items())),
        "curated": curate_orgs,
        "curation_actions": dict(sorted(curation_stats.items())),
        "before_audit": before_audit,
        "after_audit": after_audit,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/tmp/kk-diverse-cache"))
    parser.add_argument("--kknews-limit", type=int, default=450)
    parser.add_argument("--kkwiki-limit", type=int, default=350)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args(argv)

    started = time.perf_counter()
    args.out.mkdir(parents=True, exist_ok=True)

    print("Downloading pinned Kazakh sources...", flush=True)
    kknews_path, kknews_sha = _download_cached(KKNEWS_URL, args.cache / "kknews-train-00000.parquet")
    kkwiki_path, kkwiki_sha = _download_cached(KKWIKI_URL, args.cache / "kkwiki-p01.txt.gz")
    print(f"kknews sha256={kknews_sha[:12]} kkwiki sha256={kkwiki_sha[:12]}", flush=True)

    docs = _select_kknews(kknews_path, kknews_sha, args.kknews_limit) + _select_kkwiki(kkwiki_path, kkwiki_sha, args.kkwiki_limit)
    print(f"Selected {len(docs)} diverse Kazakh documents", flush=True)

    splits: dict[str, list[dict]] = {"training": [], "development": [], "held_out": []}
    for d in docs:
        splits[_bucket_split(d["source_group"])].append(d)
    print({k: len(v) for k, v in splits.items()}, flush=True)

    # Resolve registered deployable KazNERD teachers from evaluation/models.json
    models_reg = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    ann_models = {m["id"]: m for m in models_reg["annotation_models"]}
    teacher_specs = {tid: ann_models[tid] for tid in h7.KK_TEACHERS}

    from huggingface_hub import snapshot_download
    teacher_paths = {}
    for tid, spec in teacher_specs.items():
        teacher_paths[tid] = snapshot_download(repo_id=spec["repo"], revision=spec["revision"])
        print(f"Loaded teacher {tid} @ {spec['revision'][:10]}", flush=True)

    split_receipts = {}
    for sname, sdocs in splits.items():
        if not sdocs:
            continue
        print(f"Annotating split={sname} ({len(sdocs)} docs)...", flush=True)
        # Curate training & development with policy-aligned boundaries; also curate held_out with
        # identical policy-aligned rules so boundary definitions are consistent (clearly disclosed).
        out_file = args.out / f"kk-diverse-ai-v1-{sname}.jsonl"
        split_receipts[sname] = _annotate_and_write(
            sdocs, teacher_specs, teacher_paths, out_file,
            curate_orgs=True, batch_size=args.batch_size,
        )

    receipt = {
        "tool": "evaluation/kk_diverse_job.py",
        "sources": {
            "kknews": {"url": KKNEWS_URL, "sha256": kknews_sha, "licence": "CC BY 4.0"},
            "kkwiki": {"url": KKWIKI_URL, "sha256": kkwiki_sha, "licence": "CC BY-SA 4.0"},
        },
        "teacher_models": list(h7.KK_TEACHERS),
        "elapsed_seconds": round(time.perf_counter() - started, 1),
        "splits": split_receipts,
    }
    (args.out / "kk-diverse-ai-v1-receipt.json").write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
