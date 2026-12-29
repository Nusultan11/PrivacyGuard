"""Offline annotation intake for already extracted research text."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from privacyguard.categories import CATEGORIES, REVIEW_ONLY  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

FORMAT = "human_documents_v1"
RESEARCH_FORMAT = "research_documents_v1"
AI_FORMAT = "ai_documents_v1"  # complete AI-adjudicated labels with PERSON links (QUALITY.md QR-15)
AGENT_FORMAT = "agent_documents_v1"  # complete single-agent self-verified labels with PERSON links (R2, QR-15)
DOCUMENT_FORMATS = {FORMAT, RESEARCH_FORMAT, AI_FORMAT, AGENT_FORMAT}
LINKED_FORMATS = {FORMAT, AI_FORMAT, AGENT_FORMAT}
MAX_BYTES = 32 * 1024 * 1024
SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
LANGUAGE = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*\Z")
TARGETS = CATEGORIES.keys() - REVIEW_ONLY
# Auxiliary contrast labels (e.g., LOCATION) teach NER models what is NOT a target category
# without making them protection targets or scored evaluation categories (QR-02, V24).
AUXILIARY_CONTRAST = frozenset({"LOCATION"})
# Uncertain regions of an AI release (protocol ai-annotation-v3): tokens the calibrated workflow
# could neither confirm as a mention nor as a non-mention. Learning masks them; they are never
# negative supervision (QR-02) and never evaluation gold.
UNKNOWN = "UNKNOWN"


class AnnotationError(ValueError):
    """Only fixed diagnostic codes cross the CLI boundary."""


def require(condition, code):
    if not condition:
        raise AnnotationError(code)


def slug(value):
    return isinstance(value, str) and SLUG.fullmatch(value) is not None


def language(value):
    return isinstance(value, str) and LANGUAGE.fullmatch(value) is not None


def https(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None
    except ValueError:
        return False


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def decode(data):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "DUPLICATE_JSON_KEY")
        return result

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except AnnotationError:
        raise
    except (ValueError, RecursionError):
        raise AnnotationError("INVALID_JSON") from None


def fields(value, names, code):
    require(isinstance(value, dict) and value.keys() == set(names.split()), code)


def categories(values):
    allowed = TARGETS | AUXILIARY_CONTRAST
    require(isinstance(values, list) and bool(values) and all(
        isinstance(label, str) and label in allowed for label in values), "INVALID_CATEGORIES")
    require(len(set(values)) == len(values), "INVALID_CATEGORIES")
    require(any(label in TARGETS for label in values), "INVALID_CATEGORIES")
    return frozenset(values)


@dataclass(frozen=True)
class Document:
    document_id: str
    source_group: str
    source_record: str
    source_sha256: str
    domain: str
    language: str
    segments: tuple[Segment, ...] = field(repr=False)
    targets: frozenset[str]
    # Segment index, local start/end, category, and document-local entity number (PERSON required,
    # ORGANIZATION optional; each category numbers its own entities).
    mentions: tuple[tuple[int, int, int, str, int | None], ...] = field(default=(), repr=False)
    # Segment index and local start/end of uncertain regions (AI releases only), yielded as UNKNOWN spans.
    uncertain: tuple[tuple[int, int, int], ...] = field(default=(), repr=False)

    def __iter__(self):
        offsets = []
        offset = 0
        for segment in self.segments:
            offsets.append(offset)
            offset += len(segment.text) + 1
        yield "\n".join(segment.text for segment in self.segments)
        yield sorted([(offsets[i] + start, offsets[i] + end, label) for i, start, end, label, _ in self.mentions]
                     + [(offsets[i] + start, offsets[i] + end, UNKNOWN) for i, start, end in self.uncertain])


def document(row, targets):
    fields(row, "document_id source_group source_record source_sha256 domain language segments", "INVALID_DOCUMENT")
    require(all(slug(row[key]) for key in ("document_id", "source_group", "source_record", "domain")),
            "INVALID_PROVENANCE")
    require(isinstance(row["source_sha256"], str) and SHA256.fullmatch(row["source_sha256"]), "INVALID_PROVENANCE")
    require(language(row["language"]), "INVALID_LANGUAGE")
    require(isinstance(row["segments"], list) and 0 < len(row["segments"]) <= 5000, "INVALID_SEGMENTS")
    segments = []
    for i, value in enumerate(row["segments"]):
        require(isinstance(value, str) and len(value) <= 100_000, "INVALID_SEGMENT")
        try:
            segments.append(Segment(str(i), value))
        except ValueError:
            raise AnnotationError("INVALID_SEGMENT") from None
    require(any(segment.text.strip() for segment in segments), "EMPTY_DOCUMENT")
    return Document(row["document_id"], row["source_group"], row["source_record"], row["source_sha256"],
                    row["domain"], row["language"], tuple(segments), targets)


def blank(char):
    return char.isspace() or unicodedata.category(char) in {"Cf", "Cc"}


def mentions(doc, values, *, with_surface, require_links=True):
    require(isinstance(values, list) and len(values) <= 20_000, "INVALID_MENTIONS")
    found, keys, aliases = [], set(), {}
    for value in values:
        require(isinstance(value, list) and len(value) == (6 if with_surface else 5), "INVALID_MENTION")
        i, start, end, label, entity = value[:5]
        require(type(i) is int and 0 <= i < len(doc.segments), "INVALID_SEGMENT_INDEX")
        try:
            surface = doc.segments[i].read_span(start, end)
        except (TypeError, ValueError):
            raise AnnotationError("INVALID_OFFSET") from None
        require(not blank(surface[0]) and not blank(surface[-1]) and "\n" not in surface and "\r" not in surface,
                "INVALID_BOUNDARY")
        require(not with_surface or surface == value[5], "SURFACE_MISMATCH")
        require(isinstance(label, str) and label in doc.targets, "UNDECLARED_CATEGORY")
        if label == "PERSON":
            linked = (type(entity) is int and 0 < entity <= 20_000) or (entity is None and not require_links)
        elif label == "ORGANIZATION":
            # Optional organization identity (gold for repeated-organization consistency and merges).
            linked = entity is None or (type(entity) is int and 0 < entity <= 20_000)
        else:
            linked = entity is None
        require(linked, "INVALID_ENTITY_LINK")
        key = i, start, end, label
        require(key not in keys, "DUPLICATE_MENTION")
        keys.add(key)
        found.append((*key, entity))
    ordered, counts = [], Counter()
    for i, start, end, label, entity in sorted(found):
        if entity is not None:
            if (label, entity) not in aliases:
                counts[label] += 1
                aliases[(label, entity)] = counts[label]
            entity = aliases[(label, entity)]
        ordered.append((i, start, end, label, entity))
    return tuple(ordered)


def inventory(data):
    value = decode(data)
    fields(value, "format categories documents", "INVALID_INVENTORY")
    require(value["format"] == FORMAT, "INVALID_FORMAT")
    targets = categories(value["categories"])
    rows = value["documents"]
    require(isinstance(rows, list) and bool(rows), "INVALID_DOCUMENT_COUNT")
    records = {}
    for row in rows:
        doc = document(row, targets)
        require(doc.document_id not in records, "DUPLICATE_DOCUMENT")
        records[doc.document_id] = (doc, row)
    return records


def review(records, source_hash, data, expected):
    value = decode(data)
    fields(value, "inventory_sha256 reviewer documents", "INVALID_REVIEW")
    require(value["inventory_sha256"] == source_hash and slug(value["reviewer"]), "INVALID_REVIEW")
    require(isinstance(value["documents"], dict) and value["documents"].keys() == expected, "INCOMPLETE_REVIEW")
    reviewed = {}
    for key, result in value["documents"].items():
        fields(result, "complete mentions", "INVALID_REVIEW")
        require(result["complete"] is True, "INCOMPLETE_REVIEW")
        reviewed[key] = mentions(records[key][0], result["mentions"], with_surface=True)
    return value["reviewer"], reviewed


def uncertain_regions(doc, values, found):
    """Validated uncertain regions [segment, start, end]: in bounds, trimmed, disjoint from every
    mention and from each other."""
    require(isinstance(values, list) and len(values) <= 20_000, "INVALID_UNCERTAIN")
    regions = []
    for value in values:
        require(isinstance(value, list) and len(value) == 3, "INVALID_UNCERTAIN")
        i, start, end = value
        require(type(i) is int and 0 <= i < len(doc.segments), "INVALID_SEGMENT_INDEX")
        try:
            surface = doc.segments[i].read_span(start, end)
        except (TypeError, ValueError):
            raise AnnotationError("INVALID_OFFSET") from None
        require(not blank(surface[0]) and not blank(surface[-1]) and "\n" not in surface, "INVALID_BOUNDARY")
        regions.append((i, start, end))
    regions.sort()
    for a, b in zip(regions, regions[1:]):
        require(a[0] != b[0] or a[2] <= b[1], "OVERLAPPING_UNCERTAIN")
    require(not any(r[0] == m[0] and r[1] < m[2] and m[1] < r[2] for r in regions for m in found),
            "UNCERTAIN_OVERLAPS_MENTION")
    return tuple(regions)


def release_rows(data, release_format=FORMAT):
    require(0 < len(data) <= MAX_BYTES and data.endswith(b"\n"), "INVALID_RELEASE")
    seen = set()
    for line in data[:-1].split(b"\n"):
        value = decode(line)
        if release_format == AI_FORMAT and isinstance(value, dict) and "uncertain" in value:
            fields(value, "format categories document mentions uncertain", "INVALID_RELEASE")
        else:
            fields(value, "format categories document mentions", "INVALID_RELEASE")
        require(value["format"] == release_format, "INVALID_FORMAT")
        doc = document(value["document"], categories(value["categories"]))
        require(doc.document_id not in seen, "DUPLICATE_DOCUMENT")
        seen.add(doc.document_id)
        found = mentions(doc, value["mentions"], with_surface=False, require_links=release_format in LINKED_FORMATS)
        yield Document(doc.document_id, doc.source_group, doc.source_record, doc.source_sha256, doc.domain,
                       doc.language, doc.segments, doc.targets, found,
                       uncertain_regions(doc, value["uncertain"], found) if "uncertain" in value else ())


def verify_raw_sources(records, raw_path):
    raw = local(raw_path)
    verified_sources = {}
    for doc, _ in records.values():
        if doc.source_record not in verified_sources:
            verified_sources[doc.source_record] = digest(read(raw / doc.source_record))
        require(verified_sources[doc.source_record] == doc.source_sha256, "SOURCE_CHECKSUM_MISMATCH")


def verify_sources(records, source_hash, rights_path, raw_path):
    rights = decode(read(rights_path))
    fields(rights, "inventory_sha256 status content_terms annotation_terms review_record", "RIGHTS_REQUIRED")
    require(rights["inventory_sha256"] == source_hash and rights["status"] == "approved_public_redistribution"
            and all(https(rights[key]) for key in ("content_terms", "annotation_terms", "review_record")),
            "RIGHTS_REQUIRED")
    verify_raw_sources(records, raw_path)


# Review sheets: one plain-text file per document for reviewers who do not edit JSON. Each
# segment is one line "NNNN| text"; a reviewer only inserts marks [[ИМЯ-n:surface]] (PERSON with
# its document-local person number) or [[ОРГ:surface]] (ORGANIZATION; [[ОРГ-n:surface]] adds an optional
# document-local organization number for identity gold) and sets the status line.
# Lines starting with "#" are instructions or adjudication context and are ignored on import.
SHEET_MARK = re.compile(r"\[\[(?:ИМЯ(?=-[1-9])|(?P<org>ОРГ(?:АНИЗАЦИЯ)?))(?:-(?P<entity>[1-9][0-9]{0,4}))?"
                        r":(?P<surface>.+?)\]\]")
SHEET_LINE = re.compile(r"(?P<index>[0-9]{4,5})\| ?(?P<text>.*)\Z")
SHEET_DONE = "# Статус: ГОТОВО"
SHEET_TODO = "# Статус: НЕ ГОТОВО"
SHEET_HELP = ("# Не меняйте текст и строки с «#», кроме строки статуса. Добавляйте только пометки "
              "[[ИМЯ-1:Фамилия И.О.]] и [[ОРГ:название]]. Правила: annotation-guide.ru.md")


def sheet_name(number, document_id):
    return f"{number:03d}-{document_id}.txt"


def marked(segment, mentions):
    """One segment with its mentions written as sheet marks (mentions do not overlap)."""
    text, parts, position = segment.text, [], 0
    for start, end, label, entity in sorted(mentions):
        require(start >= position, "OVERLAPPING_MENTIONS")
        tag = f"ИМЯ-{entity}" if label == "PERSON" else (f"ОРГ-{entity}" if entity else "ОРГ")
        parts += [text[position:start], f"[[{tag}:{text[start:end]}]]"]
        position = end
    return "".join(parts) + text[position:]


def by_segment(doc, values):
    lines = {}
    for i, start, end, label, entity in values:
        lines.setdefault(i, []).append((start, end, label, entity))
    return lines


def render_sheet(doc, values=(), complete=False, context=None):
    """A review sheet; `context` maps a segment index to comment lines shown above it."""
    require(all("[[" not in segment.text and "]]" not in segment.text for segment in doc.segments),
            "SHEET_MARKUP_IN_SOURCE")
    lines = by_segment(doc, values)
    out = [f"# Документ: {doc.document_id}", f"# Тип документа: {doc.domain}",
           SHEET_DONE if complete else SHEET_TODO, SHEET_HELP]
    for i, segment in enumerate(doc.segments):
        out += (context or {}).get(i, [])
        out.append(f"{i + 1:04d}| {marked(segment, lines.get(i, []))}")
    return ("\n".join(out) + "\n").encode("utf-8")


def parse_sheet(doc, data):
    """Mentions and completion of one sheet. The text without marks must equal the inventory
    exactly, so any accidental edit is refused instead of shifting offsets."""
    text = data.decode("utf-8-sig") if data.startswith(b"\xef\xbb\xbf") else data.decode("utf-8")
    complete, seen, values = False, set(), []
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if not line.strip():
            continue
        if line.startswith("#"):
            if line.strip().startswith("# Статус:"):
                complete = line.strip() == SHEET_DONE
            continue
        row = SHEET_LINE.match(line.rstrip())
        if row is None:
            raise AnnotationError(f"SHEET_LINE_CHANGED {doc.document_id}:{number}")
        i = int(row["index"]) - 1
        if not 0 <= i < len(doc.segments) or i in seen:
            raise AnnotationError(f"SHEET_LINE_CHANGED {doc.document_id}:{number}")
        seen.add(i)
        source, plain, position = row["text"], [], 0
        for mark in SHEET_MARK.finditer(source):
            plain.append(source[position:mark.start()])
            start = sum(map(len, plain))
            surface = mark["surface"].strip(" ")  # "[[ОРГ: X]]" is read as "[[ОРГ:X]]"
            plain.append(surface)
            label = "ORGANIZATION" if mark["org"] else "PERSON"
            values.append([i, start, start + len(surface), label,
                           int(mark["entity"]) if mark["entity"] else None, surface])
            position = mark.end()
        plain.append(source[position:])
        joined = "".join(plain)
        if "[[" in joined or "]]" in joined:
            raise AnnotationError(f"SHEET_MARK_MALFORMED {doc.document_id}:{number}")
        if joined != doc.segments[i].text.rstrip():
            raise AnnotationError(f"SHEET_TEXT_CHANGED {doc.document_id}:{number}")
    if seen != set(range(len(doc.segments))):
        raise AnnotationError(f"SHEET_LINE_MISSING {doc.document_id}")
    try:
        mentions(doc, values, with_surface=True)
    except AnnotationError as exc:
        raise AnnotationError(f"{exc} {doc.document_id}") from None
    return complete, values


def sheet_documents(records, only):
    """Documents of a sheet set: all, or those listed in a `compare` output."""
    if only is None:
        return sorted(records)
    value = decode(read(only))
    fields(value, "inventory_sha256 reviewer documents", "INVALID_REVIEW")
    require(isinstance(value["documents"], dict) and value["documents"].keys() <= records.keys(), "INVALID_REVIEW")
    return sorted(value["documents"])


def sheet_files(folder, records, keys):
    order = {key: number for number, key in enumerate(sorted(records), 1)}
    return {key: local(folder) / sheet_name(order[key], key) for key in keys}



def _span_f1(both: int, first_only: int, second_only: int) -> float | None:
    denom = 2 * both + first_only + second_only
    return round(2.0 * both / denom, 4) if denom else None


def _overlap_counts(first: set[tuple], second: set[tuple], label: str) -> tuple[int, int, int]:
    a = [m for m in first if m[3] == label]
    b = [m for m in second if m[3] == label]
    # One broad mark cannot earn credit for several independent mentions.
    remaining = [set(a), set(b)]
    matched = 0
    events = [(m[0], m[2], m[1], side, m) for side, marks in enumerate(remaining) for m in marks]
    for segment, end, start, side, mark in sorted(events):
        if mark not in remaining[side]:
            continue
        remaining[side].remove(mark)
        opposite = remaining[1 - side]
        partner = min((m for m in opposite if m[0] == segment and m[1] < end and start < m[2]),
                      key=lambda m: (m[2], m[1]), default=None)
        if partner:
            opposite.remove(partner)
            matched += 1
    return matched, len(a) - matched, len(b) - matched


def agreement(records, primary, secondary, disputed):
    """Counts per document family/category (backward-compatible) plus `_iaa` exact/overlap F1 summary."""
    report = {}
    overall_docs = 0
    overall_disputed = 0
    overall_cats: dict[str, dict[str, int]] = {}
    for key, (doc, _) in records.items():
        family = report.setdefault(doc.domain, {"documents": 0, "disputed": 0})
        family["documents"] += 1
        family["disputed"] += key in disputed
        overall_docs += 1
        overall_disputed += int(key in disputed)
        first = {mention[:4] for mention in primary[key]}
        second = {mention[:4] for mention in secondary[key]}
        for label in sorted(doc.targets):
            counts = family.setdefault(label, {"both": 0, "first_only": 0, "second_only": 0})
            both = sum(1 for m in first & second if m[3] == label)
            fo = sum(1 for m in first - second if m[3] == label)
            so = sum(1 for m in second - first if m[3] == label)
            ov_m, ov_fo, ov_so = _overlap_counts(first, second, label)
            counts["both"] += both
            counts["first_only"] += fo
            counts["second_only"] += so
            ov = overall_cats.setdefault(label, {
                "both": 0, "first_only": 0, "second_only": 0,
                "overlap_first_matched": 0, "overlap_first_only": 0, "overlap_second_only": 0,
            })
            ov["both"] += both
            ov["first_only"] += fo
            ov["second_only"] += so
            ov["overlap_first_matched"] += ov_m
            ov["overlap_first_only"] += ov_fo
            ov["overlap_second_only"] += ov_so
    iaa = {"documents": overall_docs, "disputed": overall_disputed}
    for label, counts in sorted(overall_cats.items()):
        counts["exact_f1"] = _span_f1(counts["both"], counts["first_only"], counts["second_only"])
        counts["overlap_f1"] = _span_f1(
            counts["overlap_first_matched"], counts["overlap_first_only"], counts["overlap_second_only"]
        )
        iaa[label] = counts
    report["_iaa"] = iaa
    return report


def local(path):
    resolved = path.resolve()
    require(not resolved.is_relative_to(ROOT) and not str(resolved).startswith("\\\\"), "OUTSIDE_REPOSITORY_REQUIRED")
    return resolved


def read(path):
    with local(path).open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "INPUT_TOO_LARGE")
    return data


def publish_local(path, data):
    """Publish one immutable file atomically. A concurrent run cannot overwrite it."""
    path = local(path)
    require(len(data) <= MAX_BYTES, "OUTPUT_TOO_LARGE")
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        candidate = Path(staging) / "staged"
        with candidate.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(candidate, path)
        except FileExistsError:
            raise
        except OSError:
            # Cloud/virtual drives may reject hard links; O_CREAT | O_EXCL preserves non-overwrite atomicity.
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags, 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
            except BaseException:
                path.unlink(missing_ok=True)
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("review-template")
    init.add_argument("reviewer")
    init.add_argument("output", type=Path)
    locate = sub.add_parser("locate", help="read one exact surface from stdin and print its offsets")
    locate.add_argument("document")
    locate.add_argument("segment", type=int)
    sheets = sub.add_parser("sheets", help="write one plain-text review sheet per document")
    sheets.add_argument("folder", type=Path)
    sheets.add_argument("--only", type=Path, help="a compare output: sheets of the disputed documents only")
    adjudicate = sub.add_parser("adjudication-sheets", help="disputed documents with both reviews as comments")
    adjudicate.add_argument("primary", type=Path)
    adjudicate.add_argument("secondary", type=Path)
    adjudicate.add_argument("disputed", type=Path)
    adjudicate.add_argument("folder", type=Path)
    imported = sub.add_parser("import-sheets", help="check sheets; with an output, write the review JSON")
    imported.add_argument("folder", type=Path)
    imported.add_argument("--reviewer", required=True)
    imported.add_argument("--only", type=Path, help="the compare output an adjudication answers")
    imported.add_argument("--output", type=Path)
    learning = sub.add_parser("assemble-learning")
    learning.add_argument("annotations", type=Path)
    learning.add_argument("output", type=Path)
    learning.add_argument("--rights", required=True, type=Path)
    learning.add_argument("--raw", required=True, type=Path)
    agent = sub.add_parser("assemble-agent", help="assemble a complete single-agent self-verified R2 release")
    agent.add_argument("review", type=Path)
    agent.add_argument("output", type=Path)
    agent.add_argument("--raw", type=Path, help="verify source file SHA-256s in this directory")
    for action in ("compare", "assemble"):
        command = sub.add_parser(action)
        command.add_argument("primary", type=Path)
        command.add_argument("secondary", type=Path)
        command.add_argument("output", type=Path)
        if action == "assemble":
            command.add_argument("--adjudication", type=Path)
            command.add_argument("--rights", required=True, type=Path)
            command.add_argument("--raw", required=True, type=Path)
    args = parser.parse_args()
    try:
        data = read(args.inventory)
        source_hash = digest(data)
        records = inventory(data)
        if args.action == "locate":
            require(args.document in records, "INVALID_DOCUMENT")
            segments = records[args.document][0].segments
            require(0 <= args.segment < len(segments), "INVALID_SEGMENT_INDEX")
            surface = sys.stdin.readline(100_001).rstrip("\r\n")
            require(0 < len(surface) <= 100_000, "INVALID_SURFACE")
            source = segments[args.segment].text
            start = source.find(surface)
            while start != -1:
                print(f"{start}\t{start + len(surface)}")
                start = source.find(surface, start + 1)
            return 0
        if args.action == "review-template":
            require(slug(args.reviewer), "INVALID_REVIEWER")
            result = {"inventory_sha256": source_hash, "reviewer": args.reviewer, "documents": {
                key: {"complete": False, "mentions": []} for key in records}}
            publish_local(args.output, encode(result))
            return 0
        if args.action == "sheets":
            folder = local(args.folder)
            folder.mkdir(parents=False, exist_ok=False)
            for key, path in sheet_files(folder, records, sheet_documents(records, args.only)).items():
                publish_local(path, render_sheet(records[key][0]))
            return 0
        if args.action == "adjudication-sheets":
            first, primary = review(records, source_hash, read(args.primary), records.keys())
            second, secondary = review(records, source_hash, read(args.secondary), records.keys())
            folder = local(args.folder)
            folder.mkdir(parents=False, exist_ok=False)
            for key, path in sheet_files(folder, records, sheet_documents(records, args.disputed)).items():
                doc = records[key][0]
                a, b = by_segment(doc, primary[key]), by_segment(doc, secondary[key])
                context = {i: [f"# A: {marked(doc.segments[i], a.get(i, []))}",
                               f"# Б: {marked(doc.segments[i], b.get(i, []))}"]
                           for i in range(len(doc.segments)) if a.get(i, []) != b.get(i, [])}
                agreed = [m for m in primary[key] if not context.get(m[0])]
                publish_local(path, render_sheet(doc, agreed, context=context))
            return 0
        if args.action == "import-sheets":
            require(slug(args.reviewer), "INVALID_REVIEWER")
            keys = sheet_documents(records, args.only)
            documents, total = {}, 0
            for key, path in sheet_files(args.folder, records, keys).items():
                require(path.is_file(), f"SHEET_MISSING {key}")
                complete, values = parse_sheet(records[key][0], read(path))
                documents[key] = {"complete": complete, "mentions": values}
                total += len(values)
            done = sum(result["complete"] for result in documents.values())
            if args.output is not None:
                publish_local(args.output, encode({"inventory_sha256": source_hash, "reviewer": args.reviewer,
                                                   "documents": documents}))
            print(f"documents={len(documents)} complete={done} mentions={total}")
            return 0
        if args.action == "assemble-learning":
            value = decode(read(args.annotations))
            fields(value, "inventory_sha256 documents", "INVALID_ANNOTATIONS")
            require(value["inventory_sha256"] == source_hash and isinstance(value["documents"], dict)
                    and value["documents"].keys() == records.keys(), "INVALID_ANNOTATIONS")
            verify_sources(records, source_hash, args.rights, args.raw)
            release = b"".join(encode({"format": RESEARCH_FORMAT, "categories": sorted(doc.targets),
                                      "document": row, "mentions": mentions(
                                          doc, value["documents"][key], with_surface=True, require_links=False)})
                               for key, (doc, row) in sorted(records.items()))
            publish_local(args.output, release)
            print(f"documents={len(records)} sha256={digest(release)}")
            return 0
        if args.action == "assemble-agent":
            _, reviewed = review(records, source_hash, read(args.review), records.keys())
            if args.raw is not None:
                verify_raw_sources(records, args.raw)
            release = b"".join(encode({"format": AGENT_FORMAT, "categories": sorted(records[key][0].targets),
                                      "document": records[key][1], "mentions": reviewed[key]})
                               for key in sorted(records))
            publish_local(args.output, release)
            total = sum(len(v) for v in reviewed.values())
            print(f"documents={len(records)} mentions={total} sha256={digest(release)}")
            return 0
        first, primary = review(records, source_hash, read(args.primary), records.keys())
        second, secondary = review(records, source_hash, read(args.secondary), records.keys())
        require(first != second, "REVIEWERS_MUST_DIFFER")
        disputed = {key for key in records if primary[key] != secondary[key]}
        if args.action == "compare":
            result = {"inventory_sha256": source_hash, "reviewer": None, "documents": {
                key: {"complete": False, "mentions": []} for key in disputed}}
            publish_local(args.output, encode(result))
            print(json.dumps(agreement(records, primary, secondary, disputed), ensure_ascii=False, sort_keys=True))
            return 0
        if disputed or args.adjudication:
            require(args.adjudication is not None, "ADJUDICATION_REQUIRED")
            third, resolved = review(records, source_hash, read(args.adjudication), disputed)
            require(third not in {first, second}, "REVIEWERS_MUST_DIFFER")
            primary.update(resolved)
        verify_sources(records, source_hash, args.rights, args.raw)
        release = b"".join(encode({"format": FORMAT, "categories": sorted(records[key][0].targets),
                                  "document": records[key][1], "mentions": primary[key]}) for key in sorted(records))
        publish_local(args.output, release)
        print(f"documents={len(records)} adjudicated={len(disputed)} sha256={digest(release)}")
        return 0
    except AnnotationError as exc:
        print(str(exc), file=sys.stderr)
    except OSError:
        print("ANNOTATION_IO_FAILED", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
