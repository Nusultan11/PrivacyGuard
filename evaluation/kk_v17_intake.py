"""V17 fresh publisher-disjoint Kazakh business confirmation intake (QR-01–QR-04, QR-15, SR-16).

Collects authentic, human-written Kazakh business and corporate-finance documents from four
publishers strictly disjoint from ALL prior V1–V16 training, development, and confirmation cohorts:

- `kazatomprom` (`kazatomprom.kz/kz/media/news`): NAC Kazatomprom JSC corporate, financial, and
  joint-venture disclosures naming Kazakh/international partners, subsidiaries, and executives.
- `damu` (`damu.kz/kz/news/`): Damu Entrepreneurship Development Fund SME financing agreements,
  private-sector ЖШС/АҚ borrowers, and partner banks.
- `halykbank` (`halykbank.kz/kz/about/press_center`): Halyk Bank of Kazakhstan private-sector
  corporate banking, partnership, and governance announcements.
- `bcc` (`bcc.kz/kz/about/press-center/`): Bank CenterCredit private-sector corporate banking
  notices, tariff/service agreements, and business announcements.

All collected documents are scanned against every registered Kazakh dataset (`contamination-scan.v3`
+ `RegisteredContext`) before writing `inventory.json` and `raw/` to private persistent storage.
Raw pages and texts never enter Git; committed receipts carry aggregate counts and hashes only.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.parse
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import kk_fresh_intake as base  # noqa: E402
import kk_v16_intake as v16  # noqa: E402
import provenance  # noqa: E402

INTAKE = "kk-v17-biz-confirm-intake.v1"

PORTALS = (
    {
        "source": "kazatomprom",
        "publisher": "kazatomprom:media",
        "domain": "kk-biz-industrial-jv",
        "base_url": "https://www.kazatomprom.kz",
        "list_url_fn": lambda p: f"https://www.kazatomprom.kz/kz/media/news/page-{p}",
        "link_re": r'href="(/kz/media/view/[^"#?]+)"',
        "body_re": r'(?is)<div[^>]+class="[^"]*(?:news-detail|article|content-text|text-block|view-content)[^"]*"[^>]*>(.*?)</div>\s*(?:<div[^>]+class="[^"]*(?:share|tags|related|footer))',
        "pages": 3,
        "max_docs": 6,
    },
    {
        "source": "damu",
        "publisher": "damu:sme",
        "domain": "kk-biz-sme-financing",
        "base_url": "https://damu.kz",
        "list_url_fn": lambda p: f"https://damu.kz/kz/news/?PAGEN_1={p}",
        "link_re": r'href="((?:/kz)?/news/detail\.php\?ELEMENT_ID=\d+)"',
        "body_re": None,
        "pages": 2,
        "max_docs": 6,
    },
    {
        "source": "halykbank",
        "publisher": "halykbank:press",
        "domain": "kk-biz-private-banking",
        "base_url": "https://halykbank.kz",
        "list_url_fn": lambda p: f"https://halykbank.kz/kz/about/press_center?page={p}",
        "link_re": r'href="(https://halykbank\.kz/kz/about/press_center/news/\d+|/kz/about/press_center/news/\d+)"',
        "body_re": None,
        "pages": 2,
        "max_docs": 6,
    },
    {
        "source": "bcc",
        "publisher": "bcc:press",
        "domain": "kk-biz-private-banking",
        "base_url": "https://www.bcc.kz",
        "list_url_fn": lambda p: f"https://www.bcc.kz/kz/about/press-center?page={p}",
        "link_re": r'href="(/kz/about/press-center/news/[^"#?]+/)"',
        "body_re": None,
        "pages": 2,
        "max_docs": 6,
    },
)


def _ensure_kz_damu(url: str) -> str:
    if "damu.kz/news/" in url and "/kz/news/" not in url:
        return url.replace("damu.kz/news/", "damu.kz/kz/news/")
    return url


def _has_kazakh(text: str) -> bool:
    return sum(1 for c in text if c in "әғқңөұүһіӘҒҚҢӨҰҮҺІ") >= 15


def collect(out_dir: Path, receipt_path: Path, *, target_per_portal: int = 4) -> dict:
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    store = out_dir / "fetch_cache"
    store.mkdir(parents=True, exist_ok=True)

    base.USER_AGENT = v16.USER_AGENT
    fetcher = base.Fetcher(store, delay=0.3)

    candidates: list[dict] = []
    portal_stats: dict[str, dict] = {}

    for spec in PORTALS:
        src = spec["source"]
        st = Counter()
        links: list[str] = []
        seen: set[str] = set()
        pat = re.compile(spec["link_re"])
        for page in range(1, spec["pages"] + 1):
            try:
                body = fetcher.get(spec["list_url_fn"](page)).decode("utf-8", "replace")
            except Exception:
                st["list_failed"] += 1
                break
            found = 0
            for href in pat.findall(body):
                full = urllib.parse.urljoin(spec["base_url"], html.unescape(href))
                if src == "damu":
                    full = _ensure_kz_damu(full)
                if full not in seen:
                    seen.add(full)
                    links.append(full)
                    found += 1
            if found == 0:
                break
        st["listed"] = len(links)
        ordered = sorted(links, key=lambda u: hashlib.sha256(f"{INTAKE}:{src}:{u}".encode()).hexdigest())
        kept_here = 0
        for url in ordered:
            if kept_here >= target_per_portal:
                break
            hid = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
            record = f"{src}-{hid}.html"
            try:
                data = fetcher.get(url, record, retries=2)
            except Exception:
                st["fetch_failed"] += 1
                continue
            page_html = data.decode("utf-8", "replace")
            title = v16._extract_h1(page_html)
            frag = page_html
            if spec["body_re"]:
                m = re.search(spec["body_re"], page_html, re.S | re.I)
                if m:
                    frag = m.group(1)
            paras = v16._extract_paragraphs(frag)
            if len(paras) < 3:
                paras = v16._extract_paragraphs(page_html)
            # Filter out tiny nav/footer lines and keep substantial paragraphs
            paras = [p for p in paras if len(p) >= 40 and not p.startswith(("http://", "https://"))]
            segs = ([title] if title and len(title) >= 15 and title not in paras else []) + paras
            full_text = "\n".join(segs)
            if len(full_text) < 1200 or len(segs) < 4 or not _has_kazakh(full_text):
                st["too_short_or_non_kk"] += 1
                continue
            # Prefer documents with multiple paragraphs (longer business texts with repeated entities)
            raw_txt = "\n\n".join(segs).encode("utf-8")
            rec_name = f"kk17-{src}-{hid}.txt"
            (raw_dir / rec_name).write_bytes(raw_txt)
            candidates.append({
                "document_id": f"kk17-{src}-{hid}",
                "source_group": f"{spec['publisher'].replace(':', '-')}-{hid}",
                "source_record": rec_name,
                "source_sha256": hashlib.sha256(raw_txt).hexdigest(),
                "source_url": url,
                "publisher": spec["publisher"],
                "domain": spec["domain"],
                "language": "kk",
                "segments": segs,
            })
            kept_here += 1
            st["collected"] += 1
        portal_stats[src] = dict(st)

    # Scan against ALL registered Kazakh texts via contamination-scan.v3 + RegisteredContext
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    decisions, scan_sources = base.leakage_scan(candidates, storage, store)
    reg_ctx = base.RegisteredContext.load(storage)
    admitted = []
    excluded = Counter()
    for doc in candidates:
        kind = decisions[doc["document_id"]]
        if kind not in ("clean", "line_normalized_boilerplate", "shingle_8_boilerplate", "short_learning_text_contained"):
            excluded[f"scan:{kind}"] += 1
            continue
        rare = reg_ctx.shared_rare_by_role(doc["segments"])
        if rare.get("protected"):
            excluded["registered_rare_context_protected"] += 1
            continue
        if rare.get("training"):
            excluded["registered_rare_context_training"] += 1
            continue
        admitted.append(doc)

    inventory = {
        "format": "human_documents_v1",
        "categories": ["PERSON", "ORGANIZATION"],
        "documents": [
            {
                "document_id": d["document_id"],
                "source_group": d["source_group"],
                "source_record": d["source_record"],
                "source_sha256": d["source_sha256"],
                "domain": d["domain"],
                "language": d["language"],
                "segments": d["segments"],
            }
            for d in admitted
        ],
    }
    inv_path = out_dir / "inventory.json"
    inv_bytes = (json.dumps(inventory, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    inv_path.write_bytes(inv_bytes)
    inv_sha = hashlib.sha256(inv_bytes).hexdigest()

    receipt = {
        "intake": INTAKE,
        "protected_fingerprint": provenance.protected_partitions_fingerprint(),
        "registered_kazakh_documents_scanned": reg_ctx.documents,
        "scan_sources": scan_sources,
        "portals": portal_stats,
        "candidates_total": len(candidates),
        "excluded_by_leakage": dict(excluded),
        "admitted_documents": len(admitted),
        "admitted_segments": sum(len(d["segments"]) for d in admitted),
        "admitted_chars": sum(sum(len(s) for s in d["segments"]) for d in admitted),
        "by_publisher": dict(Counter(d["publisher"] for d in admitted)),
        "by_domain": dict(Counter(d["domain"] for d in admitted)),
        "inventory_sha256": inv_sha,
        "documents": [
            {
                "document_id": d["document_id"],
                "publisher": d["publisher"],
                "domain": d["domain"],
                "source_url": d["source_url"],
                "source_sha256": d["source_sha256"],
                "segments": len(d["segments"]),
                "chars": sum(len(s) for s in d["segments"]),
            }
            for d in admitted
        ],
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in receipt.items() if k != "documents"}, indent=2, ensure_ascii=False))
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="private directory for raw/ and inventory.json")
    parser.add_argument("--receipt", type=Path, required=True, help="aggregate JSON receipt path")
    parser.add_argument("--per-portal", type=int, default=4)
    args = parser.parse_args(argv)
    collect(args.out, args.receipt, target_per_portal=args.per_portal)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
