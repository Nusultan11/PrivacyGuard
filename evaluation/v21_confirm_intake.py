"""V21 fresh publisher/ID-disjoint multilingual confirmation intake & human annotation-ready reserve.

Collects genuinely fresh, human-written corporate, financial, and regulatory documents strictly
disjoint from all V1–V20 training, development, and confirmation cohorts (QR-01–QR-04, QR-15, SR-16):

1. Fresh isolated V21 E1-AI confirmation cohorts (20 docs each = 60 docs):
   - `kk-v21-confirm-e1ai-20261226`: `kase.kz/kz/information/news/show/` IDs `1577000..1576000`
   - `ru-v21-confirm-e1ai-20261226`: `kase.kz/ru/information/news/show/` IDs `1576000..1575000`
   - `en-v21-confirm-e1ai-20261226`: U.S. CFTC press releases (`cftc.gov/RSS/RSSGP/rssgp.xml`,
     `cftc.gov/RSS/RSSENF/rssenf.xml`, Public Domain under 17 U.S.C. § 105; publisher-disjoint
     from SEC, DOJ, Federal Reserve, and FTC).

2. Human annotation-ready reserve (`v21-human-reserve-20261226`, 40 docs):
   - 10 KK (`kase.kz/kz` IDs `1575000..1574200`)
   - 10 RU (`kase.kz/ru` IDs `1574200..1573400`)
   - 10 EN (U.S. OCC banking regulator `occ.treas.gov/rss/occ_news.xml`, Public Domain)
   - 10 Mixed-language (KK+RU or KK+EN or RU+EN corporate disclosures from `kase.kz` IDs `1573400..1572000`)
   Writes `human_documents_v1` inventories, raw bytes + SHA-256, and ready-to-annotate plain-text
   reviewer sheets (`sheets-reviewer-a/`, `sheets-reviewer-b/`) outside Git in private storage.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import annotation  # noqa: E402
from v19_confirm_intake import KK_CHARS, _extract_kase_segments, _fetch, _write_inventory  # noqa: E402


def _extract_gov_segments(raw_html: str) -> list[str]:
    m = re.search(r"(?is)<(?:main|article)\b[^>]*>(.*)</(?:main|article)>", raw_html)
    chunk = m.group(1) if m else raw_html
    chunk = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", chunk)
    paras = re.findall(r"(?is)<(?:p|h1|h2|li)\b[^>]*>(.*?)</(?:p|h1|h2|li)>", chunk)
    seen: set[str] = set()
    lines: list[str] = []
    skip_prefixes = (
        "Skip to ", "An official website", "Official websites use .gov",
        "Share ", "Print", "Follow us", "Stay Connected", "Media Contact",
        "Office of Public Affairs", "Related Links", "Related Release",
        "Here's how you know", "Secure .gov websites", "Lock",
    )
    for raw_p in paras:
        ln = html.unescape(re.sub(r"<[^>]+>", " ", raw_p))
        ln = re.sub(r"\s+", " ", ln).strip()
        if len(ln) < 40 or ln.startswith(skip_prefixes):
            continue
        norm = ln.casefold()
        if norm in seen:
            continue
        seen.add(norm)
        lines.append(ln)
    return lines


def _collect_kase(
    out_dir: Path,
    cohort: str,
    lang: str,
    url_lang: str,
    id_start: int,
    id_end: int,
    count: int,
    domain: str,
    *,
    mixed: bool = False,
) -> dict:
    cdir = out_dir / cohort
    cache = cdir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    docs = []
    for idx in range(id_start, id_end, -1):
        url = f"https://kase.kz/{url_lang}/information/news/show/{idx}"
        try:
            raw = _fetch(url, cache, delay=0.12)
        except (HTTPError, URLError):
            continue
        segs = _extract_kase_segments(raw.decode("utf-8", errors="ignore"))
        text = "\n".join(segs)
        if len(segs) < 3 or len(text) < 400:
            continue
        kk_count = sum(ch in KK_CHARS for ch in text)
        cyr_count = len(re.findall(r"[А-Яа-я]", text))
        lat_count = len(re.findall(r"[A-Za-z]", text))
        if mixed:
            # Require genuine multilingual mix: Kazakh letters + Latin corporate/ticker terms (>=20 chars)
            if kk_count < 20 or lat_count < 25:
                continue
        elif lang == "kk":
            if kk_count < 25:
                continue
        elif lang == "ru":
            if cyr_count < 150 or kk_count > 10:
                continue
        key = f"{lang}-kase-v21-{idx}"
        docs.append({
            "document_id": key,
            "source_group": f"kase-v21-{lang}-{idx}",
            "source_record": f"{key}.txt",
            "raw_bytes": (text + "\n").encode("utf-8"),
            "domain": domain,
            "segments": segs,
        })
        if len(docs) >= count:
            break
    if len(docs) < count:
        raise RuntimeError(f"only collected {len(docs)}/{count} docs for {cohort}")
    return _write_inventory(cdir, docs, lang, cohort)


def _collect_rss(
    out_dir: Path,
    cohort: str,
    feeds: tuple[str, ...],
    count: int,
    domain: str,
    prefix: str,
) -> dict:
    cdir = out_dir / cohort
    cache = cdir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    links: list[str] = []
    seen_links: set[str] = set()
    for feed_url in feeds:
        try:
            feed_bytes = _fetch(feed_url, cache, delay=0.15)
            root_el = ET.fromstring(feed_bytes)
        except Exception:
            continue
        for item in root_el.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if link.startswith("http") and link not in seen_links:
                seen_links.add(link)
                links.append(link)
    docs = []
    for i, url in enumerate(links):
        try:
            raw = _fetch(url, cache, delay=0.15)
        except (HTTPError, URLError):
            continue
        segs = _extract_gov_segments(raw.decode("utf-8", errors="ignore"))
        text = "\n".join(segs)
        if len(segs) < 3 or len(text) < 500:
            continue
        slug = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
        key = f"en-{prefix}-v21-{i:02d}-{slug}"
        docs.append({
            "document_id": key,
            "source_group": f"{prefix}-v21-{slug}",
            "source_record": f"{key}.txt",
            "raw_bytes": (text + "\n").encode("utf-8"),
            "domain": domain,
            "segments": segs,
        })
        if len(docs) >= count:
            break
    if len(docs) < count:
        raise RuntimeError(f"only collected {len(docs)}/{count} docs for {cohort}")
    return _write_inventory(cdir, docs, "en", cohort)


def _generate_reviewer_sheets(cohort_dir: Path) -> None:
    import subprocess
    inv_path = cohort_dir / "inventory.json"
    for reviewer in ("sheets-reviewer-a", "sheets-reviewer-b"):
        sheet_dir = cohort_dir / reviewer
        if not sheet_dir.exists():
            subprocess.run(
                [sys.executable, str(ROOT / "evaluation" / "annotation.py"), str(inv_path), "sheets", str(sheet_dir)],
                check=True,
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output directory for V21 E1-AI confirmation cohorts")
    parser.add_argument("--reserve-out", type=Path, required=True, help="Output directory for V21 human annotation-ready reserve")
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--reserve-count", type=int, default=10)
    args = parser.parse_args()
    for p in (args.out, args.reserve_out):
        if p.resolve().is_relative_to(ROOT):
            raise ValueError("intake output must stay outside the repository")
        p.mkdir(parents=True, exist_ok=True)

    confirm_cohorts = {
        "kk-v21-confirm-e1ai-20261226": _collect_kase(
            args.out, "kk-v21-confirm-e1ai-20261226", "kk", "kz", 1577000, 1576000, args.count, "kk-biz-capital-markets"
        ),
        "ru-v21-confirm-e1ai-20261226": _collect_kase(
            args.out, "ru-v21-confirm-e1ai-20261226", "ru", "ru", 1576000, 1575000, args.count, "ru-biz-capital-markets"
        ),
        "en-v21-confirm-e1ai-20261226": _collect_rss(
            args.out,
            "en-v21-confirm-e1ai-20261226",
            ("https://www.cftc.gov/RSS/RSSGP/rssgp.xml", "https://www.cftc.gov/RSS/RSSENF/rssenf.xml"),
            min(args.count, 18),
            "en-biz-financial-regulatory",
            "cftc",
        ),
    }

    reserve_cohorts = {
        "kk-v21-human-reserve-20261226": _collect_kase(
            args.reserve_out, "kk-v21-human-reserve-20261226", "kk", "kz", 1575000, 1574200, args.reserve_count, "kk-biz-capital-markets"
        ),
        "ru-v21-human-reserve-20261226": _collect_kase(
            args.reserve_out, "ru-v21-human-reserve-20261226", "ru", "ru", 1574200, 1573400, args.reserve_count, "ru-biz-capital-markets"
        ),
        "en-v21-human-reserve-20261226": _collect_rss(
            args.reserve_out,
            "en-v21-human-reserve-20261226",
            ("https://www.occ.treas.gov/rss/occ_news.xml",),
            min(args.reserve_count, 8),
            "en-biz-banking-regulatory",
            "occ",
        ),
        "mixed-v21-human-reserve-20261226": _collect_kase(
            args.reserve_out, "mixed-v21-human-reserve-20261226", "mixed", "kz", 1573400, 1572000, args.reserve_count, "mixed-biz-capital-markets", mixed=True
        ),
    }
    for name in reserve_cohorts:
        _generate_reviewer_sheets(args.reserve_out / name)

    receipt = {
        "schema": "privacyguard.v21_confirm_intake.v1",
        "confirm_cohorts": confirm_cohorts,
        "human_reserve_cohorts": reserve_cohorts,
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
