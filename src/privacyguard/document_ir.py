"""Versioned local document and coverage contracts."""

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum

from .segments import Segment


EXTRACTION_VERSION = "stage4.v1"
MAX_INPUT = 64 * 1024 * 1024
MAX_OUTPUT = 128 * 1024 * 1024
MAX_ITEMS = 500_000
MAX_VALUE = 500_000
MAX_REPLACEMENT = 200
Path = tuple[str, ...]
_PATH = re.compile(r"[a-z_]{1,28}(?:\.[1-9][0-9]{0,8})?")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,6})?")
_PATH_COMPONENTS = frozenset("""
    document table row cell page appearance image_resources form_resources font_mapping visual_class
    block text_verification trailer object metadata producer language content_grammar
    resource_xobject resource_extgstate resource_pattern resource_shading resource_properties
    parser_warning part part_name attributes unmapped_text item layout attribute text
    paragraph heading children nested_content body header footer relationship auxiliary
    tail string style cell_type formula_attribute formula_cache inline_cache
    visibility authors comments author comment extra workbook sheet name expression thumbnail
    slide notes slide_layout slide_master notes_master handout_master structure
""".split())
_INVENTORY_KINDS = frozenset("""
    document value row header_row page image appearance text_appearance images resources
    fonts block text_check metadata pdf_object content markup layout text_run
    text_control table cell body header footer part relationship sheet_data header_footer
    tables table_reference comment_group sheet defined_names defined_name thumbnail slide notes
    structure
""".split())


class DocumentFormat(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    CSV = "csv"
    TEXT = "txt"


_SOURCE_FORMATS = frozenset({DocumentFormat.CSV, DocumentFormat.TEXT})


class CoverageStatus(StrEnum):
    PROCESSED = "PROCESSED"
    OMITTED_BY_DESIGN = "OMITTED_BY_DESIGN"
    UNSUPPORTED = "UNSUPPORTED"


class Issue(StrEnum):
    INPUT_INVALID = "INPUT_INVALID"
    FORMAT_INVALID = "FORMAT_INVALID"
    RESOURCE_LIMIT = "RESOURCE_LIMIT"
    SANDBOX_UNAVAILABLE = "SANDBOX_UNAVAILABLE"
    PARSER_TIMEOUT = "PARSER_TIMEOUT"
    PARSER_FAILED = "PARSER_FAILED"
    RESPONSE_INVALID = "RESPONSE_INVALID"
    ENCODING_INVALID = "ENCODING_INVALID"
    CSV_DIALECT_AMBIGUOUS = "CSV_DIALECT_AMBIGUOUS"
    CSV_STRUCTURE_INVALID = "CSV_STRUCTURE_INVALID"
    OFFICE_ENCRYPTED_OR_LEGACY = "OFFICE_ENCRYPTED_OR_LEGACY"
    OFFICE_PART_UNSUPPORTED = "OFFICE_PART_UNSUPPORTED"
    OFFICE_MARKUP_UNSUPPORTED = "OFFICE_MARKUP_UNSUPPORTED"
    OFFICE_EXTERNAL_RELATIONSHIP = "OFFICE_EXTERNAL_RELATIONSHIP"
    OFFICE_RELATIONSHIP_UNSUPPORTED = "OFFICE_RELATIONSHIP_UNSUPPORTED"
    FORMULA_UNVERIFIED = "FORMULA_UNVERIFIED"
    PDF_ENCRYPTED = "PDF_ENCRYPTED"
    PDF_IMAGE = "PDF_IMAGE"
    PDF_SCAN_ONLY = "PDF_SCAN_ONLY"
    PDF_MIXED_CONTENT = "PDF_MIXED_CONTENT"
    PDF_ATTACHMENT = "PDF_ATTACHMENT"
    PDF_FORM = "PDF_FORM"
    PDF_FEATURE_UNSUPPORTED = "PDF_FEATURE_UNSUPPORTED"
    PDF_TEXT_UNVERIFIED = "PDF_TEXT_UNVERIFIED"
    OUTPUT_UNSUPPORTED = "OUTPUT_UNSUPPORTED"
    OUTPUT_UNVERIFIED = "OUTPUT_UNVERIFIED"


class ValueKind(StrEnum):
    TEXT = "text"
    EMPTY = "empty"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    ERROR = "error"
    FORMULA = "formula"


class ElementType(StrEnum):
    PDF_BLOCK = "block"
    WORD_PARAGRAPH = "paragraph"
    WORD_HEADING = "heading"
    CELL = "cell"
    HEADER = "header"
    FOOTER = "footer"
    COMMENT = "comment"
    SHARED_STRING = "string"
    METADATA = "metadata"


class IngestionError(Exception):
    """An error with a stable code and no document material."""

    def __init__(self, code: Issue) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True, slots=True)
class Locator:
    path: Path
    bbox: tuple[float, float, float, float] | None = None
    source_range: tuple[int, int] | None = None
    fragments: tuple[tuple[int, int, int], ...] = ()
    hidden: bool = False


@dataclass(frozen=True, slots=True)
class DocumentElement:
    locator: Locator
    kind: ValueKind
    segment: Segment
    lexical: str | None = field(default=None, repr=False)

    @property
    def element_type(self) -> ElementType:
        role = self.locator.path[-1].split(".", 1)[0]
        if role in ElementType:
            return ElementType(role)
        return ElementType.METADATA

    @property
    def decimal(self):
        """Interpret OOXML numeric storage exactly, without applying display styles."""
        if self.kind is not ValueKind.NUMBER:
            return None
        from decimal import Decimal

        return Decimal(self.segment.text)


@dataclass(frozen=True, slots=True)
class InventoryItem:
    path: Path
    kind: str


@dataclass(frozen=True, slots=True)
class CoverageReport:
    inventory: tuple[InventoryItem, ...]
    processed: frozenset[Path]
    unsupported: tuple[tuple[Path, Issue], ...]
    # Stage 4 has no approved projection constructor that could prove an omission.
    omitted_by_design: frozenset[Path] = field(default=frozenset(), init=False)

    @property
    def complete(self) -> bool:
        required = {item.path for item in self.inventory}
        return bool(required) and len(required) == len(self.inventory) and not self.unsupported and required == self.processed

    def status(self, path: Path) -> CoverageStatus:
        if path in self.processed:
            return CoverageStatus.PROCESSED
        if path in self.omitted_by_design:
            return CoverageStatus.OMITTED_BY_DESIGN
        if any(candidate == path for candidate, _ in self.unsupported):
            return CoverageStatus.UNSUPPORTED
        raise KeyError("Unknown inventory path")


@dataclass(frozen=True, slots=True)
class DocumentIR:
    document_id: str
    document_version: int
    format: DocumentFormat
    coverage: CoverageReport
    elements: tuple[DocumentElement, ...] = field(repr=False)
    extraction_version: str = field(default=EXTRACTION_VERSION, init=False)

    @property
    def complete(self) -> bool:
        return self.coverage.complete


def valid_number(value: str) -> bool:
    return len(value) <= 1024 and _NUMBER.fullmatch(value) is not None


def _path(value: object, valid_parts: set[str] | None = None) -> Path:
    if type(value) is not list or not 1 <= len(value) <= 24:
        raise ValueError
    for part in value:
        if valid_parts is not None and type(part) is str and part in valid_parts:
            continue
        if (type(part) is not str or _PATH.fullmatch(part) is None
                or part.split(".", 1)[0] not in _PATH_COMPONENTS):
            raise ValueError
        if valid_parts is not None and len(valid_parts) < 65_536:
            valid_parts.add(part)
    return tuple(value)


def _range(value: list[int], maximum: int) -> tuple[int, int]:
    if type(value) is not list or len(value) != 2:
        raise ValueError
    start, end = value
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= maximum:
        raise ValueError
    return start, end


def decode_ir(
    payload: object, document_id: str, version: int, format: DocumentFormat,
) -> DocumentIR:
    """Validate the worker wire contract and assign identifiers in Core."""
    if (
        type(payload) is not list or len(payload) != 4
        or any(type(group) is not list or len(group) > MAX_ITEMS for group in payload)
    ):
        raise ValueError
    inventory, processed, unsupported, records = payload

    items = []
    valid_parts: set[str] = set()
    for path, kind in inventory:
        if type(kind) is not str or kind not in _INVENTORY_KINDS:
            raise ValueError
        items.append(InventoryItem(_path(path, valid_parts), kind))
    catalog = {item.path: item for item in items}

    def reference(raw: object) -> Path:
        # Only exact references to already validated inventory paths are legal. Keep
        # one tuple (and one set of component strings) per path in the resulting IR.
        if type(raw) is not list or not 1 <= len(raw) <= 24 or any(type(part) is not str for part in raw):
            raise ValueError
        item = catalog.get(tuple(raw))
        if item is None:
            raise ValueError
        return item.path

    done = frozenset(reference(path) for path in processed)
    issues = tuple((reference(path), Issue(code)) for path, code in unsupported)
    failed = {path for path, _ in issues}
    if (
        len(catalog) != len(items) or len(done) != len(processed)
        or len(failed) != len(issues) or len(done) + len(failed) != len(catalog) or done & failed
        or ("document",) not in done or catalog[("document",)].kind != "document"
    ):
        raise ValueError
    anchors = {
        DocumentFormat.PDF: {"page"}, DocumentFormat.DOCX: {"body"},
        DocumentFormat.XLSX: {"sheet"}, DocumentFormat.PPTX: {"slide"}, DocumentFormat.CSV: {"row", "header_row"},
        DocumentFormat.TEXT: {"body"},
    }
    if not any(item.kind in anchors[format] for item in items):
        raise ValueError
    elements = []
    seen: set[Path] = set()
    issue_by_path = dict(issues)
    previous_source_end = -1
    for raw_path, raw_kind, value, lexeme, bbox, source, fragments, hidden in records:
        path = reference(raw_path)
        kind = ValueKind(raw_kind)
        if (
            path in seen or catalog[path].kind != "value"
            # Only a formula outside the verified grammar may be an unprocessed value.
            or (path in failed and (kind is not ValueKind.FORMULA
                                    or issue_by_path[path] is not Issue.FORMULA_UNVERIFIED))
            or (kind not in {ValueKind.TEXT, ValueKind.EMPTY} and format is not DocumentFormat.XLSX)
            or type(value) is not str or len(value) > MAX_VALUE
            or (lexeme is not None and (type(lexeme) is not str or len(lexeme) > MAX_VALUE))
            or (kind is ValueKind.NUMBER and not valid_number(value))
            or (kind is ValueKind.BOOLEAN and value not in {"0", "1"})
            or (kind is ValueKind.EMPTY and value != "")
            or type(hidden) is not bool or type(fragments) is not list
        ):
            raise ValueError
        if bbox is not None and (
            type(bbox) is not list or len(bbox) != 4
            or any(type(n) not in (float, int) or not math.isfinite(n) for n in bbox)
            or bbox[0] > bbox[2] or bbox[1] > bbox[3]
        ):
            raise ValueError
        is_pdf_block = format is DocumentFormat.PDF and path[-1].startswith("block.")
        if is_pdf_block != (bbox is not None) or (format in _SOURCE_FORMATS) != (source is not None):
            raise ValueError
        source_range = _range(source, MAX_INPUT) if source is not None else None
        if source_range is not None:
            start, end = source_range
            if start <= previous_source_end or lexeme is None or len(lexeme) != end - start or fragments or hidden:
                raise ValueError
            previous_source_end = end
        runs = []
        previous_index = previous_end = 0
        for index, start, end in fragments:
            _range([start, end], len(value))
            if type(index) is not int or not previous_index < index <= MAX_ITEMS or start != previous_end:
                raise ValueError
            previous_index, previous_end = index, end
            runs.append((index, start, end))
        if runs and previous_end != len(value):
            raise ValueError
        locator = Locator(
            path, tuple(bbox) if bbox is not None else None,
            source_range, tuple(runs), hidden,
        )
        segment = Segment(f"{document_id}:{version}:{len(elements) + 1}", value)
        elements.append(DocumentElement(locator, kind, segment, lexeme))
        seen.add(path)
    if len(seen) != sum(item.kind == "value" for item in items):
        raise ValueError
    return DocumentIR(
        document_id, version, format, CoverageReport(tuple(items), done, issues), tuple(elements),
    )
