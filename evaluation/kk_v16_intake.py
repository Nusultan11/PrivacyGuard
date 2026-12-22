"""V16 Kazakh business-document multi-source intake (QR-01–QR-04, SR-02, SR-16).

Collects authentic, legally admissible Kazakh business documents across strictly
publisher-separated partitions:

- Training (`role: training`, `deployable_training: true`; official public-interest corporate
  disclosures and state procurement announcements excluded from copyright under Art. 8(1)/(3),
  Law of the Republic of Kazakhstan on Copyright and Related Rights):
  * `kdb` (`kdb.kz/kz/pc/news/`): Development Bank of Kazakhstan corporate/industrial
    financing agreements, private-sector ЖШС/АҚ borrowers, syndicated loans, export deals.
  * `kmg` (`kmg.kz/press-center/press-releases/`): KazMunayGas corporate disclosures, joint
    ventures, commercial supply/service agreements, oil & gas contractors.
  * `baiterek` (`baiterek.gov.kz/kk/pr/news/list/`): Baiterek National Managing Holding
    corporate/SME investment agreements, Damu/KDB/KazakhExport business financing.
  * `goszakup` (`old.goszakup.gov.kz/kz/search/announce`): Official Kazakh public procurement
    announcements naming customer/organizer legal entities, lots, and contract terms.

- Development (`role: development`, strictly publisher-disjoint from training and confirmation):
  * `kegoc` (`kegoc.kz/press-center/press-releases/`): KEGOC JSC corporate disclosures,
    commercial grid/power contracts, regional energy ЖШС/АҚ counterparties.

- Fresh Confirmation Reserve (`role: reference`, strictly publisher-disjoint from ALL training,
  development, and prior V1–V15 datasets; frozen before any candidate training or selection):
  * `kazatomprom` (`kazatomprom.kz/kz/media/news`): Kazatomprom JSC corporate, financial, and
    joint-venture disclosures naming private-sector ЖШС/АҚ and international partners.
  * `private-contracts` (original private-sector Kazakh PDF/DOCX commercial contracts &
    partner notices from `beeline.kz` «КаР-Тел» ЖШС, extracted strictly via PrivacyGuard's
    isolated Windows AppContainer worker `ingest_document`, SR-02; `deployable_training: false`,
    evaluation/reference only).

Also downloads original multi-format Kazakh business files (PDF, DOCX, XLSX) to `<store>/orig-files/`
for authentic end-to-end AppContainer protection, output verification, and restoration evaluation
(`evaluation/e2e_doc_quality.py`).

Raw pages, binary files, and pooled texts stay in private persistent storage outside Git;
committed receipts carry aggregate counts and SHA-256 hashes only (QR-04).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import kk_fresh_intake as base  # noqa: E402
import provenance  # noqa: E402

INTAKE = "kk-v16-biz-intake.v1"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (PrivacyGuard-research/1.0)"

_CHROME_RE = re.compile(
    r"^(?:Бөлісу|Поделиться|Басты бет|Главная|Барлық жаңалықтар|Оқылым|Қазақша|Русский|English|"
    r"Тегтер:|Дереккөз:|Источник:|©|Барлық құқықтар қорғалған|Telegram|Facebook|Instagram|"
    r"YouTube|WhatsApp|Бізге жазылыңыз|Байланыс|Меню|Іздеу|Кіру|Тіркелу|Артқа|Келесі|"
    r"Жаңалықтарға жазылу|Қате тапсаңыз|Ctrl\+Enter)",
    re.IGNORECASE,
)

# Original multi-format Kazakh business files (PDF, DOCX, XLSX) for E2E AppContainer evaluation
# and private-sector contract confirmation reserve.
ORIG_BUSINESS_FILES = (
    # Private-sector commercial contracts & notices (Beeline / «КаР-Тел» ЖШС) -> confirm reserve + E2E
    {
        "id": "beeline-public-contract-pdf",
        "filename": "beeline_zhariya_shart_kk.pdf",
        "url": "https://beeline.kz/uploads/Zhariya_shart_c0890ab34d.pdf",
        "publisher": "beeline:contracts",
        "domain": "kk-biz-private-contract",
        "partition": "confirm",
    },
    {
        "id": "beeline-internet-contract-pdf",
        "filename": "beeline_internet_zhariya_shart_kk.pdf",
        "url": "https://beeline.kz/uploads/Zheke_t_l_alar_shin_Internetke_ol_zhetkizu_yzmetterin_k_rsetuge_Zhariya_shart_7aa0364b76.pdf",
        "publisher": "beeline:contracts",
        "domain": "kk-biz-private-contract",
        "partition": "confirm",
    },
    {
        "id": "beeline-partner-notice-pdf",
        "filename": "beeline_partner_data_notice_kk.pdf",
        "url": "https://beeline.kz/uploads/kar_tel_biznes_seriktesterge_derekterdi_or_au_turaly_habarlandyru_kz_a940976863.pdf",
        "publisher": "beeline:contracts",
        "domain": "kk-biz-correspondence-notice",
        "partition": "confirm",
    },
    {
        "id": "beeline-partner-code-pdf",
        "filename": "beeline_partner_code_kk.pdf",
        "url": "https://beeline.kz/uploads/biznes_seriktes_debini_kodeksi_c7b2e5fcec.pdf",
        "publisher": "beeline:contracts",
        "domain": "kk-biz-private-contract",
        "partition": "confirm",
    },
    {
        "id": "beeline-device-agreement-docx",
        "filename": "beeline_device_agreement_kk_ru.docx",
        "url": "https://beeline.kz/uploads/Shablon_edinogo_soglashenie_o_predostavlenii_ustrojstva_12_24_kaz_rus_08102026_5f7d477af9.docx",
        "publisher": "beeline:contracts",
        "domain": "kk-biz-private-contract",
        "partition": "confirm",
    },
    # E2E multi-format files (procurement DOCX + financial XLSX + corporate catalog PDF)
    {
        "id": "goszakup-guarantee-docx",
        "filename": "goszakup_price_offers_guarantee_2025.docx",
        "url": "https://v3bl.goszakup.gov.kz/uploads/template/price_offers_guarantee_2025.docx",
        "publisher": "goszakup:templates",
        "domain": "kk-biz-procurement",
        "partition": "e2e_only",
    },
    {
        "id": "kdb-financial-report-xlsx",
        "filename": "kdb_ofp_osd_2026_kaz.xlsx",
        "url": "https://kdb.kz/upload/iblock/bde/xx92b4rs6n3rf12t437pwkaevsi6vk5z/OFP-i-OSD-31.03.2026-kaz.xlsx",
        "publisher": "kdb:reports",
        "domain": "kk-biz-financial-report",
        "partition": "e2e_only",
    },
    {
        "id": "kdb-projects-catalog-pdf",
        "filename": "kdb_catalog_projects_kaz.pdf",
        "url": "https://kdb.kz/upload/files/catalog_projects_kaz.pdf",
        "publisher": "kdb:reports",
        "domain": "kk-biz-financial-report",
        "partition": "e2e_only",
    },
)


def _fetch_bytes(url: str, dest: Path | None = None, timeout: int = 20) -> bytes:
    if dest is not None and dest.is_file() and dest.stat().st_size > 0:
        return dest.read_bytes()
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read()
    if dest is not None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return data


def _extract_paragraphs(fragment: str) -> list[str]:
    fragment = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form|button|noscript)\b.*?</\1>", " ", fragment)
    ps = re.findall(r"<(?:p|li|h2|h3|blockquote|dd)[^>]*>(.*?)</(?:p|li|h2|h3|blockquote|dd)>", fragment, re.S | re.I)
    out: list[str] = []
    seen: set[str] = set()
    for raw in ps:
        txt = base._clean(re.sub(r"<[^>]+>", " ", raw))
        if len(txt) < 30 or not any(ch.isalpha() for ch in txt):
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


def _collect_portal(
    store: Path,
    *,
    source: str,
    publisher: str,
    domain: str,
    partition: str,
    list_url_fn,
    link_re: str,
    base_url: str,
    pages: int,
    max_docs: int,
    body_re: str | None = None,
) -> dict:
    base.USER_AGENT = USER_AGENT
    fetcher = base.Fetcher(store, delay=0.35)
    stats = Counter()
    links: list[str] = []
    seen: set[str] = set()
    pat = re.compile(link_re)
    for page in range(1, pages + 1):
        url = list_url_fn(page)
        try:
            body = fetcher.get(url).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            stats["list_failed"] += 1
            break
        found = 0
        for href in pat.findall(body):
            full = urllib.parse.urljoin(base_url, html.unescape(href))
            if full not in seen:
                seen.add(full)
                links.append(full)
                found += 1
        if found == 0:
            break
    stats["listed"] = len(links)
    ordered = sorted(links, key=lambda u: hashlib.sha256(f"{INTAKE}:{source}:{u}".encode()).hexdigest())
    docs = []
    for url in ordered:
        if len(docs) >= max_docs:
            break
        hid = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        record = f"{source}-{hid}.html"
        try:
            data = fetcher.get(url, record, retries=2)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        title = _extract_h1(page)
        frag = page
        if body_re:
            m = re.search(body_re, page, re.S | re.I)
            if m:
                frag = m.group(1)
        paras = _extract_paragraphs(frag)
        if len(paras) < 2:
            paras = _extract_paragraphs(page)
        segs = ([title] if title and len(title) >= 15 and title not in paras else []) + paras
        if sum(len(s) for s in segs) < 350 or len(segs) < 3:
            stats["too_short"] += 1
            continue
        docs.append({
            "source": source,
            "partition": partition,
            "document_id": f"kk16-{source}-{hid}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": url,
            "publisher": publisher,
            "domain": domain,
            "title": title or hid,
            "segments": segs,
        })
        if len(docs) % 20 == 0:
            print(f"[{source}] {len(docs)}/{max_docs}", flush=True)
    base._write_jsonl(store / f"collected-{source}.jsonl", docs)
    stats["collected"] = len(docs)
    return dict(stats)


def collect_goszakup(store: Path, pages: int = 3, max_docs: int = 60) -> dict:
    """Collect Kazakh public procurement announcements from old.goszakup.gov.kz/kz/search/announce."""
    base.USER_AGENT = USER_AGENT
    fetcher = base.Fetcher(store, delay=0.4)
    stats = Counter()
    links: list[str] = []
    seen: set[str] = set()
    pat = re.compile(r'href="((?:https?://[^"]+)?/kz/announce/index/\d+)"')
    for page in range(1, pages + 1):
        url = "https://old.goszakup.gov.kz/kz/search/announce" if page == 1 else f"https://old.goszakup.gov.kz/kz/search/announce?page={page}"
        try:
            body = fetcher.get(url).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            stats["list_failed"] += 1
            break
        found = 0
        for href in pat.findall(body):
            full = urllib.parse.urljoin("https://old.goszakup.gov.kz", href)
            if full not in seen:
                seen.add(full)
                links.append(full)
                found += 1
        if found == 0:
            break
    stats["listed"] = len(links)
    ordered = sorted(links, key=lambda u: hashlib.sha256(f"{INTAKE}:goszakup:{u}".encode()).hexdigest())
    docs = []
    for url in ordered:
        if len(docs) >= max_docs:
            break
        aid = url.rstrip("/").rsplit("/", 1)[-1]
        record = f"goszakup-{aid}.html"
        try:
            data = fetcher.get(url, record, retries=2)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        # Extract structured key-value rows from procurement tables (th + td pairs)
        segs: list[str] = []
        seen_seg: set[str] = set()
        for row_html in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
            cells = [base._clean(re.sub(r"<[^>]+>", " ", c)) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row_html, re.S | re.I)]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                line = ": ".join(cells[:2]) if len(cells) == 2 else " | ".join(cells)
                if len(line) >= 20 and line not in seen_seg and not _CHROME_RE.search(line):
                    seen_seg.add(line)
                    segs.append(line)
        # Also pull labelled form inputs (goszakup puts organizer/name in readonly input values)
        for m in re.finditer(r'<label[^>]*>(.*?)</label>\s*<div[^>]*>\s*<input[^>]*value="([^"]+)"', page, re.S | re.I):
            lbl = base._clean(re.sub(r"<[^>]+>", " ", m.group(1)))
            val = base._clean(html.unescape(m.group(2)))
            if lbl and val and len(val) >= 3:
                line = f"{lbl}: {val}"
                if line not in seen_seg:
                    seen_seg.add(line)
                    segs.append(line)
        if sum(len(s) for s in segs) < 250 or len(segs) < 4:
            stats["too_short"] += 1
            continue
        docs.append({
            "source": "goszakup",
            "partition": "train",
            "document_id": f"kk16-goszakup-{aid}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": url,
            "publisher": "goszakup:kk",
            "domain": "kk-biz-procurement",
            "title": segs[0][:120],
            "segments": segs,
        })
    base._write_jsonl(store / "collected-goszakup.jsonl", docs)
    stats["collected"] = len(docs)
    return dict(stats)


def collect_original_files(store: Path, runtime: Path | None) -> dict:
    """Download original multi-format Kazakh business files (PDF/DOCX/XLSX) and extract confirm-partition
    private-sector contracts strictly through PrivacyGuard's isolated AppContainer worker (SR-02)."""
    from privacyguard.document_ir import DocumentFormat
    from privacyguard.ingestion import WindowsSandbox, ingest_document

    if runtime is None:
        env_rt = os.environ.get("PRIVACYGUARD_RUNTIME")
        runtime = Path(env_rt) if env_rt else Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "PrivacyGuard" / "runtime"
    if runtime.is_file():
        runtime = runtime.parent
    sandbox = WindowsSandbox(runtime=runtime)

    orig_dir = store / "orig-files"
    orig_dir.mkdir(parents=True, exist_ok=True)
    ext_map = {".pdf": DocumentFormat.PDF, ".docx": DocumentFormat.DOCX, ".xlsx": DocumentFormat.XLSX}

    stats = Counter()
    confirm_docs = []
    manifest = []
    for spec in ORIG_BUSINESS_FILES:
        dest = orig_dir / spec["filename"]
        try:
            raw = _fetch_bytes(spec["url"], dest, timeout=30)
        except Exception as exc:  # noqa: BLE001
            stats["download_failed"] += 1
            print(f"[orig-file] FAIL {spec['id']}: {exc}", flush=True)
            continue
        sha = base._sha(raw)
        stats["downloaded"] += 1
        rec_info = {
            "id": spec["id"],
            "filename": spec["filename"],
            "url": spec["url"],
            "sha256": sha,
            "bytes": len(raw),
            "partition": spec["partition"],
            "domain": spec["domain"],
        }
        manifest.append(rec_info)
        print(f"[orig-file] OK {spec['id']} ({len(raw)} bytes, sha={sha[:12]})", flush=True)

        if spec["partition"] != "confirm":
            continue
        fmt = ext_map[dest.suffix.lower()]
        try:
            ir = ingest_document(raw, fmt, sandbox=sandbox)
        except Exception as exc:  # noqa: BLE001
            stats["extract_failed"] += 1
            print(f"[orig-file] EXTRACT FAIL {spec['id']}: {exc}", flush=True)
            continue
        # Group extracted elements into clean readable segments (skip empty/tiny headers)
        segs: list[str] = []
        seen_s: set[str] = set()
        for el in ir.elements:
            txt = base._clean(el.segment.text)
            if len(txt) < 20 or not any(ch.isalpha() for ch in txt):
                continue
            if txt in seen_s:
                continue
            seen_s.add(txt)
            segs.append(txt)
        if sum(len(s) for s in segs) < 300:
            stats["too_short"] += 1
            continue
        # Also copy to raw/ for standard inventory compatibility
        raw_copy = store / "raw" / spec["filename"]
        raw_copy.parent.mkdir(parents=True, exist_ok=True)
        if not raw_copy.is_file():
            raw_copy.write_bytes(raw)
        confirm_docs.append({
            "source": "private-contracts",
            "partition": "confirm",
            "document_id": f"kk16-contract-{spec['id']}",
            "source_record": spec["filename"],
            "source_sha256": sha,
            "url": spec["url"],
            "publisher": spec["publisher"],
            "domain": spec["domain"],
            "title": spec["id"],
            "segments": segs,
        })
        stats["confirm_extracted"] += 1
        print(f"[orig-file] EXTRACTED {spec['id']}: {len(segs)} segs, {sum(len(s) for s in segs)} chars, complete={ir.complete}", flush=True)

    base._write_jsonl(store / "collected-private-contracts.jsonl", confirm_docs)
    (store / "orig-files-manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return dict(stats)


def build_pools(store: Path, receipt_path: Path) -> dict:
    """Filter Kazakh text, scan against all registered Kazakh datasets via contamination-scan.v3 +
    RegisteredContext, enforce strict publisher & near-duplicate separation across train/dev/confirm."""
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
        # Cap long contracts/docs to POOL_LIMIT (keep leading 12,000 chars for contracts so annotation is focused & thorough)
        limit = 12_000 if src == "private-contracts" else base.POOL_LIMIT
        segs, chars, truncated = [], 0, False
        for seg in doc["segments"]:
            if chars + len(seg) > limit and segs:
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
        if doc["partition"] in ("dev", "confirm") and rare.get("training"):
            stats[src]["registered_rare_context_training_dropped_eval"] += 1
            continue
        clean.append(doc)

    # Group near-duplicates across ALL partitions so no near-duplicate can cross train/dev/confirm
    groups = base.independence_groups(clean, base.near_duplicate_groups(clean))
    members = defaultdict(list)
    for doc in clean:
        members[groups[doc["document_id"]]].append(doc)

    by_part: dict[str, list[dict]] = {"train": [], "dev": [], "confirm": []}
    for group, docs_of_group in members.items():
        name = "kk16-g-" + hashlib.sha256(group.encode()).hexdigest()[:16]
        parts_in_group = {d["partition"] for d in docs_of_group}
        if len(parts_in_group) > 1:
            # Strict fail-closed: if a near-duplicate group spans partitions, keep ONLY in confirm/dev (never train)
            keep_part = "confirm" if "confirm" in parts_in_group else "dev"
            for d in docs_of_group:
                if d["partition"] != keep_part:
                    stats[d["source"]]["cross_partition_group_dropped"] += 1
            docs_of_group = [d for d in docs_of_group if d["partition"] == keep_part]
        publishers = {d["publisher"] for d in docs_of_group}
        seen_roles = set().union(*(context.publishers.get(p, set()) for p in publishers)) if publishers else set()
        if "protected" in seen_roles:
            for d in docs_of_group:
                stats[d["source"]]["publisher_in_protected_dropped"] += 1
            continue
        for d in docs_of_group:
            d["source_group"] = name
            d["role"] = {"train": "training", "dev": "development", "confirm": "reference"}[d["partition"]]
            by_part[d["partition"]].append(d)

    # Verify strict publisher disjointness between train, dev, confirm
    pub_sets = {p: {d["publisher"] for d in rows} for p, rows in by_part.items()}
    assert not (pub_sets["train"] & pub_sets["dev"]), f"train/dev publisher overlap: {pub_sets['train'] & pub_sets['dev']}"
    assert not (pub_sets["train"] & pub_sets["confirm"]), f"train/confirm publisher overlap: {pub_sets['train'] & pub_sets['confirm']}"
    assert not (pub_sets["dev"] & pub_sets["confirm"]), f"dev/confirm publisher overlap: {pub_sets['dev'] & pub_sets['confirm']}"

    part_summaries = {}
    for p_name, rows in by_part.items():
        rows.sort(key=lambda d: d["document_id"])
        out_path = store / f"pool-v16-{p_name}.jsonl"
        base._write_jsonl(out_path, rows)
        part_summaries[p_name] = {
            "documents": len(rows),
            "groups": len({d["source_group"] for d in rows}),
            "segments": sum(len(d["segments"]) for d in rows),
            "words": sum(d["language_profile"]["words"] for d in rows),
            "publishers": sorted(pub_sets[p_name]),
            "by_source": dict(sorted(Counter(d["source"] for d in rows).items())),
            "by_domain": dict(sorted(Counter(d["domain"] for d in rows).items())),
            "pool_sha256": base._sha(out_path.read_bytes()),
        }

    orig_manifest = json.loads((store / "orig-files-manifest.json").read_text(encoding="utf-8")) if (store / "orig-files-manifest.json").is_file() else []
    summary = {
        "intake": INTAKE,
        "sources": {k: dict(v) for k, v in stats.items()},
        "leakage_scan": {
            "scan_version": provenance.LEAKAGE_POLICY["scan_version"],
            "against": scan_sources,
        },
        "independence": {
            "rule": "strict publisher-disjoint partitions (train vs dev vs confirm) + contamination-scan.v3 + RegisteredContext",
            "registered_documents": context.documents,
            "registered_publishers": len(context.publishers),
            "publisher_disjoint_verified": True,
        },
        "partitions": part_summaries,
        "original_files": orig_manifest,
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return part_summaries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_all = sub.add_parser("collect-all")
    p_all.add_argument("--store", type=Path, required=True)
    p_all.add_argument("--receipt", type=Path, required=True)
    p_all.add_argument("--runtime", type=Path, default=None)
    p_all.add_argument("--kdb-max", type=int, default=75)
    p_all.add_argument("--kmg-max", type=int, default=75)
    p_all.add_argument("--baiterek-max", type=int, default=65)
    p_all.add_argument("--goszakup-max", type=int, default=45)
    p_all.add_argument("--kegoc-max", type=int, default=55)
    p_all.add_argument("--kazatom-max", type=int, default=20)

    p_cb = sub.add_parser("collect-confirm-and-build")
    p_cb.add_argument("--store", type=Path, required=True)
    p_cb.add_argument("--receipt", type=Path, required=True)
    p_cb.add_argument("--runtime", type=Path, default=None)

    p_bd = sub.add_parser("build")
    p_bd.add_argument("--store", type=Path, required=True)
    p_bd.add_argument("--receipt", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "collect-confirm-and-build":
        args.store.mkdir(parents=True, exist_ok=True)
        print("1. railways (confirm reserve, publisher-disjoint logistics/rail corporate)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="railways", publisher="railways:kk", domain="kk-biz-logistics-corporate", partition="confirm",
            list_url_fn=lambda p: "https://railways.kz/kk/news2026/" if p == 1 else f"https://railways.kz/kk/news2026/?page={p}",
            link_re=r'href="(/kk/news/[^"?#]+|/news/[^"?#]+)"', base_url="https://railways.kz",
            pages=2, max_docs=18,
        ), indent=2), flush=True)
        print("2. original multi-format Kazakh business files (PDF/DOCX/XLSX via AppContainer)...", flush=True)
        print(json.dumps(collect_original_files(args.store, args.runtime), indent=2), flush=True)
        print("3. build leakage-free publisher-disjoint pools...", flush=True)
        print(json.dumps(build_pools(args.store, args.receipt), indent=2), flush=True)
        return 0
    if args.cmd == "collect-all":
        args.store.mkdir(parents=True, exist_ok=True)
        print("1. kdb (train, banking/corporate finance)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="kdb", publisher="kdb:kk", domain="kk-biz-banking-finance", partition="train",
            list_url_fn=lambda p: f"https://kdb.kz/kz/pc/news/?PAGEN_2={p}",
            link_re=r'href="(/kz/pc/news/[^"]+/\d+/)"', base_url="https://kdb.kz",
            pages=14, max_docs=args.kdb_max,
        ), indent=2), flush=True)

        print("2. kmg (train, oil/gas corporate & JV contracts)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="kmg", publisher="kmg:kk", domain="kk-biz-energy-corporate", partition="train",
            list_url_fn=lambda p: f"https://www.kmg.kz/press-center/press-releases/?PAGEN_1={p}",
            link_re=r'href="(/press-center/press-releases/[^"?#]+/)"', base_url="https://www.kmg.kz",
            pages=10, max_docs=args.kmg_max,
        ), indent=2), flush=True)

        print("3. baiterek (train, investment/SME holding)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="baiterek", publisher="baiterek:kk", domain="kk-biz-investment-sme", partition="train",
            list_url_fn=lambda p: f"https://baiterek.gov.kz/kk/pr/news/list/?PAGEN_2={p}",
            link_re=r'href="(/kk/pr/news/(?!list/)[^"?#]+/)"', base_url="https://baiterek.gov.kz",
            pages=10, max_docs=args.baiterek_max,
        ), indent=2), flush=True)

        print("4. goszakup (train, public procurement)...", flush=True)
        print(json.dumps(collect_goszakup(args.store, pages=2, max_docs=args.goszakup_max), indent=2), flush=True)

        print("5. kegoc (dev, publisher-disjoint corporate energy)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="kegoc", publisher="kegoc:kk", domain="kk-biz-grid-corporate", partition="dev",
            list_url_fn=lambda p: f"https://www.kegoc.kz/press-center/press-releases/?PAGEN_1={p}",
            link_re=r'href="(/press-center/press-releases/\d+/)"', base_url="https://www.kegoc.kz",
            pages=8, max_docs=args.kegoc_max,
        ), indent=2), flush=True)

        print("6. kazatomprom (confirm reserve, publisher-disjoint industrial/JV)...", flush=True)
        print(json.dumps(_collect_portal(
            args.store, source="kazatomprom", publisher="kazatomprom:kk", domain="kk-biz-industrial-corporate", partition="confirm",
            list_url_fn=lambda p: "https://www.kazatomprom.kz/kz/media/news" if p == 1 else f"https://www.kazatomprom.kz/kz/media/news/page-{p}",
            link_re=r'href="(/kz/media/view/[^"?#]+)"', base_url="https://www.kazatomprom.kz",
            pages=3, max_docs=args.kazatom_max,
        ), indent=2), flush=True)

        print("7. original multi-format Kazakh business files (PDF/DOCX/XLSX via AppContainer)...", flush=True)
        print(json.dumps(collect_original_files(args.store, args.runtime), indent=2), flush=True)

        print("8. build leakage-free publisher-disjoint pools...", flush=True)
        print(json.dumps(build_pools(args.store, args.receipt), indent=2), flush=True)
    elif args.cmd == "build":
        print(json.dumps(build_pools(args.store, args.receipt), indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
