"""Offline annotation intake for already extracted research text."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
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
DOCUMENT_FORMATS = {FORMAT, RESEARCH_FORMAT, AI_FORMAT}
LINKED_FORMATS = {FORMAT, AI_FORMAT}
MAX_BYTES = 32 * 1024 * 1024
SLUG = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
LANGUAGE = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*\Z")
TARGETS = CATEGORIES.keys() - REVIEW_ONLY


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
    require(isinstance(values, list) and bool(values) and all(
        isinstance(label, str) and label in TARGETS for label in values), "INVALID_CATEGORIES")
    require(len(set(values)) == len(values), "INVALID_CATEGORIES")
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
    # Segment index, local start/end, category, and document-local entity number (PERSON only).
    mentions: tuple[tuple[int, int, int, str, int | None], ...] = field(default=(), repr=False)

    def __iter__(self):
        offsets = []
        offset = 0
        for segment in self.segments:
            offsets.append(offset)
            offset += len(segment.text) + 1
        yield "\n".join(segment.text for segment in self.segments)
        yield [(offsets[i] + start, offsets[i] + end, label) for i, start, end, label, _ in self.mentions]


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
        require((type(entity) is int and 0 < entity <= 20_000) or (entity is None and not require_links)
                if label == "PERSON" else entity is None,
                "INVALID_ENTITY_LINK")
        key = i, start, end, label
        require(key not in keys, "DUPLICATE_MENTION")
        keys.add(key)
        found.append((*key, entity))
    ordered = []
    for i, start, end, label, entity in sorted(found):
        if entity is not None:
            entity = aliases.setdefault(entity, len(aliases) + 1)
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


def release_rows(data, release_format=FORMAT):
    require(0 < len(data) <= MAX_BYTES and data.endswith(b"\n"), "INVALID_RELEASE")
    seen = set()
    for line in data[:-1].split(b"\n"):
        value = decode(line)
        fields(value, "format categories document mentions", "INVALID_RELEASE")
        require(value["format"] == release_format, "INVALID_FORMAT")
        doc = document(value["document"], categories(value["categories"]))
        require(doc.document_id not in seen, "DUPLICATE_DOCUMENT")
        seen.add(doc.document_id)
        yield Document(doc.document_id, doc.source_group, doc.source_record, doc.source_sha256, doc.domain,
                       doc.language, doc.segments, doc.targets,
                       mentions(doc, value["mentions"], with_surface=False,
                                require_links=release_format in LINKED_FORMATS))


def verify_sources(records, source_hash, rights_path, raw_path):
    rights = decode(read(rights_path))
    fields(rights, "inventory_sha256 status content_terms annotation_terms review_record", "RIGHTS_REQUIRED")
    require(rights["inventory_sha256"] == source_hash and rights["status"] == "approved_public_redistribution"
            and all(https(rights[key]) for key in ("content_terms", "annotation_terms", "review_record")),
            "RIGHTS_REQUIRED")
    raw = local(raw_path)
    verified_sources = {}
    for doc, _ in records.values():
        if doc.source_record not in verified_sources:
            verified_sources[doc.source_record] = digest(read(raw / doc.source_record))
        require(verified_sources[doc.source_record] == doc.source_sha256, "SOURCE_CHECKSUM_MISMATCH")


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
        os.link(candidate, path)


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
    learning = sub.add_parser("assemble-learning")
    learning.add_argument("annotations", type=Path)
    learning.add_argument("output", type=Path)
    learning.add_argument("--rights", required=True, type=Path)
    learning.add_argument("--raw", required=True, type=Path)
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
        first, primary = review(records, source_hash, read(args.primary), records.keys())
        second, secondary = review(records, source_hash, read(args.secondary), records.keys())
        require(first != second, "REVIEWERS_MUST_DIFFER")
        disputed = {key for key in records if primary[key] != secondary[key]}
        if args.action == "compare":
            result = {"inventory_sha256": source_hash, "reviewer": None, "documents": {
                key: {"complete": False, "mentions": []} for key in disputed}}
            publish_local(args.output, encode(result))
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
