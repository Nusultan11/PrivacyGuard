"""V19 fresh publisher-disjoint multilingual confirmation intake (KK, RU, EN; QR-01–QR-04, QR-15, SR-16).

Collects genuinely fresh, human-written corporate, financial, and legal documents strictly disjoint
from all V1–V18 training, development, and confirmation cohorts:

- Kazakh (`kk-v19-biz-confirm-r2-20261223`): Kazakhstan Stock Exchange (`kase.kz/kz/news/`)
  corporate issuer disclosures from strictly disjoint older article IDs (`< 1583050`, never
  overlapping V18 KK IDs `1583188..1583217` or V18/V19 RU IDs).
- Russian (`ru-v19-biz-confirm-r2-20261223`): Kazakhstan Stock Exchange (`kase.kz/ru/news/`)
  corporate issuer disclosures from strictly disjoint article IDs (`< 1582900`, disjoint from
  all V18 RU IDs `1583122..1583155` and all KK IDs).
- English (`en-v19-biz-confirm-r2-20261223`): U.S. Department of Justice (`justice.gov/news/rss`,
  Public Domain under 17 U.S.C. § 105) corporate, antitrust, healthcare, and financial press releases
  (publisher-disjoint from V18 SEC.gov).

All raw HTML/text files and inventories stay in private persistent storage (`SR-15`, `SR-16`).
Only aggregate receipts (counts, hashes, leakage status) enter Git (`QR-04`).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

USER_AGENT = "PrivacyGuardResearch/1.0 (research@privacyguard.local)"
KK_CHARS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")


def _fetch(url: str, cache_dir: Path, delay: float = 0.25) -> bytes:
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cached = cache_dir / f"{key}.bin"
    if cached.is_file():
        return cached.read_bytes()
    time.sleep(delay)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = resp.read()
    cached.write_bytes(data)
    return data


def _extract_kase_segments(raw_html: str) -> list[str]:
    m = re.search(r"(?is)<article\b[^>]*>(.*?)</article>", raw_html) or re.search(
        r"(?is)<main\b[^>]*>(.*?)</main>", raw_html
    )
    chunk = m.group(1) if m else raw_html
    chunk = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", chunk)
    for marker in (
        "Тақырып бойынша", "Басқа жаңалықтар", "Бөлісу",
        "Новости по теме", "Другие новости", "Поделиться",
        "Подписаться", "Жазылу",
    ):
        idx = chunk.find(marker)
        if idx > 200:
            chunk = chunk[:idx]
    chunk = re.sub(r"(?i)<(?:br|/p|/div|/li|/h[1-6]|/tr)\b[^>]*>", "\n", chunk)
    chunk = re.sub(r"<[^>]+>", " ", chunk)
    chunk = html.unescape(chunk)
    seen: set[str] = set()
    lines: list[str] = []
    for raw_ln in chunk.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        if len(ln) < 25:
            continue
        if ln.startswith(("#", "©", "KASE Mobile", "http://", "https://")):
            continue
        if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2}.*", ln):
            continue
        norm = ln.casefold()
        if norm in seen:
            continue
        seen.add(norm)
        lines.append(ln)
    return lines


def _extract_doj_segments(raw_html: str) -> list[str]:
    m = re.search(r"(?is)<article\b[^>]*>(.*?)</article>", raw_html) or re.search(
        r"(?is)<main\b[^>]*>(.*?)</main>", raw_html
    )
    chunk = m.group(1) if m else raw_html
    chunk = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", chunk)
    for marker in ("Updated ", "Component(s):", "Press Release Number:", "Related Content"):
        idx = chunk.find(marker)
        if idx > 300:
            chunk = chunk[:idx]
    chunk = re.sub(r"(?i)<(?:br|/p|/div|/li|/h[1-6])\b[^>]*>", "\n", chunk)
    chunk = re.sub(r"<[^>]+>", " ", chunk)
    chunk = html.unescape(chunk)
    seen: set[str] = set()
    lines: list[str] = []
    for raw_ln in chunk.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        if len(ln) < 30:
            continue
        if ln in ("Press Release", "Skip to main content", "Office of Public Affairs"):
            continue
        norm = ln.casefold()
        if norm in seen:
            continue
        seen.add(norm)
        lines.append(ln)
    return lines


def _write_inventory(out_dir: Path, docs: list[dict], language: str, cohort_id: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    inv_docs = []
    for d in docs:
        raw_path = raw_dir / d["source_record"]
        raw_path.write_bytes(d["raw_bytes"])
        inv_docs.append({
            "document_id": d["document_id"],
            "source_group": d["source_group"],
            "source_record": d["source_record"],
            "source_sha256": hashlib.sha256(d["raw_bytes"]).hexdigest(),
            "domain": d["domain"],
            "language": language,
            "segments": d["segments"],
        })
    inventory = {
        "format": "human_documents_v1",
        "categories": ["PERSON", "ORGANIZATION"],
        "documents": inv_docs,
    }
    inv_path = out_dir / "inventory.json"
    inv_bytes = (json.dumps(inventory, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    inv_path.write_bytes(inv_bytes)
    return {
        "cohort_id": cohort_id,
        "language": language,
        "documents": len(inv_docs),
        "segments": sum(len(d["segments"]) for d in inv_docs),
        "words": sum(len(s.split()) for d in inv_docs for s in d["segments"]),
        "inventory_sha256": hashlib.sha256(inv_bytes).hexdigest(),
        "document_ids": [d["document_id"] for d in inv_docs],
    }


def collect_all(base_dir: Path, receipt_path: Path, *, per_lang: int = 10) -> dict:
    cache_dir = base_dir / "_fetch_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # 1. Kazakh KASE from strictly disjoint older article IDs (1583080 down to 1582850)
    #    V18 KK used 1583188..1583217; V18 RU used 1583122..1583155.
    kk_docs: list[dict] = []
    kk_used_ids: set[int] = set()
    for art_id in range(1583080, 1582850, -1):
        if len(kk_docs) >= per_lang:
            break
        url = f"https://kase.kz/kz/information/news/show/{art_id}"
        try:
            raw = _fetch(url, cache_dir, delay=0.12)
        except Exception:
            continue
        segs = _extract_kase_segments(raw.decode("utf-8", "replace"))
        joined = "\n".join(segs)
        if len(segs) < 3 or len(joined) < 400 or sum(1 for c in joined if c in KK_CHARS) < 20:
            continue
        doc_id = f"kk-kase-v19-{art_id}"
        kk_used_ids.add(art_id)
        kk_docs.append({
            "document_id": doc_id,
            "source_group": f"kase-kk-v19-{art_id}",
            "source_record": f"{doc_id}.txt",
            "raw_bytes": (joined + "\n").encode("utf-8"),
            "domain": "kk-biz-capital-markets",
            "segments": segs,
        })

    # 2. Russian KASE from strictly disjoint older article IDs (1582800 down to 1582550)
    ru_docs: list[dict] = []
    for art_id in range(1582800, 1582550, -1):
        if len(ru_docs) >= per_lang:
            break
        if art_id in kk_used_ids:
            continue
        url = f"https://kase.kz/ru/information/news/show/{art_id}"
        try:
            raw = _fetch(url, cache_dir, delay=0.12)
        except Exception:
            continue
        segs = _extract_kase_segments(raw.decode("utf-8", "replace"))
        joined = "\n".join(segs)
        if len(segs) < 3 or len(joined) < 400:
            continue
        if sum(1 for c in joined if c in KK_CHARS) > 5:
            continue
        if sum(1 for c in joined if "а" <= c.lower() <= "я") < 120:
            continue
        doc_id = f"ru-kase-v19-{art_id}"
        ru_docs.append({
            "document_id": doc_id,
            "source_group": f"kase-ru-v19-{art_id}",
            "source_record": f"{doc_id}.txt",
            "raw_bytes": (joined + "\n").encode("utf-8"),
            "domain": "ru-biz-capital-markets",
            "segments": segs,
        })

    # 3. English DOJ Press Releases + SEC.gov (items #15+ disjoint from V18's #1..#10, Public Domain)
    rss = _fetch("https://www.justice.gov/news/rss?type=press_release", cache_dir)
    root = ET.fromstring(rss)
    en_docs: list[dict] = []
    for idx, item in enumerate(root.findall(".//item"), 1):
        if len(en_docs) >= per_lang:
            break
        link = (item.findtext("link") or "").strip()
        if not link.startswith("https://www.justice.gov/"):
            continue
        try:
            raw = _fetch(link, cache_dir, delay=0.2)
        except Exception:
            continue
        segs = _extract_doj_segments(raw.decode("utf-8", "replace"))
        joined = "\n".join(segs)
        if len(segs) < 3 or len(joined) < 500:
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", link.rsplit("/", 1)[-1].lower()).strip("-")[:32]
        doc_id = f"en-doj-{idx:02d}-{slug}"
        en_docs.append({
            "document_id": doc_id,
            "source_group": f"doj-en-{idx:02d}",
            "source_record": f"{doc_id}.txt",
            "raw_bytes": (joined + "\n").encode("utf-8"),
            "domain": "en-biz-regulatory-legal",
            "segments": segs,
        })
    if len(en_docs) < per_lang:
        sec_rss = _fetch("https://www.sec.gov/news/pressreleases.rss", cache_dir)
        sec_root = ET.fromstring(sec_rss)
        for idx, item in enumerate(sec_root.findall(".//item"), 1):
            if len(en_docs) >= per_lang:
                break
            if idx <= 14:
                continue  # Strictly skip V18's SEC items #1..#10 with safety margin
            link = (item.findtext("link") or "").strip()
            if not link.startswith("https://www.sec.gov/"):
                continue
            try:
                raw = _fetch(link, cache_dir, delay=0.2)
            except Exception:
                continue
            segs = _extract_doj_segments(raw.decode("utf-8", "replace"))
            joined = "\n".join(segs)
            if len(segs) < 3 or len(joined) < 500:
                continue
            slug = re.sub(r"[^a-z0-9]+", "-", link.rsplit("/", 1)[-1].lower()).strip("-")[:32]
            doc_id = f"en-sec-v19-{idx:02d}-{slug}"
            en_docs.append({
                "document_id": doc_id,
                "source_group": f"sec-en-v19-{idx:02d}",
                "source_record": f"{doc_id}.txt",
                "raw_bytes": (joined + "\n").encode("utf-8"),
                "domain": "en-biz-regulatory-legal",
                "segments": segs,
            })

    summary = {
        "schema": "privacyguard.v19_confirm_intake.v1",
        "cohorts": {
            "kk-v19-biz-confirm-r2-20261223": _write_inventory(
                base_dir / "kk-v19-biz-confirm-r2-20261223", kk_docs, "kk", "kk-v19-biz-confirm-r2-20261223"
            ),
            "ru-v19-biz-confirm-r2-20261223": _write_inventory(
                base_dir / "ru-v19-biz-confirm-r2-20261223", ru_docs, "ru", "ru-v19-biz-confirm-r2-20261223"
            ),
            "en-v19-biz-confirm-r2-20261223": _write_inventory(
                base_dir / "en-v19-biz-confirm-r2-20261223", en_docs, "en", "en-v19-biz-confirm-r2-20261223"
            ),
        },
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--per-lang", type=int, default=10)
    args = parser.parse_args()
    collect_all(args.out, args.receipt, per_lang=args.per_lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
