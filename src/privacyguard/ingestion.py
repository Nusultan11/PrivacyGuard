"""Stable local interfaces for ingestion and document-level protection planning."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from ._extract_csv import DELIMITERS, ENCODINGS
from ._sandbox import ParserSandbox, parse_isolated
from .detection import DetectionContext, DetectionError
from .detection_rules import LANGUAGES
from .document_ir import MAX_INPUT, DocumentFormat, DocumentIR, IngestionError, Issue, Path, decode_ir
from .policies import Action, CategoryRule, Channel, PolicyContext, PolicyDecision, PolicyEngine, Profile


__all__ = ["DocumentAnalysis", "ParserSandbox", "analyze_document", "ingest_document"]


def _nonfinite(_: str) -> None:
    raise ValueError


def ingest_document(
    blob: bytes, format: DocumentFormat | str, *, sandbox: ParserSandbox,
    document_id: UUID | None = None, document_version: int = 1,
    encoding: str | None = None, delimiter: str | None = None, first_row_header: bool = False,
) -> DocumentIR:
    """Extract one blob in a verified worker. Fatal errors return a coded exception."""
    if (
        type(blob) is not bytes or not blob or type(format) not in (str, DocumentFormat)
        or format not in DocumentFormat or (document_id is not None and type(document_id) is not UUID)
        or type(document_version) is not int or not 1 <= document_version <= 2**63 - 1
        or type(first_row_header) is not bool
        or (encoding is not None and (type(encoding) is not str or encoding not in ENCODINGS))
        or (delimiter is not None and (type(delimiter) is not str or delimiter not in DELIMITERS))
    ):
        raise IngestionError(Issue.INPUT_INVALID)
    if len(blob) > MAX_INPUT:
        raise IngestionError(Issue.RESOURCE_LIMIT)
    format = DocumentFormat(format)
    if (
        (format is not DocumentFormat.CSV and (encoding is not None or delimiter is not None))
        or (format not in (DocumentFormat.CSV, DocumentFormat.XLSX) and first_row_header)
    ):
        raise IngestionError(Issue.INPUT_INVALID)
    header = json.dumps([format, len(blob), [encoding, delimiter, first_row_header]]).encode() + b"\n"
    raw = parse_isolated(sandbox, header, blob)
    try:
        response = json.loads(raw.decode("utf-8"), parse_constant=_nonfinite)
        if type(response) is not list or len(response) != 2:
            raise ValueError
        status, payload = response
        if status == "ok":
            return decode_ir(payload, str(document_id or uuid4()), document_version, format)
        if status == "error":
            raise IngestionError(Issue(payload))
        raise ValueError
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError):
        pass
    raise IngestionError(Issue.RESPONSE_INVALID)


@dataclass(frozen=True, slots=True)
class DocumentAnalysis:
    document: DocumentIR = field(repr=False)
    decisions: tuple[tuple[Path, PolicyDecision], ...] = field(repr=False)
    action: Action
    reasons: tuple[str, ...]
    external_action: Action = field(default=Action.BLOCK, init=False)
    _verified: bool = field(default=False, init=False, repr=False, compare=False)
    profile: Profile | None = field(default=None, init=False)


def analyze_document(
    document: DocumentIR, *, access_granted: bool = False,
    profile: Profile | str = Profile.STRICT, language: str = "mixed",
    trusted_fields: Mapping[Path, DetectionContext] | None = None,
    engine: PolicyEngine | None = None,
    category_rules: tuple[CategoryRule, ...] = (),
    required_categories: frozenset[str] = frozenset(),
    required_rules: frozenset[str] = frozenset(),
    checkpoint: Callable[[], None] | None = None,
) -> DocumentAnalysis:
    """Apply local policy. Context labels come from an approved schema keyed by Locator.path."""
    if access_granted is not True:
        return DocumentAnalysis(document, (), Action.BLOCK, ("AUTH_SCOPE_INVALID",))
    if (
        type(profile) not in (str, Profile) or profile not in Profile
        or (engine is not None and not isinstance(engine, PolicyEngine))
    ):
        return DocumentAnalysis(document, (), Action.BLOCK, ("POLICY_CONFIG_INVALID",))
    if type(language) is not str or language not in (*LANGUAGES, "mixed"):
        return DocumentAnalysis(document, (), Action.BLOCK, ("DETECTION_LANGUAGE_UNSUPPORTED",))
    fields = {} if trusted_fields is None else dict(trusted_fields)
    if (
        (fields and not fields.keys() <= {element.locator.path for element in document.elements})
        or any(type(value) is not DetectionContext for value in fields.values())
    ):
        return DocumentAnalysis(document, (), Action.BLOCK, ("POLICY_CONFIG_INVALID",))
    try:
        policy = engine if engine is not None else PolicyEngine()
    except DetectionError as error:
        return DocumentAnalysis(document, (), Action.BLOCK, (error.code,))
    complete = document.complete
    context = PolicyContext(
        channel=Channel.LOCAL, access_granted=True, coverage_complete=complete,
        category_rules=category_rules, required_categories=required_categories, required_rules=required_rules,
    )
    planned = []
    for element in document.elements:
        if checkpoint is not None:
            checkpoint()
        path = element.locator.path
        decision = policy.evaluate(element.segment, profile=profile, context=context, language=language,
                                   detection_context=fields.get(path))
        planned.append((path, decision))
    decisions = tuple(planned)
    if not complete:
        return DocumentAnalysis(document, decisions, Action.BLOCK, ("COVERAGE_INCOMPLETE",))
    present = {decision.action for _, decision in decisions}
    action = next((candidate for candidate in (Action.BLOCK, Action.MASK, Action.TOKENIZE)
                   if candidate in present), Action.ALLOW)
    reasons = {reason for _, decision in decisions if decision.action is action for reason in decision.reasons}
    summary = tuple(sorted(reasons)) if action is not Action.ALLOW else ("LOCAL_ACCESS",)
    result = DocumentAnalysis(document, decisions, action, summary)
    if action is not Action.BLOCK:
        object.__setattr__(result, "_verified", True)
        object.__setattr__(result, "profile", Profile(profile))
    return result
