"""V20 fresh publisher/ID-disjoint multilingual confirmation intake (KK, RU, EN; QR-01–QR-04, QR-15, SR-16).

Collects genuinely fresh, human-written corporate, financial, and regulatory documents strictly
disjoint from all V1–V19s training, development, and confirmation cohorts:

- Kazakh (`kk-v20-confirm-e1ai-20261225`): `kase.kz/kz/information/news/show/` IDs `1580000..1579000`
  (strictly disjoint from V18 `1583188..1583217`, V19 `<1583050`, V19s `1582800..1582500`).
- Russian (`ru-v20-confirm-e1ai-20261225`): `kase.kz/ru/information/news/show/` IDs `1578000..1577000`
  (strictly disjoint from V18 `1583122..1583155`, V19 `1582900..1582050`, V19s `1582050..1581750`, and V20 KK).
- English (`en-v20-confirm-e1ai-20261225`): U.S. Federal Trade Commission (`ftc.gov/feeds/press-release.xml`,
  Public Domain under 17 U.S.C. § 105; publisher-disjoint from SEC, DOJ, and Federal Reserve).

Raw HTML/text and inventories stay in private persistent storage (`SR-15`, `SR-16`).
Only aggregate receipts enter Git (`QR-04`).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import annotation  # noqa: E402
from v19_confirm_intake import KK_CHARS, _extract_kase_segments, _fetch, _write_inventory  # noqa: E402


def _extract_ftc_segments(raw_html: str) -> list[str]:
    m = re.search(r"(?is)<main\b[^>]*>(.*)</main>", raw_html)
    chunk = m.group(1) if m else raw_html
    chunk = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", chunk)
    paras = re.findall(r"(?is)<(?:p|h1)\b[^>]*>(.*?)</(?:p|h1)>", chunk)
    seen: set[str] = set()
    lines: list[str] = []
    for raw_p in paras:
        ln = html.unescape(re.sub(r"<[^>]+>", " ", raw_p))
        ln = re.sub(r"\s+", " ", ln).strip()
        if len(ln) < 35:
            continue
        if ln.startswith(("Skip to ", "An official website", "Official websites use .gov", "Share ", "Print",
                          "The Federal Trade Commission works to promote competition", "Media Contact",
                          "Office of Public Affairs")):
            continue
        norm = ln.casefold()
        if norm in seen:
            continue
        seen.add(norm)
        lines.append(ln)
    return lines


def collect_kk(out_root: Path, count: int = 20) -> dict:
    cohort = "kk-v20-confirm-e1ai-20261225"
    cdir = out_root / cohort
    cache = cdir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    docs = []
    for idx in range(1580000, 1579000, -1):
        url = f"https://kase.kz/kz/information/news/show/{idx}"
        try:
            raw = _fetch(url, cache, delay=0.15)
        except (HTTPError, URLError):
            continue
        segs = _extract_kase_segments(raw.decode("utf-8", errors="ignore"))
        text = "\n".join(segs)
        if len(segs) < 3 or len(text) < 400 or sum(ch in KK_CHARS for ch in text) < 25:
            continue
        key = f"kk-kase-v20-{idx}"
        docs.append({
            "document_id": key,
            "source_group": f"kase-v20-kk-{idx}",
            "source_record": f"{key}.txt",
            "raw_bytes": (text + "\n").encode("utf-8"),
            "domain": "kk-biz-capital-markets",
            "segments": segs,
        })
        if len(docs) >= count:
            break
    if len(docs) < count:
        raise RuntimeError(f"only collected {len(docs)}/{count} KK docs")
    return _write_inventory(cdir, docs, "kk", cohort)


def collect_ru(out_root: Path, count: int = 20) -> dict:
    cohort = "ru-v20-confirm-e1ai-20261225"
    cdir = out_root / cohort
    cache = cdir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    docs = []
    for idx in range(1578000, 1577000, -1):
        url = f"https://kase.kz/ru/information/news/show/{idx}"
        try:
            raw = _fetch(url, cache, delay=0.15)
        except (HTTPError, URLError):
            continue
        segs = _extract_kase_segments(raw.decode("utf-8", errors="ignore"))
        text = "\n".join(segs)
        if len(segs) < 3 or len(text) < 400 or len(re.findall(r"[А-Яа-я]", text)) < 150:
            continue
        if sum(ch in KK_CHARS for ch in text) > 10:
            continue
        key = f"ru-kase-v20-{idx}"
        docs.append({
            "document_id": key,
            "source_group": f"kase-v20-ru-{idx}",
            "source_record": f"{key}.txt",
            "raw_bytes": (text + "\n").encode("utf-8"),
            "domain": "ru-biz-capital-markets",
            "segments": segs,
        })
        if len(docs) >= count:
            break
    if len(docs) < count:
        raise RuntimeError(f"only collected {len(docs)}/{count} RU docs")
    return _write_inventory(cdir, docs, "ru", cohort)


def collect_en(out_root: Path, count: int = 20) -> dict:
    cohort = "en-v20-confirm-e1ai-20261225"
    cdir = out_root / cohort
    cache = cdir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    links: list[str] = []
    seen_links: set[str] = set()
    for feed_url in (
        "https://www.ftc.gov/feeds/press-release.xml",
        "https://www.ftc.gov/feeds/press-release-competition.xml",
        "https://www.ftc.gov/feeds/press-release-consumer-protection.xml",
    ):
        try:
            feed_bytes = _fetch(feed_url, cache, delay=0.15)
            root_el = ET.fromstring(feed_bytes)
        except Exception:
            continue
        for item in root_el.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if link.startswith("https://www.ftc.gov/news-events/news/press-releases/") and link not in seen_links:
                seen_links.add(link)
                links.append(link)
    docs = []
    for i, url in enumerate(links):
        try:
            raw = _fetch(url, cache, delay=0.15)
        except (HTTPError, URLError):
            continue
        segs = _extract_ftc_segments(raw.decode("utf-8", errors="ignore"))
        text = "\n".join(segs)
        if len(segs) < 3 or len(text) < 600:
            continue
        slug = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
        key = f"en-ftc-v20-{i:02d}-{slug}"
        docs.append({
            "document_id": key,
            "source_group": f"ftc-v20-{slug}",
            "source_record": f"{key}.txt",
            "raw_bytes": (text + "\n").encode("utf-8"),
            "domain": "en-biz-regulatory",
            "segments": segs,
        })
        if len(docs) >= count:
            break
    if len(docs) < count:
        raise RuntimeError(f"only collected {len(docs)}/{count} EN docs")
    return _write_inventory(cdir, docs, "en", cohort)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(ROOT):
        raise ValueError("intake output must stay outside the repository")
    args.out.mkdir(parents=True, exist_ok=True)
    cohorts = {
        "kk-v20-confirm-e1ai-20261225": collect_kk(args.out, args.count),
        "ru-v20-confirm-e1ai-20261225": collect_ru(args.out, args.count),
        "en-v20-confirm-e1ai-20261225": collect_en(args.out, args.count),
    }
    receipt = {"schema": "privacyguard.v20_confirm_intake.v1", "cohorts": cohorts}
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
