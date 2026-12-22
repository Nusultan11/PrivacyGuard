"""V14 Kazakh organization domain-expansion intake (QR-01–QR-04, SR-16).

Collects genuinely new, rights-cleared, original human-written Kazakh documents from two
deployable public sources to expand domain and entity coverage beyond television news and
prior akimat/maslikhat acts:

- `adilet`: Official acts of the Republic of Kazakhstan (`old.adilet.zan.kz`, Art. 8(1)
  Law on Copyright and Related Rights — excluded from copyright) dated on or after
  2026-04-01 using new domain queries targeting contracts/agreements, banking/financial
  regulation, corporate/competition/procurement/privatization, judicial/audit, and joint
  institutional orders. Skips all act IDs already present in registered releases and
  excludes private-subject acts (awards, citizenship, pardons).
- `wiki`: Kazakh Wikipedia (`kk.wikipedia.org`, CC BY-SA 4.0) organization, corporate,
  banking, university, research, ministry, international, media, and cultural institution
  articles at pinned revisions, strictly screened for human creation (no bots), zero
  Content Translation / Section Translation tags (QR-02), and >= 2 human contributors.

Every collected document is verified as Kazakh from its own text, scanned against every
registered Kazakh dataset (all roles, including the V11 reserve and withdrawn releases) via
`contamination-scan.v3` + `LongContainment` + `RegisteredContext`. Any document or publisher
group sharing rare context or publisher identity with any protected/development/confirmation
release is strictly dropped. Surviving groups enter `training` only.

Raw pages and pooled texts remain in private storage outside Git; committed receipts carry
counts and SHA-256 hashes only (QR-04).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.parse
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import kk_fresh_intake as base  # noqa: E402
import provenance  # noqa: E402
import real_data  # noqa: E402

INTAKE = "kk-v14-intake.v1"
CUTOFF = date(2026, 4, 1)
USER_AGENT = "PrivacyGuard-research/1.0 (https://github.com/Nusultan11/PrivacyGuard; offline NER research)"

# New domain queries targeting contracts, banking/finance, competition/procurement/privatization,
# judicial/audit, and joint institutional acts.
V14_ADILET_QUERIES = (
    "үлгілік шарт",
    "келісімді бекіту",
    "меморандум",
    "сатып алу шарты",
    "қызмет көрсету шарты",
    "жалдау шарты",
    "Ұлттық Банкі Басқармасының",
    "Қаржы нарығын реттеу",
    "Бәсекелестікті қорғау",
    "жекешелендіру",
    "мемлекеттік сатып алу",
    "жарғысын бекіту",
    "бірлескен бұйрық",
    "Жоғарғы Сотының",
    "Жоғары аудиторлық палата",
    "инвестициялық",
)

V14_ADILET_QUERIES_EXT = (
    "лицензия",
    "субсидия",
    "грант",
    "конкурс",
    "сақтандыру",
    "биржа",
    "қауымдастығы",
    "ұлттық компания",
    "холдинг",
    "корпорациясы",
    "агенттігінің",
    "орталығының",
    "институтының",
    "академиясының",
    "хаттама",
    "өтініш",
)

# Expanded Kazakh Wikipedia organization & institution categories (CC BY-SA 4.0).
V14_WIKI_ROOTS = (
    "Санат:Қазақстан компаниялары",
    "Санат:Қазақстан банктері",
    "Санат:Қазақстан ұйымдары",
    "Санат:Қазақстан жоғары оқу орындары",
    "Санат:Қазақстанның мемлекеттік органдары",
    "Санат:Қазақстан министрліктері",
    "Санат:Қазақстан қоғамдық ұйымдары",
    "Санат:Қазақстан саяси партиялары",
    "Санат:Қазақстан БАҚ-тары",
    "Санат:Халықаралық ұйымдар",
    "Санат:Қазақстан кәсіпорындары",
    "Санат:Қазақстан газеттері",
    "Санат:Қазақстан театрлары",
    "Санат:Қазақстан мұражайлары",
    "Санат:Қазақстан ғылыми-зерттеу институттары",
    "Санат:Қазақстан спорт клубтары",
    "Санат:Қазақстан мемлекеттік кәсіпорындары",
    "Санат:Компаниялар",
    "Санат:Банктер",
    "Санат:Университеттер",
    "Санат:Қазақстан мектептері",
    "Санат:Қазақстан ауруханалары",
    "Санат:Қазақстан кітапханалары",
    "Санат:Қазақстан сот жүйесі",
    "Санат:Қазақстан қорлары",
    "Санат:Телеарналар",
)

_CONTRACT_RE = re.compile(r"үлгілік\s+шарт|шартын\s+бекіту|келісімді\s+бекіту|меморандум|жалдау\s+шарты|сатып\s+алу\s+шарты", re.IGNORECASE)
_FINANCE_RE = re.compile(r"ұлттық\s+банкі|қаржы\s+нарығын\s+реттеу|сақтандыру|қор\s+биржасы|микроқаржы", re.IGNORECASE)
_JUDICIAL_RE = re.compile(r"жоғарғы\s+сот|конституциялық\s+сот|аудиторлық\s+палата|бас\s+прокурор", re.IGNORECASE)


def _existing_adilet_ids(storage) -> set[str]:
    """Act IDs already present in any registered Kazakh document release."""
    seen: set[str] = set()
    registry = real_data.load_registry()
    for item in base.registered_kazakh(registry):
        if item.get("format") not in ("ai_documents_v1", "agent_documents_v1", "human_documents_v1"):
            continue
        data = real_data.fetch(item, None, storage=storage)
        for line in data.decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            doc_id = row.get("document", {}).get("document_id", "")
            m = re.search(r"adilet-([a-z0-9_]+)$", doc_id.lower())
            if m:
                seen.add(m.group(1).upper())
    return seen


def _existing_wiki_pageids(storage) -> set[str]:
    """Wikipedia page IDs already present in any registered Kazakh document release."""
    seen: set[str] = set()
    registry = real_data.load_registry()
    for item in base.registered_kazakh(registry):
        if item.get("format") not in ("ai_documents_v1", "agent_documents_v1", "human_documents_v1"):
            continue
        data = real_data.fetch(item, None, storage=storage)
        for line in data.decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            doc_id = row.get("document", {}).get("document_id", "")
            m = re.search(r"wiki-(\d+)$", doc_id.lower())
            if m:
                seen.add(m.group(1))
    return seen


def classify_domain(doc: dict) -> str:
    if doc["source"] == "wiki":
        return "kk-encyclopedia-organizations"
    text = "\n".join(doc["segments"][:12])
    full_text = "\n".join(doc["segments"])
    if _CONTRACT_RE.search(text):
        return "kk-contracts-agreements"
    if _FINANCE_RE.search(text):
        return "kk-finance-banking"
    if _JUDICIAL_RE.search(text):
        return "kk-judicial-audit"
    if len(base.LEGAL_FORM.findall(full_text)) >= 2:
        return "kk-business-corporate"
    if "бірлескен" in text.casefold() or "жарғы" in text.casefold():
        return "kk-admin-institutional"
    return f"kk-admin-{doc.get('act_type', 'other')}"


def collect_adilet(store: Path, pages: int = 6, max_docs: int = 350,
                   queries: tuple[str, ...] = V14_ADILET_QUERIES,
                   out_name: str = "collected-adilet.jsonl") -> dict:
    from privacyguard.storage import CloudStorage, resolve_storage_root

    base.USER_AGENT = USER_AGENT
    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    existing = _existing_adilet_ids(storage)
    # Also skip IDs already collected in prior collected-adilet*.jsonl files in this store
    for prev in sorted(store.glob("collected-adilet*.jsonl")):
        if prev.name == out_name:
            continue
        for line in prev.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            m = re.search(r"adilet-([a-z0-9_]+)$", json.loads(line).get("document_id", "").lower())
            if m:
                existing.add(m.group(1).upper())
    fetcher = base.Fetcher(store, delay=0.5)
    found: dict[str, dict] = {}
    stats = Counter()
    stats["existing_registered_act_ids"] = len(existing)
    for query in queries:
        for page in range(1, pages + 1):
            url = (f"{base.ADILET}/kaz/search/docs/fulltext={urllib.parse.quote(query)}"
                   f"&sort_field=dt&sort_desc=true&page={page}")
            try:
                body = fetcher.get(url).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                stats["search_failed"] += 1
                break
            serp = body[body.find('<div class="serp">'):]
            posts = base._POST.findall(serp)
            if not posts:
                break
            older = 0
            for act, title, subtitle in posts:
                subtitle = base._clean(re.sub(r"<[^>]+>", " ", subtitle))
                when = base._kk_date(subtitle)
                stats["listed"] += 1
                if when is None or when < CUTOFF:
                    older += 1
                    continue
                if act.upper() in existing:
                    stats["already_registered_id"] += 1
                    continue
                found.setdefault(act, {
                    "act": act,
                    "title": base._clean(re.sub(r"<[^>]+>", " ", title)),
                    "subtitle": subtitle,
                    "date": when.isoformat(),
                    "query": query,
                })
            if older == len(posts):
                break
        print(f"adilet query '{query}': unique new={len(found)}", flush=True)
    # Deterministic ranking by SHA-256 of act ID before capping
    ordered = sorted(found.items(), key=lambda kv: hashlib.sha256(f"{INTAKE}:{kv[0]}".encode()).hexdigest())
    documents = []
    for act, meta in ordered[:max_docs]:
        record = f"adilet-{act.lower()}.html"
        try:
            data = fetcher.get(f"{base.ADILET}/kaz/docs/{act}", record)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        start, end = page.find("<article>"), page.find("</article>")
        if start < 0 or end < 0:
            stats["no_article"] += 1
            continue
        body_segs = base._html_paragraphs(page[start:end])
        segments = [meta["title"], meta["subtitle"], *body_segs]
        documents.append({
            "source": "adilet",
            "document_id": f"kk14-adilet-{act.lower()}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": f"{base.ADILET}/kaz/docs/{act}",
            "date": meta["date"],
            "act_type": base.adilet_type(meta["subtitle"]),
            "query": meta["query"],
            "title": meta["title"],
            "segments": segments,
        })
        if len(documents) % 50 == 0:
            print(f"adilet fetched: {len(documents)}/{min(len(ordered), max_docs)}", flush=True)
    base._write_jsonl(store / out_name, documents)
    stats["unique_new_candidates"] = len(found)
    stats["collected"] = len(documents)
    return dict(stats)


def collect_wiki(store: Path, depth: int = 1, limit: int = 200, delay: float = 1.5,
                 max_cats: int = 45, max_titles: int = 600) -> dict:
    from privacyguard.storage import CloudStorage, resolve_storage_root

    base.USER_AGENT = USER_AGENT
    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    existing_pids = _existing_wiki_pageids(storage)
    fetcher = base.Fetcher(store, delay=delay)
    stats = Counter()
    stats["existing_registered_wiki_ids"] = len(existing_pids)
    seen_cats, titles = set(), {}
    frontier = [(root, 0) for root in V14_WIKI_ROOTS]
    while frontier:
        category, level = frontier.pop(0)
        if category in seen_cats:
            continue
        seen_cats.add(category)
        cont = {}
        while True:
            try:
                answer = base._wiki(fetcher, action="query", list="categorymembers", cmtitle=category,
                                    cmlimit="500", cmtype="page|subcat", **cont)
            except Exception:  # noqa: BLE001
                stats["category_failed"] += 1
                break
            for member in answer.get("query", {}).get("categorymembers", []):
                if member["ns"] == 14 and level < depth and len(seen_cats) + len(frontier) < max_cats:
                    frontier.append((member["title"], level + 1))
                elif member["ns"] == 0:
                    titles.setdefault(member["title"], category)
            if "continue" not in answer:
                break
            cont = {"cmcontinue": answer["continue"]["cmcontinue"]}
    stats["categories"] = len(seen_cats)
    stats["candidate_titles"] = len(titles)
    print(f"wiki categories={len(seen_cats)}, titles={len(titles)}", flush=True)

    screened = []
    names = sorted(titles, key=lambda t: hashlib.sha256(f"{INTAKE}:t:{t}".encode()).hexdigest())[:max_titles]
    for begin in range(0, len(names), 50):
        try:
            answer = base._wiki(fetcher, action="query", prop="info|contributors",
                                titles="|".join(names[begin:begin + 50]), pclimit="max")
        except Exception:  # noqa: BLE001
            stats["screen_failed"] += 1
            continue
        for page in answer.get("query", {}).get("pages", []):
            pid = str(page.get("pageid", ""))
            if pid in existing_pids:
                stats["already_registered_id"] += 1
                continue
            people = [c["name"] for c in page.get("contributors", []) if not base.BOT_USER.search(c["name"])]
            if page.get("missing") or page.get("length", 0) < 2200:
                stats["short_or_missing"] += 1
            elif len(people) + page.get("anoncontributors", 0) < 2:
                stats["single_editor"] += 1
            else:
                screened.append(page["title"])
    stats["screened"] = len(screened)
    screened.sort(key=lambda t: hashlib.sha256(f"{INTAKE}:{t}".encode()).hexdigest())
    print(f"wiki screened={len(screened)} (target limit={limit})", flush=True)

    documents = []
    for idx, title in enumerate(screened, 1):
        if len(documents) >= limit:
            break
        try:
            revs = base._wiki(fetcher, action="query", prop="revisions", titles=title,
                              rvprop="ids|user|tags|timestamp", rvlimit="50", rvdir="newer")
            latest = base._wiki(fetcher, action="query", prop="revisions", titles=title,
                                rvprop="ids|tags|timestamp", rvlimit="1")
        except Exception:  # noqa: BLE001
            stats["revisions_failed"] += 1
            continue
        page = revs["query"]["pages"][0]
        history = page.get("revisions") or []
        last = (latest["query"]["pages"][0].get("revisions") or [None])[0]
        if not history or last is None:
            stats["no_history"] += 1
            continue
        if base.BOT_USER.search(history[0].get("user", "")):
            stats["bot_created"] += 1
            continue
        if any(base.MT_TAGS & set(r.get("tags", ())) for r in history + [last]):
            stats["content_translation"] += 1
            continue
        revid = last["revid"]
        record = f"kkwiki-{page['pageid']}-{revid}.json"
        try:
            data = fetcher.get(base.WIKI_API + "?" + urllib.parse.urlencode({
                "action": "query", "prop": "extracts", "explaintext": "1", "revids": str(revid),
                "format": "json", "formatversion": "2"}), record)
        except Exception:  # noqa: BLE001
            stats["extract_failed"] += 1
            continue
        extract = (json.loads(data)["query"]["pages"][0].get("extract") or "")
        lines = [base._clean(line) for line in extract.split("\n")]
        lines = [line for line in lines if line and not re.fullmatch(r"=+ .* =+", line)]
        if sum(len(line) for line in lines) < 600:
            stats["too_short"] += 1
            continue
        documents.append({
            "source": "wiki",
            "document_id": f"kk14-wiki-{page['pageid']}",
            "source_record": record,
            "source_sha256": base._sha(data),
            "url": f"https://kk.wikipedia.org/w/index.php?oldid={revid}",
            "date": last["timestamp"][:10],
            "category": titles[title],
            "title": title,
            "segments": [title, *lines],
        })
        stats["kept"] += 1
        if len(documents) % 25 == 0:
            base._write_jsonl(store / "collected-wiki.jsonl", documents)
            print(f"wiki: {idx} examined, {len(documents)} kept", flush=True)
    base._write_jsonl(store / "collected-wiki.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


def build_pool(store: Path, receipt_path: Path) -> dict:
    """Verify language, filter private subjects, run contamination-scan.v3 + LongContainment +
    RegisteredContext, drop any document/group touching protected/evaluated publishers or rare
    context, and output training-only pool."""
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    raw_docs = []
    for p in sorted(list(store.glob("collected-adilet*.jsonl")) + list(store.glob("collected-wiki*.jsonl"))):
        if p.is_file():
            raw_docs.extend(json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip())

    stats: dict[str, Counter] = defaultdict(Counter)
    filtered = []
    seen_sha = set()
    for doc in raw_docs:
        src = doc["source"]
        stats[src]["collected"] += 1
        if doc["source_sha256"] in seen_sha:
            stats[src]["exact_duplicate"] += 1
            continue
        seen_sha.add(doc["source_sha256"])
        # Truncate very long annex tables at paragraph boundaries
        segs, chars = [], 0
        truncated = False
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
        if src == "adilet" and base.PRIVATE_SUBJECT.search("\n".join(segs[:6])):
            stats[src]["private_subject"] += 1
            continue
        doc["domain"] = classify_domain(doc)
        filtered.append(doc)

    # Full leakage scan against all registered Kazakh datasets + withdrawn releases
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

    # Group by near-duplicate, publisher, and rare shared context; keep ONLY training-safe groups
    groups = base.independence_groups(clean, base.near_duplicate_groups(clean))
    members = defaultdict(list)
    for doc in clean:
        members[groups[doc["document_id"]]].append(doc)

    rows = []
    for group, docs_of_group in members.items():
        name = "kk14-g-" + hashlib.sha256(group.encode()).hexdigest()[:16]
        publishers = {p for p in map(base.publisher_of, docs_of_group) if p}
        seen_roles = set().union(*(context.publishers.get(p, set()) for p in publishers)) if publishers else set()
        if "protected" in seen_roles:
            for doc in docs_of_group:
                stats[doc["source"]]["publisher_in_protected_dropped"] += 1
            continue
        for doc in docs_of_group:
            doc["source_group"] = name
            doc["role"] = "training"
            doc["publisher"] = base.publisher_of(doc)
            rows.append(doc)

    rows.sort(key=lambda d: d["document_id"])
    base._write_jsonl(store / "pool.jsonl", rows)
    sizes = Counter(d["source_group"] for d in rows)
    by_domain = Counter(d["domain"] for d in rows)
    by_source = Counter(d["source"] for d in rows)
    total_segments = sum(len(d["segments"]) for d in rows)
    total_words = sum(d["language_profile"]["words"] for d in rows)
    summary = {
        "intake": INTAKE,
        "cutoff_adilet": CUTOFF.isoformat(),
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
        "pool_sha256": base._sha((store / "pool.jsonl").read_bytes()),
    }
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {k: summary[k] for k in ("documents", "groups", "segments", "words", "by_source", "by_domain", "pool_sha256")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_ad = sub.add_parser("collect-adilet")
    p_ad.add_argument("--store", type=Path, required=True)
    p_ad.add_argument("--pages", type=int, default=6)
    p_ad.add_argument("--max-docs", type=int, default=350)
    p_ad.add_argument("--ext", action="store_true")
    p_wk = sub.add_parser("collect-wiki")
    p_wk.add_argument("--store", type=Path, required=True)
    p_wk.add_argument("--depth", type=int, default=2)
    p_wk.add_argument("--limit", type=int, default=350)
    p_wk.add_argument("--delay", type=float, default=1.2)
    p_bd = sub.add_parser("build")
    p_bd.add_argument("--store", type=Path, required=True)
    p_bd.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    if args.cmd == "collect-adilet":
        q = V14_ADILET_QUERIES_EXT if args.ext else V14_ADILET_QUERIES
        out_name = "collected-adilet-ext.jsonl" if args.ext else "collected-adilet.jsonl"
        print(json.dumps(collect_adilet(args.store, pages=args.pages, max_docs=args.max_docs, queries=q, out_name=out_name), indent=2))
    elif args.cmd == "collect-wiki":
        print(json.dumps(collect_wiki(args.store, depth=args.depth, limit=args.limit, delay=args.delay), indent=2))
    elif args.cmd == "build":
        print(json.dumps(build_pool(args.store, args.receipt), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
