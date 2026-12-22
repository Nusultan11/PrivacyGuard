"""V15 Kazakh organization multi-source domain-expansion intake (QR-01–QR-04, SR-16).

Resolves the V14 domain imbalance (where 57/59 annotated documents were Kazakh Wikipedia and
360/444 fresh Adilet acts collided on statutory law citations with protected Adilet cohorts)
by collecting genuinely new, rights-cleared, original human-written Kazakh administrative,
business, financial, judicial, audit, and industrial documents from four independent official
source families beyond Wikipedia and Adilet:

- `pm-decisions` (`primeminister.kz/kz/decisions`): Official Resolutions of the Government of
  the Republic of Kazakhstan (excluded from copyright under Art. 8(1), Law of the Republic of
  Kazakhstan on Copyright and Related Rights).
- `pm-news` (`primeminister.kz/kz/news`): Official Government of RK economic, industrial,
  investment, and institutional communications (Art. 8(1)/(3)).
- `nationalbank` (`nationalbank.kz/kz/news/...`): Official National Bank of the Republic of
  Kazakhstan banking, monetary policy, financial stability, and regulatory communications
  (Art. 8(1)/(3)).
- `govkz-disjoint` (`gov.kz` RSS feeds): Official Kazakh communications from state bodies
  strictly disjoint from all protected/development/confirmation/reserve `gov.kz` publishers
  (Constitutional Court `ksrk`, Supreme Audit Chamber `esep`, Financial Monitoring Agency
  `afm`, Ministry of Industry & Construction `mps`, General Prosecutor's Office `prokuror`,
  Anti-Corruption Agency `anticorruption`, Ministry of Culture & Information `mam`, and
  disjoint regional akimats `akimvko`, `bko`, `ontustik`, `aqmola`; Art. 8(1)/(3)).

Every document is verified as Kazakh from its own text, screened for private-subject acts,
and scanned against every registered Kazakh dataset (all roles, including `kk-v14-train-ai`,
the V11 reserve `kk-confirm-news-r2-20261221`, and withdrawn releases) via
`contamination-scan.v3` + `LongContainment` + `RegisteredContext`. Any document or publisher
group sharing rare context or publisher identity with any protected/development/confirmation
release is strictly dropped. Surviving documents enter `training` only.

Raw pages and pooled texts remain in private storage outside Git; committed receipts carry
aggregate counts and SHA-256 hashes only (QR-04).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import kk_fresh_intake as base  # noqa: E402
import provenance  # noqa: E402

INTAKE = "kk-v15-intake.v1"
USER_AGENT = "PrivacyGuard-research/1.0 (https://github.com/Nusultan11/PrivacyGuard; offline NER research)"

# Disjoint gov.kz agencies (verified absent from kk-fresh-*, kk-confirm-news-r2-20261218,
# and kk-confirm-news-r2-20261221 V11 reserve).
DISJOINT_GOVKZ_ENTITIES = (
    ("ksrk", "kk-judicial-constitutional"),
    ("prokuror", "kk-judicial-constitutional"),
    ("esep", "kk-audit-compliance"),
    ("afm", "kk-audit-compliance"),
    ("anticorruption", "kk-audit-compliance"),
    ("mps", "kk-industry-admin"),
    ("mam", "kk-industry-admin"),
    ("akimvko", "kk-industry-admin"),
    ("bko", "kk-industry-admin"),
    ("ontustik", "kk-industry-admin"),
    ("aqmola", "kk-industry-admin"),
)

NATIONALBANK_SECTIONS = (
    "informacionnye-soobshcheniya",
    "press-relizy",
    "kommentarii",
    "resheniya-po-bazovoy-stavke",
    "novosti-platezhnyh-sistem",
)

# Common boilerplate / site-chrome lines to drop during HTML extraction
_CHROME_RE = re.compile(
    r"^(?:Бөлісу|Поделиться|Басты бет|Главная|Барлық жаңалықтар|Оқылым|"
    r"Қазақша|Русский|English|ҚР Премьер-Министрінің|ҚР Ұлттық Банкі|"
    r"Тегтер:|Дереккөз:|Источник:|©|Барлық құқықтар қорғалған|"
    r"Telegram|Facebook|Instagram|YouTube|WhatsApp)",
    re.IGNORECASE,
)


def _extract_paragraphs(fragment: str) -> list[str]:
    fragment = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form|button)\b.*?</\1>", " ", fragment)
    ps = re.findall(r"<(?:p|li|h2|h3|blockquote)[^>]*>(.*?)</(?:p|li|h2|h3|blockquote)>", fragment, re.S | re.I)
    out: list[str] = []
    seen: set[str] = set()
    for raw in ps:
        txt = base._clean(re.sub(r"<[^>]+>", " ", raw))
        if len(txt) < 25 or not any(ch.isalpha() for ch in txt):
            continue
        if _CHROME_RE.search(txt):
            continue
        if txt in seen:
            continue
        seen.add(txt)
        out.append(txt)
    return out


def _extract_h1(page: str) -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
    if not m:
        m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    if not m:
        return ""
    return base._clean(re.sub(r"<[^>]+>", " ", m.group(1)))


def collect_primeminister(store: Path, kind: str, pages: int = 8, max_docs: int = 90) -> dict:
    """Collect official Government Resolutions (`decisions`) or Government Reports (`news`) from primeminister.kz."""
    assert kind in ("decisions", "news")
    base.USER_AGENT = USER_AGENT
    fetcher = base.Fetcher(store, delay=0.5)
    stats = Counter()
    links: list[str] = []
    seen_links: set[str] = set()
    pat = re.compile(rf'href="(/kz/{kind}/[^"?#]+)"')
    for page in range(1, pages + 1):
        url = f"https://primeminister.kz/kz/{kind}" if page == 1 else f"https://primeminister.kz/kz/{kind}?page={page}"
        try:
            body = fetcher.get(url).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            stats["list_failed"] += 1
            break
        found_here = 0
        for href in pat.findall(body):
            if href not in seen_links:
                seen_links.add(href)
                links.append(href)
                found_here += 1
        if found_here == 0:
            break
    stats["listed"] = len(links)
    ordered = sorted(links, key=lambda u: hashlib.sha256(f"{INTAKE}:pm:{kind}:{u}".encode()).hexdigest())
    documents = []
    domain = "kk-gov-resolutions" if kind == "decisions" else "kk-gov-economic"
    for href in ordered:
        if len(documents) >= max_docs:
            break
        slug = re.sub(r"[^a-z0-9]+", "-", href.rsplit("/", 1)[-1].lower()).strip("-")[:48]
        hid = hashlib.sha256(href.encode()).hexdigest()[:10]
        record = f"pm-{kind}-{hid}.html"
        url = f"https://primeminister.kz{href}"
        try:
            data = fetcher.get(url, record)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        title = _extract_h1(page)
        # Scope to articles__container when present
        m_art = re.search(r'<div[^>]*class="[^"]*articles__container[^"]*"[^>]*>(.*?)</div>\s*</div>', page, re.S)
        body_html = m_art.group(1) if m_art else page
        paras = _extract_paragraphs(body_html)
        if not paras:
            paras = _extract_paragraphs(page)
        segs = ([title] if title and title not in paras else []) + paras
        if sum(len(s) for s in segs) < 350 or len(segs) < 3:
            stats["too_short"] += 1
            continue
        documents.append({
            "source": f"pm-{kind}",
            "document_id": f"kk15-pm-{kind[:3]}-{hid}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": url,
            "publisher": f"primeminister:{kind}",
            "domain": domain,
            "title": title or slug,
            "segments": segs,
        })
        if len(documents) % 25 == 0:
            print(f"pm-{kind}: {len(documents)}/{max_docs}", flush=True)
    out_name = f"collected-pm-{kind}.jsonl"
    base._write_jsonl(store / out_name, documents)
    stats["collected"] = len(documents)
    return dict(stats)


def collect_nationalbank(store: Path, pages: int = 6, max_docs: int = 100) -> dict:
    """Collect official Kazakh banking/financial communications from nationalbank.kz."""
    base.USER_AGENT = USER_AGENT
    fetcher = base.Fetcher(store, delay=0.5)
    stats = Counter()
    links: list[str] = []
    seen_links: set[str] = set()
    for sec in NATIONALBANK_SECTIONS:
        for page in range(1, pages + 1):
            url = (f"https://www.nationalbank.kz/kz/news/{sec}"
                   if page == 1 else f"https://www.nationalbank.kz/kz/news/{sec}?page={page}")
            try:
                body = fetcher.get(url).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                stats["list_failed"] += 1
                break
            pat = re.compile(rf'href="((?:https?://(?:www\.)?nationalbank\.kz)?/kz/news/{re.escape(sec)}/\d+)"')
            found_here = 0
            for href in pat.findall(body):
                full = href if href.startswith("http") else f"https://www.nationalbank.kz{href}"
                if full not in seen_links:
                    seen_links.add(full)
                    links.append(full)
                    found_here += 1
            if found_here == 0:
                break
    stats["listed"] = len(links)
    ordered = sorted(links, key=lambda u: hashlib.sha256(f"{INTAKE}:nb:{u}".encode()).hexdigest())
    documents = []
    for url in ordered:
        if len(documents) >= max_docs:
            break
        item_id = url.rstrip("/").rsplit("/", 1)[-1]
        record = f"nb-{item_id}.html"
        try:
            data = fetcher.get(url, record)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        # Title is often in post__title or h2 or <title>
        m_t = re.search(r'<[^>]*class="[^"]*post__title[^"]*"[^>]*>(.*?)</[^>]+>', page, re.S | re.I)
        title = base._clean(re.sub(r"<[^>]+>", " ", m_t.group(1))) if m_t else _extract_h1(page)
        title = re.sub(r"\s*\|\s*Қазақстан\s+Ұлттық\s+Банкі.*$", "", title, flags=re.I).strip()
        m_body = re.search(r'<div[^>]*class="[^"]*post__content-text[^"]*"[^>]*>(.*?)</div>', page, re.S)
        paras = _extract_paragraphs(m_body.group(1)) if m_body else _extract_paragraphs(page)
        if not paras:
            paras = _extract_paragraphs(page)
        segs = ([title] if title and title not in paras else []) + paras
        if sum(len(s) for s in segs) < 300 or len(segs) < 2:
            stats["too_short"] += 1
            continue
        documents.append({
            "source": "nationalbank",
            "document_id": f"kk15-nb-{item_id}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": url,
            "publisher": "nationalbank:kk",
            "domain": "kk-finance-banking",
            "title": title or item_id,
            "segments": segs,
        })
        if len(documents) % 25 == 0:
            print(f"nationalbank: {len(documents)}/{max_docs}", flush=True)
    base._write_jsonl(store / "collected-nationalbank.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


def collect_govkz_disjoint(store: Path, max_per_entity: int = 25) -> dict:
    """Collect Kazakh official communications from disjoint gov.kz agencies (not in any protected cohort)."""
    base.USER_AGENT = USER_AGENT
    fetcher = base.Fetcher(store, delay=0.5)
    stats = Counter()
    documents = []
    for entity, domain in DISJOINT_GOVKZ_ENTITIES:
        url = base.GOVKZ_RSS.format(entity=entity)
        record = f"govkz-rss-{entity}.xml"
        try:
            data = fetcher.get(url, record)
        except Exception:  # noqa: BLE001
            stats["rss_failed"] += 1
            continue
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            stats["rss_parse_failed"] += 1
            continue
        items = root.findall(".//item")
        kept_ent = 0
        for item in items:
            if kept_ent >= max_per_entity:
                break
            title = base._clean(item.findtext("title") or "")
            link = (item.findtext("link") or "").strip()
            desc = item.findtext("description") or ""
            # Also check content:encoded if present
            content = ""
            for child in item:
                if child.tag.endswith("encoded") and child.text:
                    content = child.text
                    break
            raw_html = content if len(content) > len(desc) else desc
            paras = base._html_paragraphs(raw_html)
            segs = ([title] if title and title not in paras else []) + paras
            if sum(len(s) for s in segs) < 300 or len(segs) < 2:
                stats["too_short"] += 1
                continue
            item_bytes = json.dumps({"link": link, "title": title, "raw": raw_html}, ensure_ascii=False).encode("utf-8")
            hid = hashlib.sha256((link or title).encode("utf-8")).hexdigest()[:12]
            item_rec = f"govkz-{entity}-{hid}.json"
            item_path = store / "raw" / item_rec
            if not item_path.is_file():
                item_path.write_bytes(item_bytes)
            documents.append({
                "source": "govkz-disjoint",
                "document_id": f"kk15-govkz-{entity}-{hid}",
                "source_record": item_rec,
                "source_sha256": base._sha(item_bytes),
                "url": link or url,
                "publisher": f"govkz:{entity}",
                "entity": entity,
                "domain": domain,
                "title": title,
                "segments": segs,
            })
            kept_ent += 1
        stats[f"entity:{entity}"] = kept_ent
        print(f"govkz-disjoint {entity} ({domain}): {kept_ent}", flush=True)
    base._write_jsonl(store / "collected-govkz-disjoint.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


def build_pool(store: Path, receipt_path: Path) -> dict:
    """Verify Kazakh text, filter private subjects, run contamination-scan.v3 + LongContainment +
    RegisteredContext, drop any doc/group touching protected/dev/confirm/reserve context or publisher."""
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    raw_docs = []
    for p in sorted(store.glob("collected-*.jsonl")):
        if p.is_file():
            raw_docs.extend(json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip())

    stats: dict[str, Counter] = defaultdict(Counter)
    filtered = []
    seen_sha: set[str] = set()
    for doc in raw_docs:
        src = doc["source"]
        stats[src]["collected"] += 1
        if doc["source_sha256"] in seen_sha:
            stats[src]["exact_duplicate"] += 1
            continue
        seen_sha.add(doc["source_sha256"])
        segs, chars, truncated = [], 0, False
        for seg in doc["segments"]:
            if chars + len(seg) > base.POOL_LIMIT and segs:
                truncated = True
                break
            segs.append(seg)
            chars += len(seg) + 1
        if truncated:
            stats[src]["truncated_to_limit"] += 1
        doc["segments"] = segs
        profile = base.language_profile(segs)
        doc["language_profile"] = profile
        if not base.is_kazakh(profile):
            stats[src]["not_kazakh_text"] += 1
            continue
        if base.PRIVATE_SUBJECT.search("\n".join(segs[:6])):
            stats[src]["private_subject"] += 1
            continue
        filtered.append(doc)

    decisions, scan_sources = base.leakage_scan(filtered, storage, store)
    context = base.RegisteredContext.load(storage)
    clean = []
    for doc in filtered:
        src = doc["source"]
        kind = decisions[doc["document_id"]]
        stats[src][f"scan:{kind}"] += 1
        if kind not in ("clean", "line_normalized_boilerplate", "shingle_8_boilerplate", "short_learning_text_contained"):
            continue
        rare = context.shared_rare_by_role(doc["segments"])
        if rare.get("protected"):
            stats[src]["registered_rare_context_protected"] += 1
            continue
        if rare.get("training"):
            stats[src]["registered_rare_context_training_only"] += 1
            doc["learned_context"] = True
        clean.append(doc)

    groups = base.independence_groups(clean, base.near_duplicate_groups(clean))
    members = defaultdict(list)
    for doc in clean:
        members[groups[doc["document_id"]]].append(doc)

    rows = []
    for group, docs_of_group in members.items():
        name = "kk15-g-" + hashlib.sha256(group.encode()).hexdigest()[:16]
        publishers = {p for p in (doc.get("publisher") or base.publisher_of(doc) for doc in docs_of_group) if p}
        seen_roles = set().union(*(context.publishers.get(p, set()) for p in publishers)) if publishers else set()
        if "protected" in seen_roles:
            for doc in docs_of_group:
                stats[doc["source"]]["publisher_in_protected_dropped"] += 1
            continue
        for doc in docs_of_group:
            doc["source_group"] = name
            doc["role"] = "training"
            doc["publisher"] = doc.get("publisher") or base.publisher_of(doc)
            rows.append(doc)

    rows.sort(key=lambda d: d["document_id"])
    base._write_jsonl(store / "pool-v15.jsonl", rows)
    sizes = Counter(d["source_group"] for d in rows)
    by_domain = Counter(d["domain"] for d in rows)
    by_source = Counter(d["source"] for d in rows)
    total_segments = sum(len(d["segments"]) for d in rows)
    total_words = sum(d["language_profile"]["words"] for d in rows)
    summary = {
        "intake": INTAKE,
        "sources": {k: dict(v) for k, v in stats.items()},
        "leakage_scan": {
            "scan_version": provenance.LEAKAGE_POLICY["scan_version"],
            "against": scan_sources,
        },
        "independence": {
            "rule": "training-only intake; any document or publisher group sharing rare context or publisher identity with any protected/development/confirmation/reserve dataset is strictly dropped",
            "registered_documents": context.documents,
            "registered_publishers": len(context.publishers),
        },
        "groups": len(sizes),
        "largest_group": max(sizes.values(), default=0),
        "documents": len(rows),
        "segments": total_segments,
        "words": total_words,
        "by_source": dict(sorted(by_source.items())),
        "by_domain": dict(sorted(by_domain.items())),
        "pool_sha256": base._sha((store / "pool-v15.jsonl").read_bytes()),
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {k: summary[k] for k in ("documents", "groups", "segments", "words", "by_source", "by_domain", "pool_sha256")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_all = sub.add_parser("collect-all")
    p_all.add_argument("--store", type=Path, required=True)
    p_all.add_argument("--receipt", type=Path, required=True)
    p_all.add_argument("--pm-decisions", type=int, default=80)
    p_all.add_argument("--pm-news", type=int, default=80)
    p_all.add_argument("--nb-docs", type=int, default=90)
    p_all.add_argument("--govkz-per-entity", type=int, default=20)

    p_bd = sub.add_parser("build")
    p_bd.add_argument("--store", type=Path, required=True)
    p_bd.add_argument("--receipt", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "collect-all":
        args.store.mkdir(parents=True, exist_ok=True)
        print("1. primeminister decisions...", flush=True)
        print(json.dumps(collect_primeminister(args.store, "decisions", pages=6, max_docs=args.pm_decisions), indent=2), flush=True)
        print("2. primeminister news...", flush=True)
        print(json.dumps(collect_primeminister(args.store, "news", pages=10, max_docs=args.pm_news), indent=2), flush=True)
        print("3. nationalbank...", flush=True)
        print(json.dumps(collect_nationalbank(args.store, pages=6, max_docs=args.nb_docs), indent=2), flush=True)
        print("4. govkz disjoint...", flush=True)
        print(json.dumps(collect_govkz_disjoint(args.store, max_per_entity=args.govkz_per_entity), indent=2), flush=True)
        print("5. build leakage-free pool...", flush=True)
        print(json.dumps(build_pool(args.store, args.receipt), indent=2), flush=True)
    elif args.cmd == "build":
        print(json.dumps(build_pool(args.store, args.receipt), indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
