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
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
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
    learning_shingles = set(learning_shingle_df)
    substantive_shingles = {sh for sh, df in learning_shingle_df.items() if df <= SUBSTANTIVE_SHINGLE_DF}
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
        if own_shingles and len(own_shingles & learning_shingles) / len(own_shingles) >= NEAR_DUPLICATE:
            counts["excluded_near_duplicate_of_learning_text"] += 1
            continue
        if own_shingles and len(own_shingles & substantive_shingles) / len(own_shingles) >= SUBSTANTIVE_NEAR_DUPLICATE:
            counts["excluded_substantive_near_duplicate_of_learning_text"] += 1
            continue
        if own_shingles & learning_shingles:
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


def shard_rows(path, expected):
    import pyarrow.parquet  # research dependency, as in real_data.parse_ruslawod

    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit(f"checksum mismatch for {path.name}")
    import io
    for batch in pyarrow.parquet.ParquetFile(io.BytesIO(data)).iter_batches(columns=COLUMNS, batch_size=2048):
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
    """Fetch the pinned shards into a research runtime folder (Kaggle has no Modal volume)."""
    import urllib.request

    args.out.mkdir(parents=True, exist_ok=True)
    for shard, (url, sha) in sorted(shard_urls().items()):
        target = args.out / f"ruslawod_{shard}.parquet"
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == sha:
            continue
        request = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(request, timeout=600) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"checksum mismatch for shard {shard}")
        target.write_bytes(data)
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
    args = parser.parse_args()
    return {"select": command_select, "inventory": command_inventory, "download": command_download}[args.action](args)


if __name__ == "__main__":
    raise SystemExit(main())
