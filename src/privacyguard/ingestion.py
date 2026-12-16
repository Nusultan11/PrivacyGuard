"""Stable local interfaces for ingestion and document-level protection planning."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from ._extract_csv import DELIMITERS, ENCODINGS
from ._sandbox import ParserSandbox, Sandbox, WindowsSandbox, parse_isolated
from .categories import CATEGORIES
from .detection import DetectionContext, DetectionError, Evidence, Finding
from .detection_rules import LANGUAGES
from .document_ir import MAX_INPUT, DocumentFormat, DocumentIR, ElementType, IngestionError, Issue, Path, decode_ir
from .policies import (
    POLICY_VERSION, Action, CategoryRule, Channel, PolicyContext, PolicyDecision, PolicyEngine, Profile,
    _decide_span,
)
from .validation import Validation


__all__ = [
    "DocumentAnalysis", "ParserSandbox", "ReviewError", "ReviewedSpan", "WindowsSandbox",
    "analyze_document", "apply_review", "ingest_document", "write_document",
]


def _nonfinite(_: str) -> None:
    raise ValueError


def ingest_document(
    blob: bytes, format: DocumentFormat | str, *, sandbox: Sandbox,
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
        (format not in (DocumentFormat.CSV, DocumentFormat.TEXT) and encoding is not None)
        or (format is not DocumentFormat.CSV and delimiter is not None)
        or (format not in (DocumentFormat.CSV, DocumentFormat.XLSX) and first_row_header)
    ):
        raise IngestionError(Issue.INPUT_INVALID)
    header = json.dumps([format, len(blob), [encoding, delimiter, first_row_header]]).encode() + b"\n"
    raw = parse_isolated(sandbox, header, blob)
    try:
        response = json.loads(raw.decode("utf-8"), parse_constant=_nonfinite)
        del raw  # Do not retain the wire buffer while building the validated IR.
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


_CHUNK_ELEMENTS = 1024
_CHUNK_CHARACTERS = 500_000


def _chunks(elements):
    """Consecutive element groups for batched model inference with bounded memory."""
    chunk: list = []
    size = 0
    for element in elements:
        length = len(element.segment.text)
        if chunk and (len(chunk) >= _CHUNK_ELEMENTS or size + length > _CHUNK_CHARACTERS):
            yield chunk
            chunk, size = [], 0
        chunk.append(element)
        size += length
    if chunk:
        yield chunk


def _structured(element) -> bool:
    """Table cells, shared strings, sheet names and Excel defined names hold structure words such as
    «Итого» as often as names; see `Detector.scan`."""
    return element.element_type in (ElementType.CELL, ElementType.SHARED_STRING) or (
        element.element_type is ElementType.METADATA and element.locator.path[-1] == "name")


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
    try:
        for chunk in _chunks(document.elements):
            try:
                policy.prefetch(tuple(element.segment for element in chunk))
            except Exception:
                # A failed submission must not reach review as an ordinary format gap.
                return DocumentAnalysis(document, (), Action.BLOCK, ("COVERAGE_INCOMPLETE",))
            # The default policy and language are fixed for this document. Like model
            # prefetch, share work only for identical inputs in this bounded chunk.
            # Custom engines may be stateful and trusted fields are locator-specific.
            cells: dict[str, PolicyDecision] = {}
            for element in chunk:
                if checkpoint is not None:
                    checkpoint()
                path = element.locator.path
                segment = element.segment
                structured = _structured(element)
                reuse = engine is None and structured and path not in fields and type(segment.text) is str
                prior = cells.get(segment.text) if reuse else None
                if prior is not None and prior.report is not None:
                    findings = tuple(replace(f, segment_id=segment.segment_id) for f in prior.report.findings)
                    report = replace(prior.report, segment_id=segment.segment_id, findings=findings)
                    spans = tuple(replace(span, finding=f) for span, f in zip(prior.spans, findings, strict=True))
                    decision = replace(prior, report=report, spans=spans)
                else:
                    decision = policy.evaluate(segment, profile=profile, context=context, language=language,
                                               detection_context=fields.get(path), structured=structured)
                    if reuse and decision.action is not Action.BLOCK:
                        cells[segment.text] = decision
                planned.append((path, decision))
    finally:
        policy.release()
    planned = _propagate_document_repeats(document, planned, profile=Profile(profile), context=context)
    decisions = tuple(planned)
    if not complete:
        # An element-level block (detection timeout, failed recognizer) must stay visible:
        # only a pure coverage gap may continue to a reviewed text export (PR-07, PR-08).
        blocked = sorted({reason for _, decision in decisions if decision.action is Action.BLOCK
                          for reason in decision.reasons} - {"COVERAGE_INCOMPLETE"})
        return DocumentAnalysis(document, decisions, Action.BLOCK, (*blocked, "COVERAGE_INCOMPLETE"))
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


def write_document(
    blob: bytes, format: DocumentFormat | str, edits: Mapping[Path, tuple[tuple[int, int, str], ...]], *,
    sandbox: Sandbox, encoding: str | None = None, delimiter: str | None = None, first_row_header: bool = False,
) -> bytes:
    """Write replacement spans into a copy of the document inside an isolated worker.

    The result is untrusted until the caller extracts it again and compares every value.
    """
    if (type(blob) is not bytes or not blob or len(blob) > MAX_INPUT or format not in DocumentFormat
            or not isinstance(edits, Mapping) or (not edits and format != DocumentFormat.PDF)):
        raise IngestionError(Issue.INPUT_INVALID)
    format = DocumentFormat(format)
    wire = [[list(path), [[start, end, text] for start, end, text in spans]] for path, spans in edits.items()]
    body = json.dumps(wire, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header = json.dumps(["write", format, len(blob), [encoding, delimiter, first_row_header], len(body)]).encode()
    raw = parse_isolated(sandbox, header + b"\n", body + blob)
    line, separator, document = raw.partition(b"\n")
    try:
        status, payload = json.loads(line.decode("utf-8"), parse_constant=_nonfinite)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise IngestionError(Issue.RESPONSE_INVALID) from None
    if status == "ok" and separator and type(payload) is int and payload == len(document) > 0:
        return document
    if status == "error" and not separator and payload in set(Issue):
        raise IngestionError(Issue(payload))
    raise IngestionError(Issue.RESPONSE_INVALID)


class ReviewError(ValueError):
    """A review cannot be applied; the code names the reason."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ReviewedSpan:
    """A range that a person marked as sensitive in one element."""

    path: Path
    start: int
    end: int
    entity_type: str


_REVIEW_PRIORITY = 100
_ACTION_ORDER = tuple(Action)


def apply_review(
    analysis: DocumentAnalysis, *, keep: frozenset[tuple[Path, int, int]] = frozenset(),
    added: tuple[ReviewedSpan, ...] = (), replaced: frozenset[tuple[Path, int, int]] = frozenset(),
    partial: bool = False,
) -> DocumentAnalysis:
    """Apply a review to a verified local analysis.

    Every finding that is not kept becomes a confirmed range of one category.
    Only categories that are not locked can be kept readable. Added ranges must
    not overlap any remaining finding. A `replaced` finding gives way to the added
    ranges over it (a corrected boundary, a split, a merge or another category): at
    least one added range must overlap it, and a locked finding must be covered whole
    by added ranges of its own category, so an edit never opens any part of it. With
    `partial`, an analysis blocked only by incomplete coverage is reviewed for a text
    export; the result stays unverified and cannot be tokenized or written in the
    original format.
    """
    if (type(analysis) is not DocumentAnalysis or type(keep) is not frozenset or type(added) is not tuple
            or type(replaced) is not frozenset):
        raise ReviewError("REVIEW_INVALID")
    if analysis._verified and analysis.action is not Action.BLOCK and type(analysis.profile) is Profile:
        profile = analysis.profile
    elif (partial is True and analysis.reasons == ("COVERAGE_INCOMPLETE",) and analysis.decisions
          and type(profile := analysis.decisions[0][1].profile) is Profile
          and all(decision.profile is profile for _, decision in analysis.decisions)):
        pass
    else:
        raise ReviewError("REVIEW_INVALID")
    elements = {element.locator.path: element for element in analysis.document.elements}
    by_path: dict[Path, list[ReviewedSpan]] = {}
    for span in added:
        element = elements.get(span.path) if type(span) is ReviewedSpan else None
        if (element is None or type(span.start) is not int or type(span.end) is not int
                or not 0 <= span.start < span.end <= len(element.segment.text)
                or type(span.entity_type) is not str or span.entity_type not in CATEGORIES):
            raise ReviewError("REVIEW_INVALID")
        by_path.setdefault(span.path, []).append(span)
    if keep or replaced:
        unknown = set(keep) | set(replaced)
        for path, decision in analysis.decisions:
            for span in decision.spans:
                unknown.discard((path, span.finding.start, span.finding.end))
        if unknown or keep & replaced:
            raise ReviewError("REVIEW_INVALID")
    context = PolicyContext(channel=Channel.LOCAL, access_granted=True, coverage_complete=True)
    decisions = []
    for path, decision in analysis.decisions:
        segment_id = elements[path].segment.segment_id
        findings = []
        for span in decision.spans:
            finding = span.finding
            if (path, finding.start, finding.end) in keep:
                if any(item.entity_type not in CATEGORIES or CATEGORIES[item.entity_type].locked
                       for item in finding.evidence):
                    raise ReviewError("REVIEW_LOCKED")
                continue
            if (path, finding.start, finding.end) in replaced:
                over = [span for span in by_path.get(path, ()) if span.start < finding.end and finding.start < span.end]
                if not over:
                    raise ReviewError("REVIEW_INVALID")
                if any(item.entity_type not in CATEGORIES or CATEGORIES[item.entity_type].locked
                       for item in finding.evidence) and not _covers(
                        [span for span in over if span.entity_type == finding.entity_type], finding.start, finding.end):
                    raise ReviewError("REVIEW_LOCKED")
                continue
            confirmed = Evidence(finding.entity_type, finding.start, finding.end, "review.confirmed.v1",
                                 1.0, Validation.CONTEXTUAL, _REVIEW_PRIORITY)
            findings.append(Finding(segment_id, finding.start, finding.end, (confirmed, *finding.evidence), False))
        for span in by_path.get(path, ()):
            marked = Evidence(span.entity_type, span.start, span.end, "review.added.v1",
                              1.0, Validation.CONTEXTUAL, _REVIEW_PRIORITY)
            findings.append(Finding(segment_id, span.start, span.end, (marked,), False))
        findings.sort(key=lambda item: (item.start, item.end))
        for left, right in zip(findings, findings[1:]):
            if right.start < left.end:
                raise ReviewError("REVIEW_OVERLAP")
        report = decision.report
        if report is None:
            raise ReviewError("REVIEW_INVALID")
        spans = tuple(_decide_span(finding, profile, context) for finding in findings)
        report = type(report)(report.segment_id, report.language, tuple(findings),
                              report.rules_run, report.categories_scanned)
        action = max((span.action for span in spans), key=_ACTION_ORDER.index, default=Action.ALLOW)
        if action is Action.BLOCK:
            raise ReviewError("REVIEW_BLOCKED")
        reasons = tuple(sorted({reason for span in spans for reason in span.reasons} or {"LOCAL_ACCESS"}))
        decisions.append((path, PolicyDecision(action, reasons, profile, Channel.LOCAL, report, spans,
                                               POLICY_VERSION)))
    present = {decision.action for _, decision in decisions}
    action = next((item for item in (Action.MASK, Action.TOKENIZE) if item in present), Action.ALLOW)
    reasons = {reason for _, decision in decisions if decision.action is action for reason in decision.reasons}
    result = DocumentAnalysis(analysis.document, tuple(decisions), action,
                              tuple(sorted(reasons)) if action is not Action.ALLOW else ("LOCAL_ACCESS",))
    if analysis._verified:
        object.__setattr__(result, "_verified", True)
        object.__setattr__(result, "profile", profile)
    return result


def _covers(spans: list[ReviewedSpan], start: int, end: int) -> bool:
    """Whether the union of `spans` covers [start, end) without a gap."""
    cursor = start
    for span in sorted(spans, key=lambda item: item.start):
        if span.start > cursor:
            return False
        cursor = max(cursor, span.end)
    return cursor >= end


# Trailing corporate legal suffix on an English/international organization name (e.g. "Acme Systems, Inc.")
# so later mentions that omit the suffix ("Acme Systems") remain protected consistently in long contracts.
_TRAILING_LEGAL_SUFFIX = re.compile(
    r",?\s+(?:Inc\.?|Incorporated|Corp\.?|Corporation|Ltd\.?|Limited|LLC|L\.L\.C\.|LLP|L\.L\.P\.|LP|L\.P\.|PLC|GmbH|AG|S\.A\.|B\.V\.|N\.V\.|Co\.?)\Z"
)
_QUOTED_CORE = re.compile(r"[«\"“„]([^«»\"“”„\r\n]{4,120})[»\"”“]")
# A short form defined in parentheses right after a name: 'IPC International, Inc. ("IPC")',
# "Army Corps of Engineers (Corps)", «ТОО «Береке Агро» (далее — «Береке»)» (detection.v21).
_DEFINED_SHORT = re.compile(
    r"[ \t]*\([ \t]*(?:(?:далее|бұдан әрі|hereinafter)(?:[ \t]+(?:по тексту|referred to as))?[ \t]*[-–—:,]?[ \t]*|"
    r"the[ \t]+)?[«\"“'‘]?(?P<short>[^()«»\"“”'‘’\r\n]{2,40}?)[»\"”'’]?[ \t]*\)")
# Role and generic nouns are defined terms, not names: protecting "Company" or «Заказчик» everywhere
# would hide ordinary words.
_GENERIC_SHORT = frozenset("""
company corporation corp bank group trust fund partnership agency department board court service office
commission authority association society union institute university council committee government state city
county plaintiff plaintiffs defendant defendants debtor debtors petitioner respondent appellant appellee buyer
seller lender borrower licensor licensee supplier customer client contractor subcontractor employer employee
parent subsidiary party parties agreement contract the
общество компания банк фонд заказчик исполнитель поставщик покупатель продавец арендатор арендодатель
подрядчик субподрядчик работодатель работник сторона стороны договор учреждение предприятие организация
серіктестік компания тапсырыс беруші орындаушы жеткізуші тараптар шарт мекеме кәсіпорын
""".split())


def _short_form(value: str, short: str) -> bool:
    """A defined short form of `value`: its own words in order, or the initials of its capitalised
    words ("Immigration and Naturalization Service" → INS)."""
    short = short.strip()
    if (not short or short.casefold() in _GENERIC_SHORT or not short[0].isupper()
            or not any(char.isalpha() for char in short)):
        return False
    words = re.findall(r"[^\W\d_][\w’'.&-]*", value)
    parts = short.split()
    if parts and any(parts == words[i:i + len(parts)] for i in range(len(words) - len(parts) + 1)):
        return len(parts) < len(words)
    initials = "".join(word[0] for word in words if word[0].isupper())
    return 2 <= len(short) <= 8 and short.isupper() and short.isalpha() and short in initials


def _propagate_document_repeats(
    document: DocumentIR,
    planned: list[tuple[Path, PolicyDecision]],
    *,
    profile: Profile,
    context: PolicyContext,
) -> list[tuple[Path, PolicyDecision]]:
    """Propagate exact repeated occurrences of multi-word PERSON/ORGANIZATION surfaces, and the
    quoted name inside such an organization value (detection.v12), found anywhere in the document
    to other segments where they were missed (e.g. mixed language segments, table cells, or long paragraphs). Recorded as unconfirmed `doc.repeat.v1`
    so the user still reviews them cleanly. Since detection.v21 a short form defined in parentheses
    after such a value is propagated too, and a single-element document is covered as well."""
    import re as _re
    from dataclasses import replace as _replace
    from .policies import _decide_span

    surfaces: dict[str, str] = {}
    for element, (_, decision) in zip(document.elements, planned, strict=True):
        if decision.action is Action.BLOCK or decision.report is None:
            continue
        text = element.segment.text
        for span in decision.spans:
            ent = span.finding.entity_type
            if ent not in ("PERSON", "ORGANIZATION"):
                continue
            val = text[span.finding.start:span.finding.end].strip()
            if len(val) >= 6 and len(val.split()) >= 2:
                surfaces.setdefault(val, ent)
                upper_val = val.upper()
                if upper_val != val and any(ch.isalpha() for ch in upper_val):
                    surfaces.setdefault(upper_val, ent)
            defined = _DEFINED_SHORT.match(text, span.finding.end)
            if defined and _short_form(val, defined["short"]):
                short_val = defined["short"].strip()
                surfaces.setdefault(short_val, ent)
                if short_val.upper() != short_val and len(short_val) >= 4:
                    surfaces.setdefault(short_val.upper(), ent)
            if ent == "ORGANIZATION":
                # «Береке Агро» of «ТОО «Береке Агро»»: later mentions usually drop the legal form.
                for core in _QUOTED_CORE.findall(val):
                    core = core.strip()
                    if len(core) >= 4 and any(char.isupper() for char in core) and len(core) < len(val):
                        surfaces.setdefault(core, ent)
                        if core.upper() != core and len(core) >= 6:
                            surfaces.setdefault(core.upper(), ent)
                stripped = _TRAILING_LEGAL_SUFFIX.sub("", val).strip(" ,")
                if (stripped and stripped != val and len(stripped) >= 6 and len(stripped.split()) >= 2
                        and stripped.casefold() not in _GENERIC_SHORT
                        and all(w[0].isupper() for w in stripped.split() if w and w[0].isalpha())):
                    surfaces.setdefault(stripped, ent)
                    if stripped.upper() != stripped:
                        surfaces.setdefault(stripped.upper(), ent)
    if not surfaces:
        return planned
    # Support up to 4,096 distinct entities in large documents without quadratic regex backtracking:
    # index surfaces by their first word token so each segment only checks surfaces whose anchor
    # word actually appears in that segment.
    ordered = sorted(surfaces, key=len, reverse=True)[:4096]
    word_re = _re.compile(r"\w+")
    by_anchor: dict[str, list[tuple[str, str]]] = {}
    fallback: list[tuple[str, str]] = []
    for surf in ordered:
        ent = surfaces[surf]
        first_word = word_re.search(surf)
        if first_word is not None:
            by_anchor.setdefault(first_word.group(0), []).append((surf, ent))
        else:
            fallback.append((surf, ent))
    anchor_keys = frozenset(by_anchor)
    updated = list(planned)
    for idx, (element, (path, decision)) in enumerate(zip(document.elements, planned, strict=True)):
        if decision.action is Action.BLOCK or decision.report is None or element.locator.path[-1] == "formula_cache":
            continue
        if element.element_type is ElementType.METADATA:
            continue
        text = element.segment.text
        if not text:
            continue
        candidates = list(fallback)
        if anchor_keys:
            seen_anchors = set()
            for wm in word_re.finditer(text):
                w = wm.group(0)
                if w in anchor_keys and w not in seen_anchors:
                    seen_anchors.add(w)
                    candidates.extend(by_anchor[w])
        if not candidates:
            continue
        if len(candidates) > 1:
            candidates.sort(key=lambda item: len(item[0]), reverse=True)
        occupied = [(sp.finding.start, sp.finding.end) for sp in decision.spans]
        added_spans = []
        text_len = len(text)
        for surf, ent in candidates:
            slen = len(surf)
            pos = text.find(surf)
            while pos != -1:
                end = pos + slen
                left_ok = pos == 0 or not (text[pos - 1].isalnum() or text[pos - 1] == "_")
                right_ok = end == text_len or not (text[end].isalnum() or text[end] == "_")
                if left_ok and right_ok and not any(os_ < end and pos < oe for os_, oe in occupied):
                    ev = Evidence(ent, pos, end, "doc.repeat.v1", 0.65, Validation.CONTEXTUAL, 1)
                    finding = Finding(element.segment.segment_id, pos, end, (ev,), False)
                    added_spans.append(_decide_span(finding, profile, context))
                    occupied.append((pos, end))
                pos = text.find(surf, pos + 1)
        if not added_spans:
            continue
        all_spans = tuple(sorted((*decision.spans, *added_spans), key=lambda sp: (sp.finding.start, sp.finding.end)))
        action = max((sp.action for sp in all_spans), key=_ACTION_ORDER.index, default=decision.action)
        reasons = tuple(sorted({*decision.reasons, *(r for sp in added_spans for r in sp.reasons)}))
        report = _replace(decision.report, findings=tuple(sp.finding for sp in all_spans))
        updated[idx] = (path, _replace(decision, action=action, reasons=reasons, report=report, spans=all_spans))
    return updated
