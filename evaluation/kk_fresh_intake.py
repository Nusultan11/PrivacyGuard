"""Fresh Kazakh document intake for organization recognition (`kk-fresh-20261217`, QR-01–QR-04, SR-16).

Collects original human-written Kazakh documents from three public sources, verifies the language of
every document from its text (never from a source name or language code), removes private-subject
and non-Kazakh material, groups near-duplicates, rejects anything that shares text with a registered
Kazakh learning, protected, quarantined or withdrawn release, and partitions the rest by source group
into training (70 %), development (15 %) and confirmation (15 %) before any annotation is made.

Sources (all fetched once and kept byte-exact under private persistent storage `raw/`):

- `adilet`: acts of the Adilet register (`old.adilet.zan.kz`, Kazakh version) dated on or after
  2026-04-01, i.e. after the LegalRAG release (2026-03-10) and every earlier Adilet-derived corpus.
  Official documents are excluded from copyright (Law of the Republic of Kazakhstan on Copyright and
  Related Rights, art. 8). Acts about private persons (awards, citizenship, pardons) are dropped.
  Acts whose text names companies (legal forms ЖШС/АҚ/…) form the business-subject domain.
- `govkz`: Kazakh press releases of state bodies from their public gov.kz RSS feeds (reports of
  events and facts of an informational character, art. 8). Evaluation only; never deployable
  training without a separate rights decision.
- `wiki`: Kazakh Wikipedia articles of organization categories (CC BY-SA 4.0) at a pinned revision.
  Articles created by bots, edited with the Content Translation tool, or edited by fewer than two
  human accounts are dropped (machine-translation and template guard, QR-02).

Commands (text never leaves private storage; receipts carry counts and hashes only, QR-04):

    python evaluation/kk_fresh_intake.py collect-adilet --store DIR [--pages 12]
    python evaluation/kk_fresh_intake.py collect-govkz --store DIR
    python evaluation/kk_fresh_intake.py collect-wiki --store DIR
    python evaluation/kk_fresh_intake.py build --store DIR --receipt docs/quality/.../intake.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

INTAKE = "kk-fresh-intake.v2"
USER_AGENT = "PrivacyGuard-research/1.0 (offline recognition evaluation)"
CUTOFF = date(2026, 4, 1)
POOL_LIMIT = 30_000  # characters of whole leading paragraphs kept per document (long annex tables)
ADILET = "https://old.adilet.zan.kz"
WIKI_API = "https://kk.wikipedia.org/w/api.php"
GOVKZ_RSS = "https://www.gov.kz/api/v1/public/rss/{entity}/news/kk"

# Queries that reach administrative acts of every kind and acts about companies; results are sorted
# newest first, so the date cutoff ends each query.
ADILET_QUERIES = (
    "жауапкершілігі шектеулі серіктестігі", "акционерлік қоғамы", "мемлекеттік коммуналдық кәсіпорны",
    "шаруашылық жүргізу құқығындағы", "сенімгерлік басқаруға", "мемлекеттік-жекешелік әріптестік",
    "концессия", "тарифтер", "әкімдігінің қаулысы", "мәслихатының шешімі", "министрінің бұйрығы",
    "Үкіметінің қаулысы", "мемлекеттік мекемесі", "басқармасы", "департаменті", "комитеті",
    "қоғамдық бірлестігі", "қоры", "университеті", "ауруханасы",
)
GOVKZ_ENTITIES = (  # every feed that answered with Kazakh items on 2026-12-17
    "mfa", "economy", "minfin", "energo", "moa", "edu", "sci", "dsm", "mti", "adilet", "kgd", "ecogeo",
    "transport", "enbek", "aktobe", "almobl", "atyrau", "karaganda", "kostanay", "kyzylorda", "mangystau",
    "pavlodar", "sko", "zhambyl", "almaty", "astana", "shymkent", "abay", "ulytau", "ardfm", "stat",
)
WIKI_ROOTS = (
    "Санат:Қазақстан компаниялары", "Санат:Қазақстан банктері", "Санат:Қазақстан ұйымдары",
    "Санат:Қазақстан жоғары оқу орындары", "Санат:Қазақстанның мемлекеттік органдары",
    "Санат:Қазақстан министрліктері", "Санат:Қазақстан қоғамдық ұйымдары",
    "Санат:Қазақстан саяси партиялары", "Санат:Қазақстан БАҚ-тары",
    # v2: organization kinds the 1.30.0 encyclopedia residuals named (international bodies, enterprises,
    # media, cultural institutions); a category that does not exist simply returns no article.
    "Санат:Халықаралық ұйымдар", "Санат:Қазақстан кәсіпорындары", "Санат:Қазақстан газеттері",
    "Санат:Қазақстан театрлары", "Санат:Қазақстан мұражайлары", "Санат:Қазақстан ғылыми-зерттеу институттары",
    "Санат:Қазақстан спорт клубтары", "Санат:Қазақстан мемлекеттік кәсіпорындары",
)
KK_MONTHS = (("қаңтар", 1), ("ақпан", 2), ("наурыз", 3), ("сәуір", 4), ("мамыр", 5), ("маусым", 6),
             ("шілде", 7), ("тамыз", 8), ("қыркүйек", 9), ("қазан", 10), ("қараша", 11), ("желтоқсан", 12))
PRIVATE_SUBJECT = re.compile(
    r"наградта|марапатта|азаматтығ|кешірім|рақымшылық|құрметті азамат|мемлекеттік наградалар|орденімен|медалімен",
    re.IGNORECASE)
LEGAL_FORM_PATTERN = (r"(?<!\p{L})(?:ЖШС|АҚ|ЖАҚ|ҰАҚ|ТОО|АО)(?!\p{L})"
                      r"|жауапкершілігі шектеулі серіктестіг|акционерлік қоғам")
KK_LETTERS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
KK_FUNCTION = frozenset("және мен бен пен бойынша туралы үшін осы бұл оның олар сондай-ақ жылғы мен".split())
RU_FUNCTION = frozenset("и в на с по для от что не к из о при или как это который также года".split())
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
BOT_USER = re.compile(r"bot\b|бот\b", re.IGNORECASE)
MT_TAGS = frozenset({"contenttranslation", "contenttranslation-v2", "sectiontranslation"})

import regex  # noqa: E402  (Unicode classes; a runtime dependency)

LEGAL_FORM = regex.compile(LEGAL_FORM_PATTERN)


# --- fetching ---------------------------------------------------------------------------------

class Fetcher:
    """Polite HTTP GET that keeps every response byte-exact under `raw/` by its record name."""

    def __init__(self, store: Path, delay: float = 0.6):
        self.raw = store / "raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.delay = delay
        self._last = 0.0

    def get(self, url: str, record: str | None = None, *, retries: int = 5) -> bytes:
        path = self.raw / record if record else None
        if path is not None and path.is_file():
            return path.read_bytes()
        for attempt in range(retries):
            wait = self.delay - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=60) as response:
                    data = response.read()
                break
            except urllib.error.HTTPError as exc:  # a rate limit is honoured, never hammered
                if attempt == retries - 1:
                    raise
                after = exc.headers.get("Retry-After") if exc.code in (429, 503) else None
                time.sleep(min(float(after), 120.0) + 1 if after and after.isdigit() else 2 + 3 * attempt)
            except Exception:  # noqa: BLE001 - network faults retried, then surfaced
                if attempt == retries - 1:
                    raise
                time.sleep(2 + 3 * attempt)
        if path is not None:
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)
        return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean(text: str) -> str:
    text = html.unescape(text).replace("\xa0", " ").replace("​", "")
    return re.sub(r"[ \t\f\v]+", " ", text).strip()


def _html_paragraphs(fragment: str) -> list[str]:
    fragment = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</h[1-6]>|</li>|</div>", "\n", fragment)
    fragment = re.sub(r"(?i)</td>|</th>", " \t ", fragment)
    text = re.sub(r"<[^>]+>", " ", fragment)
    lines = []
    for line in html.unescape(text).replace("\xa0", " ").split("\n"):
        line = _clean(line.replace("\t", " "))
        if line and any(ch.isalpha() for ch in line):
            lines.append(line)
    return lines


def _kk_date(text: str) -> date | None:
    match = re.search(r"(20\d\d) жылғы (\d{1,2}) ([а-яәғқңөұүһі]+)", text.casefold())
    if not match:
        return None
    for stem, number in KK_MONTHS:
        if match.group(3).startswith(stem):
            try:
                return date(int(match.group(1)), number, int(match.group(2)))
            except ValueError:
                return None
    return None


# --- Adilet -----------------------------------------------------------------------------------

_POST = re.compile(r'<h4 class="post_header">.*?<a href="/kaz/docs/([A-Za-z0-9_]+)">(.*?)</a>.*?</h4>'
                   r'.*?<p>(.*?)</p>', re.S)


def adilet_type(subtitle: str) -> str:
    low = subtitle.casefold()
    if "мәслихат" in low:
        return "maslikhat"
    if "әкімдігі" in low:
        return "akimat"
    if "әкімінің" in low:
        return "akim"
    if "үкіметінің" in low:
        return "government"
    if "бұйрығы" in low or "министр" in low or "төрағасының" in low:
        return "ministerial"
    return "other"


def collect_adilet(store: Path, pages: int, after: date | None = None) -> dict:
    """Acts dated on or after CUTOFF (v1), or after `after` (a later intake: only acts newer than the
    newest act of every earlier intake can be fresh)."""
    cutoff = CUTOFF if after is None else after
    fetcher = Fetcher(store)
    found: dict[str, dict] = {}
    stats = Counter()
    for query in ADILET_QUERIES:
        for page in range(1, pages + 1):
            url = (f"{ADILET}/kaz/search/docs/fulltext={urllib.parse.quote(query)}"
                   f"&sort_field=dt&sort_desc=true&page={page}")
            body = fetcher.get(url).decode("utf-8", "replace")
            serp = body[body.find('<div class="serp">'):]
            posts = _POST.findall(serp)
            if not posts:
                break
            older = 0
            for act, title, subtitle in posts:
                subtitle = _clean(re.sub(r"<[^>]+>", " ", subtitle))
                when = _kk_date(subtitle)
                stats["listed"] += 1
                if when is None or when < cutoff or (after is not None and when <= after):
                    older += 1
                    continue
                found.setdefault(act, {"act": act, "title": _clean(re.sub(r"<[^>]+>", " ", title)),
                                       "subtitle": subtitle, "date": when.isoformat()})
            if older == len(posts):
                break
    documents = []
    for act, meta in sorted(found.items()):
        record = f"adilet-{act.lower()}.html"
        try:
            data = fetcher.get(f"{ADILET}/kaz/docs/{act}", record)
        except Exception:  # noqa: BLE001
            stats["fetch_failed"] += 1
            continue
        page = data.decode("utf-8", "replace")
        start, end = page.find("<article>"), page.find("</article>")
        if start < 0 or end < 0:
            stats["no_article"] += 1
            continue
        body = _html_paragraphs(page[start:end])
        segments = [meta["title"], meta["subtitle"], *body]
        documents.append({
            "source": "adilet", "document_id": f"kkf-adilet-{act.lower()}", "source_record": record,
            "source_sha256": _sha(data), "url": f"{ADILET}/kaz/docs/{act}", "date": meta["date"],
            "act_type": adilet_type(meta["subtitle"]), "title": meta["title"], "segments": segments,
        })
    _write_jsonl(store / "collected-adilet.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


# --- gov.kz -----------------------------------------------------------------------------------

_ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _tag(item: str, name: str) -> str:
    match = re.search(rf"<{name}>(.*?)</{name}>", item, re.S)
    return match.group(1) if match else ""


def collect_govkz(store: Path) -> dict:
    fetcher = Fetcher(store)
    documents, stats = [], Counter()
    for entity in GOVKZ_ENTITIES:
        try:
            feed = fetcher.get(GOVKZ_RSS.format(entity=entity)).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            stats["feed_failed"] += 1
            continue
        for raw_item in _ITEM.findall(feed):
            link = html.unescape(_tag(raw_item, "link"))
            match = re.search(r"/details/(\d+)", link)
            if not match:
                continue
            news_id = match.group(1)
            record = f"govkz-{entity}-{news_id}.xml"
            data = ("<item>" + raw_item + "</item>").encode("utf-8")
            path = fetcher.raw / record
            if not path.is_file():
                path.write_bytes(data)
            data = path.read_bytes()
            title = _clean(html.unescape(_tag(raw_item, "title")))
            body = _html_paragraphs(html.unescape(_tag(raw_item, "description")))
            try:
                published = parsedate_to_datetime(_tag(raw_item, "pubDate")).date().isoformat()
            except (TypeError, ValueError):
                published = None
            documents.append({
                "source": "govkz", "document_id": f"kkf-govkz-{entity}-{news_id}", "source_record": record,
                "source_sha256": _sha(data), "url": link, "date": published, "entity": entity,
                "title": title, "segments": [title, *body],
            })
            stats["items"] += 1
    _write_jsonl(store / "collected-govkz.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


# --- Kazakh Wikipedia -------------------------------------------------------------------------

def _wiki(fetcher: Fetcher, record: str | None = None, **params) -> dict:
    params.update(format="json", formatversion="2")
    return json.loads(fetcher.get(WIKI_API + "?" + urllib.parse.urlencode(params), record))


def collect_wiki(store: Path, depth: int = 2, limit: int = 200, delay: float = 1.0) -> dict:
    fetcher = Fetcher(store, delay=delay)
    stats = Counter()
    seen_cats, titles = set(), {}
    frontier = [(root, 0) for root in WIKI_ROOTS]
    while frontier:
        category, level = frontier.pop(0)
        if category in seen_cats:
            continue
        seen_cats.add(category)
        cont = {}
        while True:
            try:
                answer = _wiki(fetcher, action="query", list="categorymembers", cmtitle=category,
                               cmlimit="500", cmtype="page|subcat", **cont)
            except Exception:  # noqa: BLE001
                stats["category_failed"] += 1
                break
            for member in answer.get("query", {}).get("categorymembers", []):
                if member["ns"] == 14 and level < depth:
                    frontier.append((member["title"], level + 1))
                elif member["ns"] == 0:
                    titles.setdefault(member["title"], category)
            if "continue" not in answer:
                break
            cont = {"cmcontinue": answer["continue"]["cmcontinue"]}
    stats["categories"] = len(seen_cats)
    stats["candidate_titles"] = len(titles)
    # Batch screen: article length and number of registered human contributors (50 pages a call).
    screened = []
    names = sorted(titles)
    for begin in range(0, len(names), 50):
        try:
            answer = _wiki(fetcher, action="query", prop="info|contributors", titles="|".join(names[begin:begin + 50]),
                           pclimit="max")
        except Exception:  # noqa: BLE001
            stats["screen_failed"] += 1
            continue
        for page in answer.get("query", {}).get("pages", []):
            people = [c["name"] for c in page.get("contributors", []) if not BOT_USER.search(c["name"])]
            if page.get("missing") or page.get("length", 0) < 2500:
                stats["short_or_missing"] += 1
            elif len(people) + page.get("anoncontributors", 0) < 2:
                stats["single_editor"] += 1
            else:
                screened.append(page["title"])
    stats["screened"] = len(screened)
    screened.sort(key=lambda t: hashlib.sha256(f"{INTAKE}:{t}".encode()).hexdigest())

    def examine(title: str) -> tuple[str, dict | None]:
        """Creation and latest revisions of one article: (outcome, document or None)."""
        worker = fetcher
        try:
            revs = _wiki(worker, action="query", prop="revisions", titles=title, rvprop="ids|user|tags|timestamp",
                         rvlimit="50", rvdir="newer")
            latest = _wiki(worker, action="query", prop="revisions", titles=title, rvprop="ids|tags|timestamp",
                           rvlimit="1")
        except Exception:  # noqa: BLE001
            return "revisions_failed", None
        page = revs["query"]["pages"][0]
        history = page.get("revisions") or []
        last = (latest["query"]["pages"][0].get("revisions") or [None])[0]
        if not history or last is None:
            return "no_history", None
        if BOT_USER.search(history[0].get("user", "")):
            return "bot_created", None
        if any(MT_TAGS & set(r.get("tags", ())) for r in history + [last]):
            return "content_translation", None
        revid = last["revid"]
        record = f"kkwiki-{page['pageid']}-{revid}.json"
        try:
            data = worker.get(WIKI_API + "?" + urllib.parse.urlencode({
                "action": "query", "prop": "extracts", "explaintext": "1", "revids": str(revid),
                "format": "json", "formatversion": "2"}), record)
        except Exception:  # noqa: BLE001
            return "extract_failed", None
        extract = (json.loads(data)["query"]["pages"][0].get("extract") or "")
        lines = [_clean(line) for line in extract.split("\n")]
        lines = [line for line in lines if line and not re.fullmatch(r"=+ .* =+", line)]
        if sum(len(line) for line in lines) < 600:
            return "too_short", None
        return "kept", {
            "source": "wiki", "document_id": f"kkf-wiki-{page['pageid']}", "source_record": record,
            "source_sha256": _sha(data), "url": f"https://kk.wikipedia.org/w/index.php?oldid={revid}",
            "date": last["timestamp"][:10], "category": titles[title], "title": title,
            "segments": [title, *lines],
        }

    from concurrent.futures import ThreadPoolExecutor

    documents = []
    with ThreadPoolExecutor(max_workers=1) as pool:  # one request at a time (Wikimedia rate limits)
        for begin in range(0, len(screened), 40):
            if len(documents) >= limit:
                break
            for outcome, doc in pool.map(examine, screened[begin:begin + 40]):
                stats[outcome] += 1
                if doc is not None and len(documents) < limit:
                    documents.append(doc)
            _write_jsonl(store / "collected-wiki.jsonl", documents)
            print(f"wiki: {begin + 40} examined, {len(documents)} kept", flush=True)
    _write_jsonl(store / "collected-wiki.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


def wiki_from_raw(store: Path) -> dict:
    """Documents of every Wikipedia extract already kept under `raw/`. An extract is fetched only
    after its article passed the bot, Content Translation and editor screens, so each one is an
    admitted article at its pinned revision (used when the API rate limit stops a collection)."""
    documents, stats = [], Counter()
    for path in sorted((store / "raw").glob("kkwiki-*.json")):
        data = path.read_bytes()
        page = json.loads(data)["query"]["pages"][0]
        lines = [_clean(line) for line in (page.get("extract") or "").split("\n")]
        lines = [line for line in lines if line and not re.fullmatch(r"=+ .* =+", line)]
        if sum(len(line) for line in lines) < 600:
            stats["too_short"] += 1
            continue
        revid = path.stem.rsplit("-", 1)[1]
        documents.append({
            "source": "wiki", "document_id": f"kkf-wiki-{page['pageid']}", "source_record": path.name,
            "source_sha256": _sha(data), "url": f"https://kk.wikipedia.org/w/index.php?oldid={revid}",
            "date": None, "category": None, "title": page["title"], "segments": [page["title"], *lines],
        })
    unique = {d["document_id"]: d for d in documents}  # the latest kept revision of a page
    documents = sorted(unique.values(), key=lambda d: d["document_id"])
    _write_jsonl(store / "collected-wiki.jsonl", documents)
    stats["collected"] = len(documents)
    return dict(stats)


# --- verification, grouping, leakage, partition ----------------------------------------------

def language_profile(segments: list[str]) -> dict:
    words = WORD.findall(" ".join(segments))
    cyr = [w for w in words if any("а" <= c.lower() <= "я" or c in KK_LETTERS or c.lower() == "ё" for c in w)]
    lat = [w for w in words if all("a" <= c.lower() <= "z" for c in w)]
    low = [w.casefold() for w in cyr]
    n = max(len(words), 1)
    return {
        "words": len(words),
        "kk_letter_word_share": round(sum(1 for w in cyr if KK_LETTERS & set(w)) / max(len(cyr), 1), 4),
        "kk_function_share": round(sum(1 for w in low if w in KK_FUNCTION) / max(len(low), 1), 4),
        "ru_function_share": round(sum(1 for w in low if w in RU_FUNCTION) / max(len(low), 1), 4),
        "latin_share": round(len(lat) / n, 4),
    }


def is_kazakh(profile: dict) -> bool:
    """Kazakh by its own text: Kazakh letters in many words, Kazakh function words, few Russian
    function words and little Latin script (Uzbek and Karakalpak are written in Latin)."""
    return (profile["words"] >= 80 and profile["kk_letter_word_share"] >= 0.20
            and profile["kk_function_share"] >= 0.010 and profile["ru_function_share"] <= 0.015
            and profile["latin_share"] <= 0.15)


def domain_of(doc: dict) -> str:
    if doc["source"] == "wiki":
        return "kk-encyclopedia-organizations"
    if doc["source"] == "govkz":
        return "kk-official-news"
    text = "\n".join(doc["segments"])
    if len(LEGAL_FORM.findall(text)) >= 2:
        return "kk-business-subject-acts"
    return f"kk-admin-{doc['act_type']}"


def _shingles(text: str, n: int = 8) -> set[str]:
    words = [w.casefold() for w in WORD.findall(text)]
    return {" ".join(words[i:i + n]) for i in range(max(len(words) - n + 1, 0))}


_QUOTED_TITLE = re.compile(r"[\"«“]([^\"«»“”]{20,300})[\"»”]")


def near_duplicate_groups(docs: list[dict], share: float = 0.20, jaccard: float = 0.75) -> dict[str, str]:
    """Source groups: documents joined when they share ≥ `share` of the smaller one's non-boilerplate
    8-word shingles, reach token-set Jaccard ≥ `jaccard` (the register's document and lexical
    thresholds), or amend the same base act (same quoted act title of six words or more)."""
    texts = ["\n".join(d["segments"]) for d in docs]
    shingles = [_shingles(t) for t in texts]
    tokens = [frozenset(w.casefold() for w in WORD.findall(t)) for t in texts]
    df = Counter(sh for doc in shingles for sh in doc)
    parent = list(range(len(docs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    owners = defaultdict(list)
    for i, doc in enumerate(shingles):
        for sh in doc:
            if 2 <= df[sh] <= 50:  # formulaic clauses shared by more acts are boilerplate
                owners[sh].append(i)
    shared: Counter[tuple[int, int]] = Counter()
    for members in owners.values():
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                shared[members[x], members[y]] += 1
    for (i, j), count in shared.items():
        smaller = max(1, min(len(shingles[i]), len(shingles[j])))
        if count / smaller >= share:
            union(i, j)
    # Reordered or short documents need not share an 8-gram. A Jaccard match must share
    # a token in both prefixes under a single global order (rare tokens first).
    import math

    frequencies = Counter(word for words in tokens for word in words)
    prefixes = defaultdict(list)
    for i, words in enumerate(tokens):
        length = len(words) - math.ceil(jaccard * len(words)) + 1
        prefix = sorted(words, key=lambda word: (frequencies[word], word))[:length]
        for j in {j for word in prefix for j in prefixes[word]}:
            if min(len(words), len(tokens[j])) < jaccard * max(len(words), len(tokens[j])):
                continue
            if find(i) != find(j) and len(words & tokens[j]) >= jaccard * len(words | tokens[j]):
                union(i, j)
        for word in prefix:
            prefixes[word].append(i)
    families = defaultdict(list)
    for i, d in enumerate(docs):
        for title in _QUOTED_TITLE.findall(d["segments"][0] if d["segments"] else ""):
            if len(title.split()) >= 6:
                families[title.casefold().strip()].append(i)
    for members in families.values():
        for other in members[1:]:
            union(members[0], other)
    members = defaultdict(list)
    for i in range(len(docs)):
        members[find(i)].append(docs[i]["document_id"])
    # A group is named by its smallest document id, so roles do not depend on the pool's order.
    names = {root: min(ids) for root, ids in members.items()}
    return {docs[i]["document_id"]: names[find(i)] for i in range(len(docs))}


def regroup(store: Path, receipt_path: Path) -> dict:
    """Recompute groups and roles of the scanned pool (the scan precedes grouping, so its decisions
    stand) and refresh the grouping fields of the intake receipt."""
    from privacyguard.storage import CloudStorage, resolve_storage_root

    rows = [json.loads(line) for line in (store / "pool.jsonl").read_text(encoding="utf-8").splitlines()]
    context = RegisteredContext.load(CloudStorage(resolve_storage_root(None, repo_root=ROOT)))
    rows = assign_roles(rows, context, defaultdict(Counter))
    _write_jsonl(store / "pool.jsonl", rows)
    summary = json.loads(receipt_path.read_text(encoding="utf-8"))
    sizes = Counter(d["source_group"] for d in rows)
    words = Counter()
    for d in rows:
        words[d["role"]] += d["language_profile"]["words"]
    summary.update({
        "grouping": "shared non-boilerplate 8-word shingles >= 20% of the smaller document, token Jaccard >= 0.75, "
                    "the same quoted base-act title (6+ words), the same publisher, or a rare shared line or shingle",
        "groups": len(sizes), "largest_group": max(sizes.values()), "documents": len(rows),
        "by_domain_role": {f"{d}/{r}": n for (d, r), n in sorted(Counter((x["domain"], x["role"]) for x in rows).items())},
        "pool_sha256": _sha((store / "pool.jsonl").read_bytes()),
        "words_by_role": dict(words),
    })
    receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {k: summary[k] for k in ("groups", "largest_group", "documents", "by_domain_role", "words_by_role")}


def registered_kazakh(registry: dict) -> list[dict]:
    return [item for item in registry["datasets"]
            if item.get("language") in ("kk", "mixed") or "kk" in str(item.get("languages", ""))]


class LongContainment:
    """Share of a pooled document's distinct words found in one learning text of at least as many
    words (|A ∩ B| / |A| ≥ 0.85): the document-level near-duplicate test for long documents. The
    register scan's containment uses the smaller set, so a short learning sentence whose few words
    all occur in a long act marks the act; this test reads the act's side only."""

    def __init__(self, threshold: float):
        self.threshold = threshold
        self.tokens: list[frozenset[str]] = []
        self.ids: list[str] = []
        self.sh5: dict[str, list[int]] = defaultdict(list)
        self.flagged: dict[str, tuple[str, float]] = {}

    @staticmethod
    def _words(text: str) -> list[str]:
        import real_data
        return real_data._words(real_data.normalized(text))

    def add(self, doc_id: str, text: str) -> None:
        words = self._words(text)
        index = len(self.ids)
        self.ids.append(doc_id)
        self.tokens.append(frozenset(words))
        for i in range(0, max(len(words) - 4, 0), 3):  # sampled 5-word shingles find candidates
            self.sh5[" ".join(words[i:i + 5])].append(index)

    def scan(self, owner: str, text: str) -> None:
        words = self._words(text)
        if len(words) < 100:
            return
        shared: Counter[int] = Counter()
        for i in range(len(words) - 4):
            for index in self.sh5.get(" ".join(words[i:i + 5]), ()):
                shared[index] += 1
        if not shared:
            return
        other = frozenset(words)
        for index, count in shared.items():
            if count < 3:
                continue
            mine = self.tokens[index]
            share = len(mine & other) / max(len(mine), 1)
            if share >= self.threshold and share > self.flagged.get(self.ids[index], ("", 0.0))[1]:
                self.flagged[self.ids[index]] = (owner, round(share, 4))


def leakage_scan(docs: list[dict], storage, store: Path) -> tuple[dict[str, str], list[dict]]:
    """Every pooled document against every registered Kazakh entry (any role) and the withdrawn
    Kazakh releases kept in storage. Returns the strongest decision per document."""
    import real_data
    from real_data import ContaminationScan

    import provenance

    registry = real_data.load_registry()
    scan = ContaminationScan()
    longc = LongContainment(provenance.LEAKAGE_POLICY["near_duplicate_containment"])
    keys = {}
    for doc in docs:
        text = "\n".join(doc["segments"])
        scan.add(text)
        longc.add(doc["document_id"], text)
        keys[doc["document_id"]] = ContaminationScan.key(text)

    def stream(owner, item, data, part=None):
        for text, _ in real_data.iter_samples(item, data, part):
            longc.scan(owner, text)
    sources = []
    for item in registered_kazakh(registry):
        data = real_data.fetch(item, None, storage=storage)
        parts = real_data.parts(item) if item.get("split") else [None]
        if item.get("quarantined_corrupt_source"):
            # A quarantined truncated source is read up to its last complete record (best effort);
            # the act-date cutoff independently keeps fresh acts out of it.
            count = 0
            try:
                for text, _ in real_data.PARSERS[item["format"]](data):
                    scan.scan(f"{item['id']}/{item['role']}", text)
                    longc.scan(f"{item['id']}/{item['role']}", text)
                    count += 1
            except Exception as exc:  # noqa: BLE001 - recorded, not hidden
                sources.append({"id": item["id"], "sha256": item.get("sha256"), "quarantined_corrupt_source": True,
                                "texts_read": count, "stopped": type(exc).__name__})
            else:
                sources.append({"id": item["id"], "sha256": item.get("sha256"), "quarantined_corrupt_source": True,
                                "texts_read": count})
            del data
            print(f"scan: {item['id']} quarantined, {count} texts read", flush=True)
            continue
        for part in parts:
            scan.scan_source(item, part, data)
            stream(f"{item['id']}/{part or item['role']}", item, data, part)
        sources.append({"id": item["id"], "sha256": item.get("sha256"), "parts": [p or item["role"] for p in parts]})
        del data
        print(f"scan: {item['id']} ({scan.learning_texts} texts)", flush=True)
    withdrawn_root = Path(storage.root) / "datasets" / "processed"
    for name in ("kk-diverse-ai-v1-training.jsonl", "kk-diverse-ai-v1-development.jsonl",
                 "kk-diverse-ai-v1-held_out.jsonl", "kk-legal-person-ai-v1-release.jsonl"):
        path = withdrawn_root / name
        if not path.is_file():
            continue
        count = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            scan.scan(f"withdrawn:{name}", "\n".join(row["document"]["segments"]))
            longc.scan(f"withdrawn:{name}", "\n".join(row["document"]["segments"]))
            count += 1
        sources.append({"id": f"withdrawn:{name}", "sha256": _sha(path.read_bytes()), "texts": count})
    decisions = scan.complete()
    if scan.state != "complete":
        raise SystemExit("leakage scan incomplete: " + json.dumps(scan.incomplete_sources)[:400])
    words = {doc["document_id"]: len(LongContainment._words("\n".join(doc["segments"]))) for doc in docs}
    out = {}
    for doc_id, key in keys.items():
        kind, _owners = decisions.get(key, ("clean", []))
        if kind == "near_duplicate_containment" and words[doc_id] >= 100:
            # Long document: only the document-side containment decides (see LongContainment).
            kind = "near_duplicate_containment_long" if doc_id in longc.flagged else "short_learning_text_contained"
        elif kind == "clean" and doc_id in longc.flagged:
            kind = "near_duplicate_containment_long"
        out[doc_id] = kind
    return out, sources


def _bucket(group: str) -> int:
    return int(hashlib.sha256(f"{INTAKE}:{group}".encode()).hexdigest(), 16) % 100


def role_of(group: str, source: str) -> str:
    """70/15/15 by source group; gov.kz press releases are evaluation only (50/50)."""
    bucket = _bucket(group)
    if source == "govkz":
        return "development" if bucket < 50 else "confirmation"
    return "training" if bucket < 70 else ("development" if bucket < 85 else "confirmation")


# --- document independence (kk-fresh-intake.v2) ---------------------------------------------
#
# The 1.30.0 intake passed the sample-level scan, yet the register-wide document audit kept only
# 19 of 40 confirmation documents eligible: distinct acts of one publisher repeat its headings,
# signature blocks and organization names, so a confirmation act shared entity-bearing lines with
# training acts of the same intake and with older Adilet releases. Before annotation there are no
# mentions to tell entity context from formula, so v2 treats every rare shared line or shingle as
# entity context (the register's `entity_context_max_df` rule applied conservatively), keeps a
# publisher's documents in one role, keeps publishers already learned from out of evaluation and
# publishers already evaluated out of training, and verifies the annotated releases with the
# register's own `real_data.document_leakage` before they are registered (`verify-releases`).

_PUBLISHER = re.compile(
    r"([^\d\n«»\"]{4,160}?)\s+(?:\d{4}\s+жылғы|\d{1,2}\s+\S+\s+\d{4}|№)", re.IGNORECASE)
_GENITIVE = re.compile(r"(?:ның|нің|дың|дің|тың|тің)$")


def publisher_key(text: str) -> str | None:
    """The issuing body named before the date or number of an act («Қостанай облысы әкімдігінің
    2026 жылғы ... қаулысы» → «қостанай облысы әкімдігі»), or None."""
    match = _PUBLISHER.search(text)
    if match is None:
        return None
    words = [w.casefold() for w in WORD.findall(match.group(1))][-8:]
    if len(words) < 2:
        return None
    words[-1] = _GENITIVE.sub("", words[-1])
    return " ".join(words)


def publisher_of(doc: dict) -> str | None:
    if doc.get("source") == "govkz":
        return f"govkz:{doc.get('entity')}"
    if doc.get("source") == "wiki":
        return None
    for segment in doc["segments"][:4]:
        key = publisher_key(segment)
        if key:
            return key
    return None


def _context_keys(text: str) -> set[str]:
    """Substantive normalized lines and 8-word shingles of a document (the register's units)."""
    import real_data

    keys = set()
    whole = real_data.normalized(text)
    words = whole.split()
    for line in {real_data.normalized(ln) for ln in text.splitlines()}:
        if len(line.split()) >= real_data.MIN_LINE_MATCH_WORDS:
            keys.add("L:" + line)
    keys.update("S:" + " ".join(words[i:i + 8]) for i in range(len(words) - 7))
    return keys


class RegisteredContext:
    """Document frequencies of the context keys of every registered Kazakh document release, and the
    publishers of its learning (training) and protected (every other) documents."""

    def __init__(self):
        self.df: Counter[str] = Counter()
        self.protected_df: Counter[str] = Counter()
        self.publishers: dict[str, set[str]] = defaultdict(set)
        self.documents = 0
        self.sources: list[dict] = []

    def add(self, item_id: str, role: str, segments: list[str]) -> None:
        self.documents += 1
        protected = role != "training"
        for key in _context_keys("\n".join(segments)):
            self.df[key] += 1
            if protected:
                self.protected_df[key] += 1
        publisher = publisher_of({"segments": segments})
        if publisher:
            self.publishers[publisher].add("protected" if protected else "training")

    def shared_rare(self, segments: list[str]) -> int:
        """Rare (df ≤ entity_context_max_df) non-boilerplate keys shared with registered documents."""
        return sum(self.shared_rare_by_role(segments).values())

    def shared_rare_by_role(self, segments: list[str]) -> dict[str, int]:
        """Rare shared keys by the role of the registered documents holding them: context shared only
        with learning documents keeps a new document in training (it would leak into evaluation, not
        out of it); context shared with a protected or development document excludes it entirely."""
        import provenance

        limit = provenance.LEAKAGE_POLICY["entity_context_max_df"]
        counts = Counter()
        for key in _context_keys("\n".join(segments)):
            if 0 < self.df.get(key, 0) <= limit:
                counts["protected" if self.protected_df.get(key, 0) else "training"] += 1
        return dict(counts)

    @classmethod
    def load(cls, storage) -> "RegisteredContext":
        import annotation
        import real_data

        context = cls()
        seen = set()  # one document re-annotated in several releases of a family counts once
        for item in registered_kazakh(real_data.load_registry()):
            if item["format"] not in annotation.DOCUMENT_FORMATS:
                continue
            data = real_data.fetch(item, None, storage=storage)
            samples = real_data.registered_samples(item, data)
            for doc, role in zip(samples, real_data.partition(item, samples)):
                identity = (item.get("release_family") or item["id"], doc.document_id)
                if identity in seen:
                    continue
                seen.add(identity)
                context.add(item["id"], role, [segment.text for segment in doc.segments])
            context.sources.append({"id": item["id"], "sha256": item["sha256"], "documents": len(samples)})
        return context


def independence_groups(docs: list[dict], base: dict[str, str]) -> dict[str, str]:
    """Near-duplicate groups (`base`) joined by publisher and by rare shared context inside the pool:
    two documents that share a line or shingle no third pooled document has end in one role."""
    import provenance

    limit = provenance.LEAKAGE_POLICY["entity_context_max_df"]
    ids = [d["document_id"] for d in docs]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate document id in intake")
    parent = {i: i for i in ids}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_base = defaultdict(list)
    for doc in docs:
        by_base[base[doc["document_id"]]].append(doc["document_id"])
        for field in ("source_group", "source_record", "source_sha256"):
            if doc.get(field):
                by_base[(field, doc[field])].append(doc["document_id"])
    by_publisher = defaultdict(list)
    owners = defaultdict(list)
    for doc in docs:
        publisher = publisher_of(doc)
        if publisher:
            by_publisher[publisher].append(doc["document_id"])
        for key in _context_keys("\n".join(doc["segments"])):
            owners[key].append(doc["document_id"])
    for members in list(by_base.values()) + list(by_publisher.values()):
        for other in members[1:]:
            union(members[0], other)
    for members in owners.values():
        if 2 <= len(members) <= limit + 1:
            for other in members[1:]:
                union(members[0], other)
    names = defaultdict(list)
    for i in ids:
        names[find(i)].append(i)
    first = {root: min(members) for root, members in names.items()}
    return {i: first[find(i)] for i in ids}


def constrained_role(group: str, source: str, publishers: set[str], context: RegisteredContext,
                     learned: bool = False) -> str | None:
    """`role_of`, except that a group whose publisher (or rare context, `learned`) was learned from
    stays in training, a group whose publisher was evaluated stays out of training, and a group in
    both is dropped (None)."""
    seen = set().union(*(context.publishers.get(p, set()) for p in publishers)) if publishers else set()
    if learned:
        seen = seen | {"training"}
    role = role_of(group, source)
    if seen == {"training", "protected"}:
        return None
    if "training" in seen:
        return "training" if source != "govkz" else None
    if "protected" in seen and role == "training":
        return "development" if _bucket(group) % 2 == 0 else "confirmation"
    return role


def assign_roles(clean: list[dict], context: RegisteredContext, stats) -> list[dict]:
    """Source groups (near duplicates, publishers, rare shared context) and their constrained roles."""
    groups = independence_groups(clean, near_duplicate_groups(clean))
    members = defaultdict(list)
    for doc in clean:
        members[groups[doc["document_id"]]].append(doc)
    rows = []
    for group, docs_of_group in members.items():
        name = "kkf-g-" + hashlib.sha256(group.encode()).hexdigest()[:16]
        publishers = {p for p in map(publisher_of, docs_of_group) if p}
        sources_of_group = {d["source"] for d in docs_of_group}
        role = constrained_role(name, "govkz" if "govkz" in sources_of_group else "adilet", publishers, context,
                                learned=any(d.get("learned_context") for d in docs_of_group))
        if role is None:
            for doc in docs_of_group:
                stats[doc["source"]]["publisher_learned_and_evaluated"] += 1
            continue
        for doc in docs_of_group:
            doc["source_group"], doc["role"], doc["publisher"] = name, role, publisher_of(doc)
            rows.append(doc)
    rows.sort(key=lambda d: d["document_id"])
    return rows


def candidate_sample_exclusions(extra, registry, storage, models):
    """Apply the sample scan before admitting protected releases, including short containment.

    Document grouping alone misses a short learning sentence inside a longer news item.
    No origin exemption applies when claiming new, unseen confirmation material.
    """
    import provenance
    import real_data

    protected = [(item, docs) for item, docs, _ in extra if item["role"] in real_data.PROTECTED_ROLES]
    if not protected:
        return {}
    scan = real_data.ContaminationScan()
    keys = defaultdict(list)
    for item, docs in protected:
        for doc in docs:
            text, spans = real_data.evaluated_sample(item, doc)
            scan.add(text, spans)
            keys[item["id"]].append(scan.key(text))
    exposure, digests = set(), set()
    for model in models["models"]:
        if model["status"] == "production":
            exposure.update(provenance.lineage_exposure(model["id"], models, include_test=True))
            for artifact in model["artifacts"]:
                digest = artifact.get("digest") or artifact.get("sha256")
                if digest:
                    digests.add(digest)
    for item, part in real_data.learning_parts(registry, digests, model_exposure=exposure):
        scan.scan_source(item, part, real_data.fetch(item, None, storage=storage))
    for item, docs, _ in extra:
        if item["role"] in real_data.LEARNING_ROLES:
            for doc in docs:
                scan.scan(item["id"] + "/" + item["role"], real_data.evaluated_sample(item, doc)[0])
    scan.complete()
    decisions = scan.decisions()
    return {name: dict(Counter(kind for key in values
                               if real_data.excludes(kind := decisions.get(key, (None,))[0])))
            for name, values in keys.items()}


def verify_releases(candidates: list[tuple[Path, str, str]], *, legacy: bool = True) -> dict:
    """The register's document policy (`real_data.document_leakage`, entity context included) over
    every registered entry plus annotated candidate releases (path, format, role) not yet registered.
    Require zero document conflicts and zero protected sample exclusions. A partial scan is diagnostic."""
    import annotation
    import real_data
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    registry = real_data.load_registry()
    loaded = [(item, samples, roles) for item, samples, roles in real_data.streamed_parts(registry, None, storage)
              if item["format"] in annotation.DOCUMENT_FORMATS]
    base = real_data.document_leakage(iter(loaded))
    extra, names = [], {}
    if not candidates or len({path.stem for path, _, _ in candidates}) != len(candidates):
        raise ValueError("candidate names must be unique and nonempty")
    for path, fmt, role in candidates:
        if role not in {"training", "development", "reference", "held_out"} or fmt not in annotation.DOCUMENT_FORMATS:
            raise ValueError("unsupported candidate role or format")
        data = path.read_bytes()
        samples = list(annotation.release_rows(data, fmt))
        if not samples or len({doc.document_id for doc in samples}) != len(samples):
            raise ValueError("empty candidate or duplicate document id")
        item = {"id": f"candidate-{path.stem}", "format": fmt, "role": role, "sha256": annotation.digest(data),
                "language": "kk", "labels": {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}}
        extra.append((item, samples, [role] * len(samples)))
        names[item["id"]] = {"path": path.name, "sha256": item["sha256"], "role": role, "documents": len(samples)}
    with_candidates = real_data.document_leakage(iter(loaded + extra))

    def entries():
        yield from loaded
        yield from extra
        for item, samples, roles in real_data.streamed_parts(registry, None, storage):
            if item["format"] not in annotation.DOCUMENT_FORMATS:
                yield item, samples, roles
    # Legacy (sentence) sources add whole-text and line matches against the candidate documents.
    blocked = real_data.document_leakage(entries()) if legacy else with_candidates
    report = {"tool": "kk_fresh_intake.py verify-releases", "intake": INTAKE,
              "scan_version": __import__("provenance").LEAKAGE_POLICY["scan_version"],
              "legacy_sources": legacy, "candidates": {}, "registered_newly_blocked": {}}
    for owner in with_candidates - base:
        item_id, role, _ = owner
        if item_id in names:
            continue
        key = f"{item_id}/{role}"
        report["registered_newly_blocked"][key] = report["registered_newly_blocked"].get(key, 0) + 1
    exclusions = candidate_sample_exclusions(
        extra, registry, storage, json.loads((ROOT / "evaluation/models.json").read_bytes())) if legacy else {}
    for item_id, meta in names.items():
        hit = Counter(role for owner_id, role, _ in blocked if owner_id == item_id)
        report["candidates"][meta["path"]] = {**meta, "blocked": sum(hit.values()),
                                             "sample_exclusions": exclusions.get(item_id, {})}
    report["admissible"] = (legacy and not any(exclusions.values())
                            and all(v["blocked"] == 0 for v in report["candidates"].values())
                            and not report["registered_newly_blocked"])
    return report


_KZ_TAG = re.compile(r'lang=(?:&quot;|")(?:KZ|KK|kk-KZ)\b|mso-ansi-language:\s*(?:KZ|KK)', re.IGNORECASE)
_OTHER_TAG = re.compile(r'lang=(?:&quot;|")(?:RU|EN-US|EN)\b|mso-ansi-language:\s*(?:RU|EN)', re.IGNORECASE)


def authoring_tag(raw: bytes) -> str:
    """Language the press office's editor tagged the text with (MS Word markup): a Kazakh tag and no
    other is the only accepted authoring evidence for a press release (translation guard, QR-02)."""
    text = raw.decode("utf-8", "replace")
    if _KZ_TAG.search(text) and not _OTHER_TAG.search(text):
        return "kk"
    return "unverified"


def build(store: Path, receipt_path: Path | None) -> dict:
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    collected = []
    for name in ("collected-adilet.jsonl", "collected-govkz.jsonl", "collected-wiki.jsonl"):
        path = store / name
        if path.is_file():
            collected += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    stats = defaultdict(Counter)
    kept, seen_text = [], set()
    for doc in collected:
        src = doc["source"]
        stats[src]["collected"] += 1
        raw = store / "raw" / doc["source_record"]
        if not raw.is_file() or _sha(raw.read_bytes()) != doc["source_sha256"]:
            stats[src]["raw_checksum_failed"] += 1
            continue
        title = doc.get("title", "")
        if src == "govkz":
            doc["authoring_tag"] = authoring_tag(raw.read_bytes())
            if doc["authoring_tag"] != "kk":
                stats[src]["authoring_language_unverified"] += 1
                continue
        if src == "adilet" and PRIVATE_SUBJECT.search(title):
            stats[src]["private_subject"] += 1
            continue
        doc["language_profile"] = profile = language_profile(doc["segments"])
        if not is_kazakh(profile):
            stats[src]["not_kazakh_text"] += 1
            continue
        text = "\n".join(doc["segments"])
        digest = _sha(re.sub(r"\s+", " ", text.casefold()).encode())
        if digest in seen_text:
            stats[src]["exact_duplicate"] += 1
            continue
        seen_text.add(digest)
        doc["domain"] = domain_of(doc)
        doc["segments"], doc["truncated"] = _prefix(doc["segments"], POOL_LIMIT)
        stats[src]["truncated_to_limit"] += doc["truncated"]
        kept.append(doc)
    decisions, sources = leakage_scan(kept, storage, store)
    context = RegisteredContext.load(storage)
    clean = []
    for doc in kept:
        kind = decisions[doc["document_id"]]
        stats[doc["source"]][f"scan:{kind}"] += 1
        if kind not in ("clean", "line_normalized_boilerplate", "shingle_8_boilerplate", "short_learning_text_contained"):
            continue
        shared = context.shared_rare_by_role(doc["segments"])
        if shared.get("protected") or (shared and doc["source"] == "govkz"):
            # A rare line or shingle shared with a registered evaluation or development document would
            # make one of the two ineligible under the register's entity-context rule (v2: before
            # annotation, every shared rare line counts as entity context).
            stats[doc["source"]]["registered_rare_context"] += 1
            continue
        if shared:
            doc["learned_context"] = True  # shares context with learning text only: training role
            stats[doc["source"]]["registered_rare_context_learning_only"] += 1
        clean.append(doc)
    rows = assign_roles(clean, context, stats)
    _write_jsonl(store / "pool.jsonl", rows)
    by_role = Counter((d["domain"], d["role"]) for d in rows)
    summary = {
        "intake": INTAKE,
        "cutoff_adilet": CUTOFF.isoformat(),
        "sources": {k: dict(v) for k, v in stats.items()},
        "leakage_scan": {"scan_version": __import__("provenance").LEAKAGE_POLICY["scan_version"],
                         "against": sources},
        "independence": {
            "rule": "rare (df <= entity_context_max_df) shared lines and 8-word shingles with registered Kazakh "
                    "document releases exclude a document; publishers, near duplicates and rare shared context "
                    "join documents into one group; learned publishers stay in training, evaluated publishers out of it",
            "registered_documents": context.documents, "registered_sources": context.sources,
            "registered_publishers": len(context.publishers),
            "pool_publishers": len({d.get("publisher") for d in rows if d.get("publisher")}),
        },
        "groups": len({d["source_group"] for d in rows}),
        "documents": len(rows),
        "by_domain_role": {f"{d}/{r}": n for (d, r), n in sorted(by_role.items())},
        "pool_sha256": _sha((store / "pool.jsonl").read_bytes()),
    }
    words = Counter()
    for d in rows:
        words[d["role"]] += d["language_profile"]["words"]
    summary["words_by_role"] = dict(words)
    if receipt_path:
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return summary


R2_DOMAINS = {
    "administrative": lambda d: d.startswith("kk-admin-"),
    "business-subject": lambda d: d == "kk-business-subject-acts",
    "official-news": lambda d: d == "kk-official-news",
    "encyclopedia": lambda d: d == "kk-encyclopedia-organizations",
}


def _prefix(segments: list[str], limit: int) -> tuple[list[str], bool]:
    """Whole leading segments up to `limit` characters (at least two): a complete annotation unit."""
    kept, total = [], 0
    for segment in segments:
        if len(kept) >= 2 and total + len(segment) > limit:
            return kept, True
        kept.append(segment)
        total += len(segment)
    return kept, False


def select(store: Path, role: str, per_domain: int, cohort: str, limit: int = 3500,
           receipt_path: Path | None = None) -> dict:
    """A random, detector-blind subset of one partition for direct two-pass annotation (R2): per
    domain `per_domain` documents of 600+ characters, cut to whole leading paragraphs of at most
    `limit` characters. Writes an annotation inventory (`human_documents_v1`) beside the pool."""
    rows = [json.loads(line) for line in (store / "pool.jsonl").read_text(encoding="utf-8").splitlines()]
    chosen, stats = [], Counter()
    for name, matches in R2_DOMAINS.items():
        candidates = sorted((d for d in rows if d["role"] == role and matches(d["domain"])
                             and sum(map(len, d["segments"])) >= 600),
                            key=lambda d: hashlib.sha256(f"{cohort}:{d['document_id']}".encode()).hexdigest())
        groups = set()
        for doc in candidates:
            if len([c for c in chosen if c[0] == name]) >= per_domain:
                break
            if doc["source_group"] in groups:
                continue  # one document per near-duplicate group
            groups.add(doc["source_group"])
            segments, truncated = _prefix(doc["segments"], limit)
            stats[f"{name}:truncated"] += truncated
            chosen.append((name, doc, segments))
    documents = [{
        "document_id": doc["document_id"], "source_group": doc["source_group"],
        "source_record": doc["source_record"], "source_sha256": doc["source_sha256"],
        "domain": f"{doc['domain']}", "language": "kk", "segments": segments,
    } for _, doc, segments in chosen]
    inventory = {"format": "human_documents_v1", "categories": ["ORGANIZATION", "PERSON"], "documents": documents}
    data = (json.dumps(inventory, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    path = store / f"{cohort}.inventory.json"
    path.write_bytes(data)
    summary = {
        "cohort": cohort, "role": role, "per_domain": per_domain, "limit_chars": limit,
        "documents": len(documents), "inventory_sha256": _sha(data),
        "by_domain": dict(Counter(name for name, _, _ in chosen)),
        "fine_domains": dict(Counter(d["domain"] for d in documents)),
        "characters": sum(len(x) for d in documents for x in d["segments"]),
        "truncated": {k: v for k, v in stats.items()},
    }
    if receipt_path:
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return summary


def inventory(store: Path, role: str, sources: tuple[str, ...], name: str, exclude: Path | None = None) -> dict:
    """Annotation inventory (`human_documents_v1`) of one partition for the calibrated AI workflow,
    without the documents of an R2 cohort (`exclude`: its inventory), which keep their own labels."""
    rows = [json.loads(line) for line in (store / "pool.jsonl").read_text(encoding="utf-8").splitlines()]
    skip = set()
    if exclude is not None:
        skip = {d["document_id"] for d in json.loads(exclude.read_text(encoding="utf-8"))["documents"]}
    documents = [{
        "document_id": d["document_id"], "source_group": d["source_group"], "source_record": d["source_record"],
        "source_sha256": d["source_sha256"], "domain": d["domain"], "language": "kk", "segments": d["segments"],
    } for d in rows if d["role"] == role and d["source"] in sources and d["document_id"] not in skip]
    data = (json.dumps({"format": "human_documents_v1", "categories": ["ORGANIZATION", "PERSON"],
                        "documents": documents}, ensure_ascii=False) + "\n").encode("utf-8")
    (store / f"{name}.inventory.json").write_bytes(data)
    return {"inventory": name, "role": role, "sources": list(sources), "documents": len(documents),
            "excluded_r2": len(skip), "inventory_sha256": _sha(data),
            "by_domain": dict(Counter(d["domain"] for d in documents)),
            "characters": sum(len(x) for d in documents for x in d["segments"])}


_ACT_CODE = re.compile(r"(?<![a-z0-9])([vgpkzurh][0-9a-z_]{9,12})$")


def act_id_audit(store: Path) -> dict:
    """Adilet act codes of the fresh pool against every act code named by a registered Kazakh
    document release and by the source records of the LegalRAG-derived releases (QR-04)."""
    import real_data
    from privacyguard.storage import CloudStorage, resolve_storage_root

    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    registry = real_data.load_registry()
    known, scanned = set(), []
    for item in registered_kazakh(registry):
        if item.get("format") not in ("ai_documents_v1", "agent_documents_v1", "human_documents_v1",
                                      "research_documents_v1"):
            continue
        data = real_data.fetch(item, None, storage=storage)
        import annotation
        for doc in annotation.release_rows(data, item["format"]):
            for value in (doc.document_id, doc.source_record):
                match = _ACT_CODE.search(value.lower().replace("-", "_").split("_", 1)[-1]) or _ACT_CODE.search(
                    value.lower())
                if match:
                    known.add(match.group(1))
        scanned.append(item["id"])
    pool = [json.loads(line) for line in (store / "pool.jsonl").read_text(encoding="utf-8").splitlines()]
    fresh = {d["document_id"].removeprefix("kkf-adilet-") for d in pool if d["source"] == "adilet"}
    return {"registered_releases_scanned": scanned, "known_act_codes": len(known),
            "fresh_act_codes": len(fresh), "overlap": len(fresh & known)}


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("collect-adilet", "collect-govkz", "collect-wiki", "wiki-from-raw", "build", "select",
                 "inventory", "act-id-audit", "regroup", "verify-releases"):
        command = sub.add_parser(name)
        command.add_argument("--store", type=Path, required=True, help="private storage folder (outside Git)")
        if name == "collect-adilet":
            command.add_argument("--pages", type=int, default=12)
            command.add_argument("--after", help="ISO date: keep acts dated after it (default: the v1 cutoff)")
        if name == "collect-wiki":
            command.add_argument("--delay", type=float, default=1.0, help="seconds between API requests")
        if name == "verify-releases":
            command.add_argument("--candidate", nargs=3, action="append", required=True,
                                 metavar=("PATH", "FORMAT", "ROLE"))
            command.add_argument("--receipt", type=Path)
            command.add_argument("--no-legacy", action="store_true")
        if name in ("build", "select", "regroup"):
            command.add_argument("--receipt", type=Path)
        if name == "inventory":
            command.add_argument("--role", choices=("training", "development", "confirmation"), required=True)
            command.add_argument("--sources", nargs="+", default=["adilet", "wiki"])
            command.add_argument("--name", required=True)
            command.add_argument("--exclude", type=Path)
        if name == "select":
            command.add_argument("--role", choices=("development", "confirmation"), required=True)
            command.add_argument("--per-domain", type=int, required=True)
            command.add_argument("--cohort", required=True)
            command.add_argument("--limit", type=int, default=3500)
    args = parser.parse_args(argv)
    store = args.store.resolve()
    if store.is_relative_to(ROOT):
        raise SystemExit("store must be outside the repository (QR-04)")
    store.mkdir(parents=True, exist_ok=True)
    if args.command == "collect-adilet":
        result = collect_adilet(store, args.pages, date.fromisoformat(args.after) if args.after else None)
    elif args.command == "collect-govkz":
        result = collect_govkz(store)
    elif args.command == "collect-wiki":
        result = collect_wiki(store, delay=args.delay)
    elif args.command == "wiki-from-raw":
        result = wiki_from_raw(store)
    elif args.command == "regroup":
        result = regroup(store, args.receipt)
    elif args.command == "verify-releases":
        result = verify_releases([(Path(p), f, r) for p, f, r in args.candidate], legacy=not args.no_legacy)
        if args.receipt:
            args.receipt.parent.mkdir(parents=True, exist_ok=True)
            args.receipt.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif args.command == "act-id-audit":
        result = act_id_audit(store)
    elif args.command == "inventory":
        result = inventory(store, args.role, tuple(args.sources), args.name, args.exclude)
    elif args.command == "select":
        result = select(store, args.role, args.per_domain, args.cohort, args.limit, args.receipt)
    else:
        result = build(store, args.receipt)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if args.command == "verify-releases" and not result["admissible"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
