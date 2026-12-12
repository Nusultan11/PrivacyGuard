"""Select a fresh Russian administrative and legal cohort from the RusLawOD reserve for human annotation.

    python evaluation/heldout_cohort.py select --shards DIR --out DIR      (research runtime, QR-13)
    python evaluation/heldout_cohort.py inventory --shards DIR --selection FILE --out DIR [--part extension]

`select` reads the pinned reserve shards named in the `ruslawod-official-acts` acquisition
candidate and the RusLawOD shards admitted for learning. It never runs a detector or a model on
the reserve: selection uses publisher metadata, headings and an explicit corporate legal-form
pattern only, so no evaluated system influences which documents become ground truth.

Eligibility: text present, heading outside the private-subject list (awards, pardons,
citizenship, honours), length within the two-reviewer annotation bound, and no act family shared
with a learning shard. An act family joins an act with every act its heading cites by date and
number (amendments, repeals, approvals), and with every act whose heading cites it. Documents
whose text has a normalized or eight-word-shingle near duplicate in a learning shard are excluded.
Each family contributes at most one document. Documents are ranked by a seeded SHA-256 of the
publisher identifier within four document families; the ranked list beyond the cohort is kept so
that the cohort can grow without reselection.

`inventory` turns the selected identifiers into a `human_documents_v1` inventory with the original
act text under `raw/`, for the two independent reviews of `evaluation/annotation.py`. Outputs stay
outside the repository; `selection.json` holds counts and public act identifiers, never text.

`kk-select` and `kk-inventory` do the same for Kazakh local normative acts of the pinned Kazakh Legal Text
Chunks release (acquisition candidate `kazakh-legal-text-chunks`): Adilet "V" register acts in three heading
families, selected against every registered Kazakh learning source in two tiers (see `kk_select`).
"""

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))
import annotation  # noqa: E402

CANDIDATE = "ruslawod-official-acts"
SEED = "privacyguard-ru-admin-heldout-20261201"
PER_FAMILY = 30          # documents per document family in the cohort
RESERVE_PER_FAMILY = 60  # further ranked documents kept for extension
MIN_CHARS, MAX_CHARS = 300, 20_000
NEAR_DUPLICATE = 0.5     # share of a document's eight-word shingles found in learning text
SUBSTANTIVE_SHINGLE_DF = 10        # shingles appearing in <= 10 learning acts are non-boilerplate
SUBSTANTIVE_NEAR_DUPLICATE = 0.20  # max share of substantive learning shingles allowed in a reserve act
COLUMNS = ["pravogovruNd", "docdateIPS", "docNumberIPS", "doc_typeIPS", "headingIPS",
           "doc_author_normal_formIPS", "textIPS"]
# Copied, not imported: real_data imports the detector. tests/test_ml_pipeline.py keeps them equal.
PRIVATE_SUBJECT_ACT = re.compile(
    r"награжд|наград|помилов|гражданств|поощрен|благодарност|почетн|почётн|звани|медал|орден", re.IGNORECASE)
_TAG = re.compile(r"<[^>]{1,200}>")
_COMPANY = re.compile(r'(?<!\w)(?:ПАО|ОАО|ЗАО|АО|ООО|НАО)[ \t ]+(?:«[^«»\r\n]{1,160}»|"[^"\r\n]{1,160}")')
_CITED = re.compile(r"от\s+(\d{1,2})[.\s]+(\d{1,2})[.\s]+(\d{4})\s*(?:г(?:ода|\.)?\s*)?(?:№|No\.?|N)\s*([0-9A-Za-zА-Яа-яЁё\-/]+)")
_RU_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_CITED_TEXT_MONTH = re.compile(
    r"от\s+(\d{1,2})\s+(" + "|".join(_RU_MONTHS) + r")\s+(\d{4})\s*(?:г(?:ода|\.)?\s*)?(?:№|No\.?|N)\s*([0-9A-Za-zА-Яа-яЁё\-/]+)",
    re.IGNORECASE,
)
FAMILIES = (  # document family, heading pattern; the first match wins, corporate is tested on the text
    ("administrative-personnel", re.compile(r"назнач|освобожд|кадров|должност", re.IGNORECASE)),
    ("administrative-collegial", re.compile(r"состав|комисси|совет|рабоч\w* групп|комитет|коллеги", re.IGNORECASE)),
    ("administrative-corporate", None),
    ("legal-regulatory", None),
)


def act_key(date, number):
    """Normalized (date, number) identity of an act; None when either part is missing."""
    match = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*", date or "")
    number = re.sub(r"\s+", "", unicodedata.normalize("NFKC", number or "")).casefold()
    if not match or not number:
        return None
    day, month, year = match.groups()
    return f"{int(day):02d}.{int(month):02d}.{year}#{number}"


def cited_keys(row, *, include_body: bool = False):
    """Acts cited by date and number (numeric or Russian month name). When `include_body=True`,
    scans both heading and act body so acts referencing learning acts anywhere are excluded."""
    sources = [unicodedata.normalize("NFKC", row.get("headingIPS") or "")]
    if include_body:
        sources.append(unicodedata.normalize("NFKC", _TAG.sub("", row.get("textIPS") or "")))
    keys = set()
    for text in sources:
        for day, month, year, number in _CITED.findall(text):
            key = act_key(f"{day}.{month}.{year}", number.rstrip(".-/"))
            if key:
                keys.add(key)
        for day, month_name, year, number in _CITED_TEXT_MONTH.findall(text):
            month = _RU_MONTHS.get(month_name.lower())
            if month:
                key = act_key(f"{day}.{month:02d}.{year}", number.rstrip(".-/"))
                if key:
                    keys.add(key)
    return keys


def words(text):
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def shingles(text):
    tokens = words(text)
    return {hashlib.blake2b(" ".join(tokens[i:i + 8]).encode(), digest_size=8).digest()
            for i in range(len(tokens) - 7)}


def family_of(row, text):
    heading = row.get("headingIPS") or ""
    for name, pattern in FAMILIES:
        if pattern is not None and pattern.search(heading):
            return name
        if name == "administrative-corporate" and _COMPANY.search(text):
            return name
    return "legal-regulatory"


def rank(identifier):
    return hashlib.sha256(f"{SEED}:{identifier}".encode()).hexdigest()


class Families:
    def __init__(self):
        self.parent = {}

    def find(self, key):
        self.parent.setdefault(key, key)
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def join(self, keys):
        keys = list(keys)
        for key in keys[1:]:
            first, second = self.find(keys[0]), self.find(key)
            if first != second:
                self.parent[max(first, second)] = min(first, second)


def select(reserve, learning, counts=None, *, external_shingles: set[bytes] | None = None,
           external_texts: set[str] | None = None, exclude_body_citations: bool = True):
    """reserve, learning: iterables of publisher rows. Returns the ranked selection by family."""
    counts = counts if counts is not None else Counter()
    learning_keys, learning_ids, learning_texts = set(), set(), set()
    learning_shingle_df: Counter[bytes] = Counter()
    for row in learning:
        counts["learning_acts"] += 1
        learning_ids.add(row.get("pravogovruNd"))
        own = act_key(row.get("docdateIPS"), row.get("docNumberIPS"))
        learning_keys |= cited_keys(row, include_body=False) | ({own} if own else set())
        text = _TAG.sub("", row.get("textIPS") or "")
        learning_texts.add(" ".join(words(text)))
        for sh in shingles(text):
            learning_shingle_df[sh] += 1
    ext_shingles = external_shingles or set()
    ext_texts = external_texts or set()
    families, candidates = Families(), []
    for row in reserve:
        counts["reserve_acts"] += 1
        identifier, raw = row.get("pravogovruNd"), row.get("textIPS")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9]{1,20}", identifier):
            counts["excluded_without_identifier"] += 1
            continue
        if not isinstance(raw, str) or not raw.strip():
            counts["excluded_without_text"] += 1
            continue
        if PRIVATE_SUBJECT_ACT.search(row.get("headingIPS") or ""):
            counts["excluded_private_subject"] += 1
            continue
        own = act_key(row.get("docdateIPS"), row.get("docNumberIPS"))
        heading_keys = cited_keys(row, include_body=False) | {own or f"id#{identifier}", f"id#{identifier}"}
        families.join(heading_keys)
        if identifier in learning_ids:
            counts["excluded_same_act_in_learning"] += 1
            continue
        if heading_keys & learning_keys:
            counts["excluded_family_in_learning"] += 1
            continue
        if exclude_body_citations and (cited_keys(row, include_body=True) & learning_keys):
            counts["excluded_body_citation_in_learning"] += 1
            continue
        text = _TAG.sub("", raw)
        if not MIN_CHARS <= len(text) <= MAX_CHARS:
            counts["excluded_length_short" if len(text) < MIN_CHARS else "excluded_length_long"] += 1
            continue
        norm_text = " ".join(words(text))
        if norm_text in learning_texts:
            counts["excluded_duplicate_of_learning_text"] += 1
            continue
        if norm_text in ext_texts:
            counts["excluded_external_ru_corpus_overlap"] += 1
            continue
        own_shingles = shingles(text)
        if ext_shingles and (own_shingles & ext_shingles):
            counts["excluded_external_ru_corpus_overlap"] += 1
            continue
        matches = [learning_shingle_df[sh] for sh in own_shingles if sh in learning_shingle_df]
        if own_shingles and len(matches) / len(own_shingles) >= NEAR_DUPLICATE:
            counts["excluded_near_duplicate_of_learning_text"] += 1
            continue
        substantive = sum(df <= SUBSTANTIVE_SHINGLE_DF for df in matches)
        if own_shingles and substantive / len(own_shingles) >= SUBSTANTIVE_NEAR_DUPLICATE:
            counts["excluded_substantive_near_duplicate_of_learning_text"] += 1
            continue
        if matches:
            counts["eligible_with_some_learning_shingle"] += 1
        candidates.append({"id": identifier, "keys": sorted(heading_keys), "family": family_of(row, text),
                           "doc_type": row.get("doc_typeIPS") or "", "year": (row.get("docdateIPS") or "")[-4:],
                           "chars": len(text), "segments": sum(1 for line in text.splitlines() if line.strip()),
                           "long_lines": sum(1 for line in text.splitlines() if len(line) >= 150),
                           "text": text})
    counts["eligible"] = len(candidates)
    by_family, taken_groups, chosen_shingles = defaultdict(list), set(), []
    population = Counter(candidate["family"] for candidate in candidates)
    for candidate in sorted(candidates, key=lambda c: rank(c["id"])):
        group = families.find(candidate["keys"][0])
        if group in taken_groups:
            counts["skipped_same_reserve_family"] += 1
            continue
        bucket = by_family[candidate["family"]]
        text = candidate.pop("text")
        if len(bucket) >= PER_FAMILY + RESERVE_PER_FAMILY:
            continue
        own_shingles = shingles(text)
        if any(len(own_shingles & other) / max(1, min(len(own_shingles), len(other)))
               >= NEAR_DUPLICATE for other in chosen_shingles):
            counts["skipped_near_duplicate_in_reserve"] += 1
            continue
        taken_groups.add(group)
        chosen_shingles.append(own_shingles)
        candidate["source_group"] = "rlod-family-" + hashlib.sha256(group.encode()).hexdigest()[:16]
        bucket.append(candidate)
    return by_family, population


def describe(rows):
    chars = [row["chars"] for row in rows]
    return {"documents": len(rows), "characters": sum(chars),
            "median_characters": statistics.median(chars) if chars else None,
            "segments": sum(row["segments"] for row in rows),
            "lines_of_150_characters_or_more": sum(row["long_lines"] for row in rows),
            "document_types": dict(Counter(row["doc_type"] for row in rows).most_common()),
            "decades": dict(sorted(Counter(row["year"][:3] + "0s" for row in rows if row["year"]).items()))}


def _copy_verified(source, destination, expected, name):
    digest = hashlib.sha256()
    while block := source.read(1024 * 1024):
        digest.update(block)
        destination.write(block)
    if digest.hexdigest() != expected:
        raise SystemExit(f"checksum mismatch for {name}")


_MEMORY_SNAPSHOT = 32 * 1024 * 1024


@contextmanager
def _verified_snapshot(path, expected):
    """Verify and consume the same bytes, even if the cache changes during a read."""
    with path.open("rb") as source:
        if os.fstat(source.fileno()).st_size <= _MEMORY_SNAPSHOT:
            data = source.read(_MEMORY_SNAPSHOT + 1)
            if len(data) <= _MEMORY_SNAPSHOT:
                if hashlib.sha256(data).hexdigest() != expected:
                    raise SystemExit(f"checksum mismatch for {path.name}")
                yield data
                return
            del data
            source.seek(0)
        with tempfile.TemporaryFile() as snapshot:
            _copy_verified(source, snapshot, expected, path.name)
            snapshot.seek(0)
            yield snapshot


def shard_rows(path, expected):
    import pyarrow.parquet  # research dependency, as in real_data.parse_ruslawod

    with _verified_snapshot(path, expected) as snapshot:
        reader = pyarrow.BufferReader(snapshot) if isinstance(snapshot, bytes) else snapshot
        with pyarrow.parquet.ParquetFile(reader) as parquet:
            for batch in parquet.iter_batches(columns=COLUMNS, batch_size=2048):
                yield from batch.to_pylist()


def pins():
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    candidate = next(item for item in registry["acquisition_candidates"] if item["id"] == CANDIDATE)
    reserve = {shard: entry["sha256"] for shard, entry in candidate["reserve_shards"].items()}
    learning = {}
    for item in registry["datasets"]:
        match = re.search(r"/ruslawod_(\d\d)\.parquet$", item.get("url", ""))
        if match:
            learning[match.group(1)] = item["sha256"]
    if set(reserve) & set(learning):
        raise SystemExit("a reserve shard is admitted for learning")
    return reserve, learning


def shard_urls():
    """Pinned reserve and learning shard URLs with SHA-256, by shard number."""
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    candidate = next(item for item in registry["acquisition_candidates"] if item["id"] == CANDIDATE)
    urls = {shard: (entry["url"], entry["sha256"]) for shard, entry in candidate["reserve_shards"].items()}
    for item in registry["datasets"]:
        match = re.search(r"/ruslawod_(\d\d)\.parquet$", item.get("url", ""))
        if match:
            urls[match.group(1)] = (item["url"], item["sha256"])
    return urls


def command_download(args):
    """Fetch the pinned shards into a research runtime folder."""
    import urllib.request

    args.out.mkdir(parents=True, exist_ok=True)
    for shard, (url, sha) in sorted(shard_urls().items()):
        target = args.out / f"ruslawod_{shard}.parquet"
        if target.is_file():
            with target.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() == sha:
                    continue
        request = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with tempfile.TemporaryDirectory(dir=args.out) as staging:
            pending = Path(staging) / target.name
            with urllib.request.urlopen(request, timeout=600) as response, pending.open("wb") as out:
                _copy_verified(response, out, sha, f"shard {shard}")
            pending.replace(target)
    print(f"shards={len(shard_urls())}")
    return 0


def command_select(args):
    reserve_pins, learning_pins = pins()
    counts = Counter()

    def rows(table):
        for shard, sha in sorted(table.items()):
            yield from shard_rows(args.shards / f"ruslawod_{shard}.parquet", sha)

    by_family, population = select(rows(reserve_pins), rows(learning_pins), counts)
    cohort = {name: bucket[:PER_FAMILY] for name, bucket in by_family.items()}
    extension = {name: bucket[PER_FAMILY:] for name, bucket in by_family.items()}
    chosen = [row for bucket in cohort.values() for row in bucket]
    result = {
        "format": "ruslawod_reserve_selection_v1", "seed": SEED, "candidate": CANDIDATE,
        "reserve_shards": reserve_pins, "learning_shards": learning_pins,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "bounds": {
            "min_characters": MIN_CHARS, "max_characters": MAX_CHARS, "per_family": PER_FAMILY,
            "extension_per_family": RESERVE_PER_FAMILY, "near_duplicate_share": NEAR_DUPLICATE,
            "substantive_shingle_df": SUBSTANTIVE_SHINGLE_DF,
            "substantive_near_duplicate_share": SUBSTANTIVE_NEAR_DUPLICATE,
            "exclude_body_citations": True,
        },
        "counts": dict(sorted(counts.items())),
        "eligible_population_by_family": dict(sorted(population.items())),
        "cohort": {name: describe(bucket) for name, bucket in sorted(cohort.items())},
        "cohort_total": describe(chosen),
        "documents": [{"id": row["id"], "family": name, "source_group": row["source_group"]}
                      for name, bucket in sorted(cohort.items()) for row in bucket],
        "extension": [{"id": row["id"], "family": name, "source_group": row["source_group"]}
                      for name, bucket in sorted(extension.items()) for row in bucket],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "selection.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                                             encoding="utf-8", newline="\n")
    print(json.dumps({"documents": len(chosen), **result["counts"]}, ensure_ascii=False))
    return 0


def build_inventory(shards, selection, key="documents", texts=None):
    """`human_documents_v1` inventory of the selected (`documents`) or extension (`extension`) acts.
    With a `texts` dict, the original act bytes are collected there by source record."""
    reserve_pins, _ = pins()
    if selection.get("reserve_shards") != reserve_pins or selection.get("seed") != SEED:
        raise SystemExit("selection does not match the registered reserve")
    wanted = {row["id"]: row for row in selection[key]}
    found = {}
    for shard, sha in sorted(reserve_pins.items()):
        for row in shard_rows(shards / f"ruslawod_{shard}.parquet", sha):
            if row.get("pravogovruNd") in wanted:
                found[row["pravogovruNd"]] = row
    if found.keys() != wanted.keys():
        raise SystemExit("selected acts are missing from the reserve shards")
    documents = []
    for identifier in sorted(wanted, key=lambda key: (wanted[key]["family"], rank(key))):
        row, entry = found[identifier], wanted[identifier]
        data = row["textIPS"].encode("utf-8")
        record = f"ruslawod-{identifier}.txt"
        if texts is not None:
            texts[record] = data
        segments = [line.rstrip() for line in _TAG.sub("", row["textIPS"]).splitlines() if line.strip()]
        documents.append({"document_id": f"rlod-{identifier}", "source_group": entry["source_group"],
                          "source_record": record, "source_sha256": annotation.digest(data),
                          "domain": entry["family"], "language": "ru", "segments": segments})
    inventory = {"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"], "documents": documents}
    annotation.inventory(annotation.encode(inventory))  # the annotation tool must accept it
    return inventory


def command_inventory(args):
    out = annotation.local(args.out)
    selection = json.loads(annotation.read(args.selection))
    texts = {}
    inventory = build_inventory(args.shards, selection, args.part, texts)
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=False)
    for record, text in sorted(texts.items()):
        annotation.publish_local(raw / record, text)
    data = annotation.encode(inventory)
    annotation.publish_local(out / "inventory.json", data)
    print(f"documents={len(inventory['documents'])} inventory_sha256={annotation.digest(data)}")
    return 0


# Kazakh local normative acts (Adilet "V" register) from the pinned Kazakh Legal Text Chunks release ----------

KK_CANDIDATE = "kazakh-legal-text-chunks"
KK_SEED = "privacyguard-kk-admin-20261204"
KK_PER_FAMILY = 8           # documents per family in the cohort
KK_RESERVE_PER_FAMILY = 16  # further ranked documents kept for extension
KK_MIN_CHARS, KK_MAX_CHARS = 1_200, 5_000
KK_SUBSTANTIVE_DF = 50      # a learning shingle in <= 50 learning texts is substantive (real_data.BOILERPLATE_SHINGLE_DF)
KK_COHORT_NEAR_DUPLICATE = 0.30  # share of shingles shared with an already chosen act (templated local acts)
KK_RARE_DF = 2              # a shingle in <= 2 learning texts marks a related document (LEAKAGE_POLICY entity_context_max_df)
KK_QUARANTINED_SHARE = 0.20  # tier b: share of substantive shingles shared with the quarantined corpus (document share)
KK_FAMILIES = (  # family, heading keyword; tested on the title and the first 300 characters
    ("kk-maslikhat-decision", re.compile(r"шешім", re.IGNORECASE)),
    ("kk-akimat-resolution", re.compile(r"қаулы", re.IGNORECASE)),
    ("kk-departmental-order", re.compile(r"бұйры[қғ]", re.IGNORECASE)),
)
KK_PRIVATE_SUBJECT = re.compile(r"марапат|азаматтығ|кешірім|құрметті|наград|помилов|гражданств", re.IGNORECASE)
_ADILET = re.compile(r"https://adilet\.zan\.kz/kaz/docs/(V\d\d([A-Z]{0,3})\d{4,10})")


def kk_pin():
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    candidate = next(item for item in registry["acquisition_candidates"] if item["id"] == KK_CANDIDATE)
    return candidate["url"], candidate["sha256"]


def kk_documents(data: bytes, counts: Counter):
    """Acts of the release in source order: (code, region, title, text) for every V-register act whose chunks
    are complete (ids 0..n-1, no repeated overlap between neighbouring chunks); chunks join with a newline."""
    by_source = defaultdict(list)
    for row in json.loads(data.decode("utf-8")):
        by_source[row["source"]].append(row)
    for source in sorted(by_source):
        rows = sorted(by_source[source], key=lambda row: row["chunk_id"])
        counts["release_acts"] += 1
        match = _ADILET.fullmatch(source)
        if not match:
            counts["excluded_not_local_normative_act"] += 1
            continue
        if [row["chunk_id"] for row in rows] != list(range(len(rows))) or any(
                len(first["text"]) >= 40 and first["text"][-40:] in second["text"] for first, second in zip(rows, rows[1:])):
            counts["excluded_chunk_integrity"] += 1
            continue
        # national acts (ministry orders) have no regional letters: each forms its own region group
        yield match.group(1), match.group(2) or match.group(1), rows[0]["doc_id"], "\n".join(row["text"] for row in rows)


def kk_family(title, text):
    heading = f"{title}\n{text[:300]}"
    return next((name for name, pattern in KK_FAMILIES if pattern.search(heading)), None)


def kk_learning(cache):
    """Normalized texts and 8-word shingle document frequencies of every registered Kazakh learning source,
    including the quarantined Adilet parallel corpus (never deployable, but the same publisher), and the
    frequencies of that quarantined corpus alone."""
    sys.path.insert(0, str(ROOT / "evaluation"))
    import real_data  # research runtime only: imports the detector package

    registry = real_data.load_registry()
    texts, df, quarantined, sources = set(), Counter(), Counter(), {}
    for item in registry["datasets"]:
        if item["language"] != "kk" or not set(real_data.parts(item)) & real_data.LEARNING_ROLES:
            continue
        data = real_data.fetch(item, cache)
        count = 0
        for text, _ in real_data.iter_samples(item, data):
            count += 1
            texts.add(" ".join(words(text)))
            own = shingles(text)
            df.update(own)
            if item.get("quarantined_corrupt_source"):
                quarantined.update(own)
        sources[item["id"]] = {"sha256": item["sha256"], "texts": count,
                               "quarantined_corrupt_source": bool(item.get("quarantined_corrupt_source"))}
    return texts, df, quarantined, sources


def kk_select(documents, learning_texts, learning_df, counts, quarantined_df=None):
    """Tier a: no substantive (df <= 50) 8-word shingle shared with any Kazakh learning text. Tier b: substantive
    shared shingles come only from the quarantined Adilet corpus (which no shipped or deployable model learned),
    none is rare (df <= 2, a related document) and they cover less than 20 % of the act. Tier a ranks first."""
    quarantined_df = quarantined_df if quarantined_df is not None else Counter()
    candidates = []
    for code, region, title, text in documents:
        family = kk_family(title, text)
        if family is None:
            counts["excluded_other_family"] += 1
            continue
        if KK_PRIVATE_SUBJECT.search(f"{title}\n{text[:300]}"):
            counts["excluded_private_subject"] += 1
            continue
        if not KK_MIN_CHARS <= len(text) <= KK_MAX_CHARS:
            counts["excluded_length_short" if len(text) < KK_MIN_CHARS else "excluded_length_long"] += 1
            continue
        if " ".join(words(text)) in learning_texts:
            counts["excluded_duplicate_of_learning_text"] += 1
            continue
        own = shingles(text)
        shared = {sh for sh in own if sh in learning_df}
        substantive = {sh for sh in shared if learning_df[sh] <= KK_SUBSTANTIVE_DF}
        tier = "a"
        if substantive:
            if any(learning_df[sh] > quarantined_df[sh] for sh in substantive):
                counts["excluded_substantive_learning_shingle"] += 1
                continue
            if any(quarantined_df[sh] <= KK_RARE_DF for sh in substantive):
                counts["excluded_rare_text_shared_with_quarantined_corpus"] += 1
                continue
            if len(substantive) / len(own) >= KK_QUARANTINED_SHARE:
                counts["excluded_substantive_share_with_quarantined_corpus"] += 1
                continue
            tier = "b"
        if own and len(shared) / len(own) >= NEAR_DUPLICATE:
            counts["excluded_near_duplicate_of_learning_text"] += 1
            continue
        counts[f"eligible_tier_{tier}"] += 1
        if shared and tier == "a":
            counts["eligible_with_boilerplate_learning_shingle"] += 1
        candidates.append({"id": code, "tier": tier, "region": region, "family": family, "chars": len(text),
                           "year": "20" + code[1:3],
                           "segments": sum(1 for line in text.splitlines() if line.strip()),
                           "long_lines": sum(1 for line in text.splitlines() if len(line) >= 150),
                           "doc_type": family, "shingles": own})
    counts["eligible"] = len(candidates)
    population = Counter(candidate["family"] for candidate in candidates)
    by_family, regions, chosen = defaultdict(list), set(), []
    for candidate in sorted(candidates, key=lambda c: (c["tier"], hashlib.sha256(f"{KK_SEED}:{c['id']}".encode()).hexdigest())):
        bucket = by_family[candidate["family"]]
        if len(bucket) >= KK_PER_FAMILY + KK_RESERVE_PER_FAMILY:
            continue
        own = candidate.pop("shingles")
        if (candidate["family"], candidate["region"]) in regions:
            counts["skipped_same_family_and_region"] += 1
            continue
        if any(len(own & other) / max(1, min(len(own), len(other))) >= KK_COHORT_NEAR_DUPLICATE for other in chosen):
            counts["skipped_near_duplicate_in_cohort"] += 1
            continue
        regions.add((candidate["family"], candidate["region"]))
        chosen.append(own)
        candidate["source_group"] = "adilet-" + candidate["id"].lower()
        bucket.append(candidate)
    return by_family, population


def command_kk_select(args):
    url, sha = kk_pin()
    data = args.data.read_bytes() if args.data else None
    if data is None:
        import urllib.request

        request = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(request, timeout=900) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"checksum mismatch for {KK_CANDIDATE}")
    counts = Counter()
    learning_texts, learning_df, quarantined_df, sources = kk_learning(args.cache)
    by_family, population = kk_select(kk_documents(data, counts), learning_texts, learning_df, counts, quarantined_df)
    cohort = {name: bucket[:KK_PER_FAMILY] for name, bucket in by_family.items()}
    extension = {name: bucket[KK_PER_FAMILY:] for name, bucket in by_family.items()}
    chosen = [row for bucket in cohort.values() for row in bucket]
    result = {
        "format": "kk_adilet_selection_v1", "seed": KK_SEED, "candidate": KK_CANDIDATE, "release_sha256": sha,
        "learning_sources": sources, "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "bounds": {"min_characters": KK_MIN_CHARS, "max_characters": KK_MAX_CHARS, "per_family": KK_PER_FAMILY,
                   "extension_per_family": KK_RESERVE_PER_FAMILY, "substantive_shingle_df": KK_SUBSTANTIVE_DF,
                   "near_duplicate_share": NEAR_DUPLICATE, "cohort_near_duplicate_share": KK_COHORT_NEAR_DUPLICATE,
                   "rare_shared_df": KK_RARE_DF, "tier_b_quarantined_share": KK_QUARANTINED_SHARE,
                   "one_act_per_family_and_region": True},
        "counts": dict(sorted(counts.items())),
        "eligible_population_by_family": dict(sorted(population.items())),
        "cohort": {name: describe(bucket) for name, bucket in sorted(cohort.items())},
        "cohort_total": describe(chosen),
        "tiers": dict(sorted(Counter(row["tier"] for row in chosen).items())),
        "documents": [{"id": row["id"], "family": name, "tier": row["tier"], "source_group": row["source_group"]}
                      for name, bucket in sorted(cohort.items()) for row in bucket],
        "extension": [{"id": row["id"], "family": name, "tier": row["tier"], "source_group": row["source_group"]}
                      for name, bucket in sorted(extension.items()) for row in bucket],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "selection.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                                             encoding="utf-8", newline="\n")
    print(json.dumps({"documents": len(chosen), **result["counts"]}, ensure_ascii=False))
    return 0


KK_LEARNING_MAX_ROUNDS = 20  # exclusion rounds until no Kazakh protected text is blocked by the learning selection


def kk_release(args):
    url, sha = kk_pin()
    data = args.data.read_bytes() if args.data else None
    if data is None:
        import urllib.request

        request = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(request, timeout=900) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"checksum mismatch for {KK_CANDIDATE}")
    return data, sha


def command_kk_learning_select(args):
    """Cohort-disjoint learning selection of the Kazakh Legal Text Chunks release (research runtime).

    Every sentence the learning parser would read (reserved cohort and reserve acts never) is streamed through
    the leakage scan of the register (`real_data.ContaminationScan`, contamination-scan.v3) with the sentence
    as owner, together with every other Kazakh learning part; the indexed texts are every protected and
    development part of a Kazakh entry (document releases with their mentions) and the reserve acts of the
    cohort. Every owner of an excluding decision is recorded, not only the strongest one. A sentence that takes
    part in an excluding decision is excluded; a whole act is excluded when its text shares a line or 8-word
    shingle of learning frequency <= 50 with a document release that the cross-release document check
    (`real_data.document_leakage`) blocks only with this source present (it repeats or quotes that document).
    Exclusions change frequencies, so rounds repeat until none is added. Aggregate counts, act codes and
    sentence keys (`real_data.kk_sentence_key`) only."""
    sys.path.insert(0, str(ROOT / "evaluation"))
    import real_data  # research runtime only: imports the detector package

    class AllOwners(real_data.ContaminationScan):
        def _mark(self, indices, kind, owner, score=1.0):
            for index in indices:
                self._best[index, kind] = max(score, self._best.get((index, kind), 0.0))
                self._hits[index][kind].add(owner)

    data, sha = kk_release(args)
    registry = real_data.load_registry()
    candidate = next(item for item in registry["acquisition_candidates"] if item["id"] == KK_CANDIDATE)
    reserved = frozenset(candidate["reserved_records"])
    storage_root = real_data.resolve_storage_root(None, repo_root=ROOT)
    storage = real_data.CloudStorage(storage_root) if storage_root is not None else None
    kazakh = [item for item in registry["datasets"] if item["language"] == "kk"]
    protected, documents = [], []
    for item in kazakh:
        item_data = real_data.fetch(item, args.cache, storage)
        for part in real_data.parts(item):
            if part in real_data.PROTECTED_ROLES or part == "development":
                samples = real_data.dataset_samples(item, item_data, part if item.get("split") else None)
                protected.extend(real_data.evaluated_sample(item, sample) for sample in samples)
                if item["format"] in annotation.DOCUMENT_FORMATS:
                    documents.append(item["id"])
    reserve = [text for code, _, _, text in kk_documents(data, Counter()) if code in reserved]
    learning = [(item, part) for item, part in real_data.learning_parts(registry)
                if item["language"] == "kk" and not item.get("quarantined_corrupt_source")]
    learning_texts = [text for item, part in learning
                      for text, _ in real_data.iter_samples(item, real_data.fetch(item, args.cache, storage), part)]
    document_loaded = [(item, samples, roles) for item, samples, roles in real_data.streamed_parts(registry, args.cache, storage)
                       if item["id"] in documents]

    def keys_of(text):  # the line and 8-word shingle keys of real_data.document_leakage
        tokens = real_data.normalized(text).split()
        return ({real_data.normalized(line) for line in text.splitlines() if line.strip()}
                | {" ".join(tokens[i:i + 8]) for i in range(len(tokens) - 7)})

    excluded, excluded_sentences, rounds = set(reserved), set(), []
    for number in range(1, KK_LEARNING_MAX_ROUNDS + 1):
        scan = AllOwners()
        for text, spans in protected:
            scan.add(text, spans)
        for text in reserve:
            scan.add(text, None)
        for item, part in learning:
            scan.scan_source(item, part, real_data.fetch(item, args.cache, storage))
        acts = Counter()
        sentences_by_act = defaultdict(list)
        for record, sentence, _ in real_data.kk_legal_sentences(
                data, frozenset(excluded), exclude_regions=False, counts=acts, labels=False,
                excluded_sentences=frozenset(excluded_sentences)):
            scan.scan(f"s:{real_data.kk_sentence_key(sentence)}", sentence)
            sentences_by_act[record].append(sentence)
        scan.complete()
        by_kind, offending_sentences = Counter(), set()
        for kind, owners in scan.decisions().values():
            keys = {owner[2:] for owner in owners if owner.startswith("s:")}
            if real_data.excludes(kind) and keys:
                by_kind[kind] += 1
                offending_sentences |= keys
        legacy = [({"id": "kk-learning", "format": "kk_learning"}, [(text, []) for text in learning_texts], None)]
        candidate_entry = [({"id": "kk-legal-learning-candidate", "format": "kk_legal_chunks"},
                            [(text, []) for texts in sentences_by_act.values() for text in texts], None)]
        blocked_without = real_data.document_leakage(document_loaded + legacy)
        blocked_with = real_data.document_leakage(document_loaded + legacy + candidate_entry)
        new_blocked = blocked_with - blocked_without
        offending_acts = set()
        if new_blocked:
            keys = set()
            for item, samples, roles in document_loaded:
                for sample, role in zip(samples, roles):
                    if (item["id"], role, sample.document_id) in new_blocked:
                        keys |= keys_of(next(iter(sample)))
            df = Counter()
            for text in learning_texts:
                df.update(keys_of(text) & keys)
            for texts in sentences_by_act.values():
                for text in texts:
                    df.update(keys_of(text) & keys)
            rare = {key for key in keys if 0 < df[key] <= KK_SUBSTANTIVE_DF}
            offending_acts = {record for record, texts in sentences_by_act.items()
                              if any(keys_of(text) & rare for text in texts)}
        added_sentences = offending_sentences - excluded_sentences
        added_acts = offending_acts - excluded
        rounds.append({"round": number, "acts_read": acts["acts_used"],
                       "sentences_read": sum(len(texts) for texts in sentences_by_act.values()),
                       "protected_samples_with_decision": dict(sorted(by_kind.items())),
                       "sentences_added": len(added_sentences),
                       "documents_blocked_only_with_source": len(new_blocked), "acts_added": len(added_acts)})
        print(json.dumps(rounds[-1]), flush=True)
        if not added_sentences and not added_acts:
            break
        excluded_sentences |= added_sentences
        excluded |= added_acts
    else:
        raise SystemExit("the learning selection did not converge")
    final = Counter()
    parsed = sum(1 for _ in real_data.kk_legal_sentences(data, frozenset(excluded), exclude_regions=False,
                                                         counts=final, excluded_sentences=frozenset(excluded_sentences)))
    result = {
        "format": "kk_legal_learning_selection_v2", "candidate": KK_CANDIDATE, "release_sha256": sha,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "real_data_sha256": hashlib.sha256((ROOT / "evaluation" / "real_data.py").read_bytes()).hexdigest(),
        "scan_version": real_data.SCAN_VERSION, "policy": real_data.provenance.LEAKAGE_POLICY,
        "protected_parts": sorted({f"{item['id']}/{part}" for item in kazakh for part in real_data.parts(item)
                                   if part in real_data.PROTECTED_ROLES or part == "development"}),
        "protected_samples": len(protected), "reserve_acts_indexed": len(reserve),
        "learning_parts": sorted(f"{item['id']}/{part or item['role']}" for item, part in learning),
        "rounds": rounds, "reserved_records": len(reserved),
        "excluded_records": sorted(excluded - reserved), "excluded_sentences": sorted(excluded_sentences),
        "parsed_samples": parsed, "counts": dict(sorted(final.items())),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "learning-selection.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                                                      encoding="utf-8", newline="\n")
    print(json.dumps({"excluded_acts": len(result["excluded_records"]), "excluded_sentences": len(excluded_sentences),
                      "parsed_samples": parsed, **result["counts"]}))
    return 0


def command_kk_inventory(args):
    url, sha = kk_pin()
    data = args.data.read_bytes()
    selection = json.loads(annotation.read(args.selection))
    if hashlib.sha256(data).hexdigest() != sha or selection.get("release_sha256") != sha or selection.get("seed") != KK_SEED:
        raise SystemExit("selection does not match the registered release")
    wanted = {row["id"]: row for row in selection[args.part]}
    found = {code: text for code, _, _, text in kk_documents(data, Counter()) if code in wanted}
    if found.keys() != wanted.keys():
        raise SystemExit("selected acts are missing from the release")
    out = annotation.local(args.out)
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=False)
    documents = []
    for code in sorted(wanted, key=lambda key: (wanted[key]["family"], key)):
        text, entry = found[code], wanted[code]
        record = f"adilet-{code.lower()}.txt"
        raw_bytes = text.encode("utf-8")
        annotation.publish_local(raw / record, raw_bytes)
        documents.append({"document_id": f"adilet-{code.lower()}", "source_group": entry["source_group"],
                          "source_record": record, "source_sha256": annotation.digest(raw_bytes),
                          # domain = family and selection tier, so document scoring reports both (by_family)
                          "domain": f"{entry['family']}-tier-{entry['tier']}", "language": "kk",
                          "segments": [line.rstrip() for line in text.splitlines() if line.strip()]})
    inventory = {"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"], "documents": documents}
    encoded = annotation.encode(inventory)
    annotation.inventory(encoded)
    annotation.publish_local(out / "inventory.json", encoded)
    print(f"documents={len(documents)} inventory_sha256={annotation.digest(encoded)}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="action", required=True)
    first = sub.add_parser("select")
    first.add_argument("--shards", type=Path, required=True)
    first.add_argument("--out", type=Path, required=True)
    second = sub.add_parser("inventory")
    second.add_argument("--shards", type=Path, required=True)
    second.add_argument("--selection", type=Path, required=True)
    second.add_argument("--out", type=Path, required=True)
    second.add_argument("--part", choices=("documents", "extension"), default="documents",
                        help="the selected cohort (default) or its ranked extension")
    third = sub.add_parser("download")
    third.add_argument("--out", type=Path, required=True)
    fourth = sub.add_parser("kk-select", help="research runtime: Kazakh local normative acts")
    fourth.add_argument("--data", type=Path, help="pinned release file (downloaded when omitted)")
    fourth.add_argument("--cache", type=Path, help="dataset cache for the Kazakh learning sources")
    fourth.add_argument("--out", type=Path, required=True)
    fifth = sub.add_parser("kk-inventory", help="workstation: inventory of the selected Kazakh acts")
    fifth.add_argument("--data", type=Path, required=True)
    fifth.add_argument("--selection", type=Path, required=True)
    fifth.add_argument("--out", type=Path, required=True)
    fifth.add_argument("--part", choices=("documents", "extension"), default="documents")
    sixth = sub.add_parser("kk-learning-select", help="research runtime: cohort-disjoint Kazakh legal learning acts")
    sixth.add_argument("--data", type=Path, help="pinned release file (downloaded when omitted)")
    sixth.add_argument("--cache", type=Path, help="dataset cache for the Kazakh register entries")
    sixth.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    return {"select": command_select, "inventory": command_inventory, "download": command_download,
            "kk-select": command_kk_select, "kk-inventory": command_kk_inventory,
            "kk-learning-select": command_kk_learning_select}[args.action](args)


if __name__ == "__main__":
    raise SystemExit(main())
