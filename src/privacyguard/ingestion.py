"""Stable local interfaces for ingestion and document-level protection planning."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from ._extract_csv import DELIMITERS, ENCODINGS
from ._sandbox import ParserSandbox, Sandbox, WindowsSandbox, parse_isolated
from .categories import CATEGORIES
from .detection import (
    _KK_GENERIC_ORG, _KK_TYPE_AFTER, _OPEN_QUOTE, DetectionContext, DetectionError, Evidence, Finding,
)
from .detection_ner import KAZAKH_LETTERS
from .detection_rules import LANGUAGES
from .document_ir import MAX_INPUT, DocumentFormat, DocumentIR, ElementType, IngestionError, Issue, Path, decode_ir
from .linking import (
    LEGAL_FORMS as _LINK_LEGAL_FORMS,
    _ORG_ENDINGS as _LINK_ORG_ENDINGS,
    _org_stems as _link_org_stems,
    _same_org_word as _link_same_org_word,
    _same_word as _link_same_word,
    _stems as _link_stems,
)
from .policies import (
    POLICY_VERSION, Action, CategoryRule, Channel, PolicyContext, PolicyDecision, PolicyEngine, Profile,
    _decide_span,
)
from .segments import Segment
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
    planned = _recover_fragmented_entities(
        document, planned, policy=policy, profile=Profile(profile), context=context, language=language
    )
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


# Leading / trailing Cyrillic corporate legal form on an unquoted organization name
# (e.g. "ТОО Береке Агро" or "Береке Агро ЖШС") so later mentions without the legal form remain protected.
_LEADING_CYR_LEGAL = re.compile(
    r"^(?:ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ЖШС|АҚ|ИП|ГУ|КГУ|РГП|ГКП|ФГУП|МУП|КММ|МКК|РМҚК)\s+"
)
_TRAILING_CYR_LEGAL = re.compile(
    r"\s+(?:ЖШС|АҚ|ҚБ|ҚҚ|ҰАҚ|КММ|МКК|РМҚК|ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ИП|ГУ|КГУ|РГП|ГКП)"
    r"(?:[-‐‑–][а-яёәғқңөұүһі]{1,6})?\Z"
)
_BRAND_STOP = frozenset("""
қазақстан республика мемлекет астана алматы шымкент россия москва ақш сша еуропа
кодекс шарт келісім ереже қағида бұйрық шешім қаулы тарап тараптар холдинг топ тобы
""".split())
# Trailing corporate legal suffix on an English/international organization name (e.g. "Acme Systems, Inc.")
# so later mentions that omit the suffix ("Acme Systems") remain protected consistently in long contracts.
_TRAILING_LEGAL_SUFFIX = re.compile(
    r",?\s+(?:Inc\.?|Incorporated|Corp\.?|Corporation|Ltd\.?|Limited|LLC|L\.L\.C\.|LLP|L\.L\.P\.|LP|L\.P\.|PLC|GmbH|AG|S\.A\.|B\.V\.|N\.V\.|Co\.?)\Z",
    re.IGNORECASE,
)
_QUOTED_CORE = re.compile(r"[«\"“„]([^«»\"“”„\r\n]{4,120})[»\"”“]")
# A short form defined in parentheses or appositive clause right after a name:
# 'IPC International, Inc. ("IPC")', "Army Corps of Engineers (Corps)",
# «ТОО «Береке Агро» (далее — «Береке»)», «АҚ «ҚазМұнайГаз» (бұдан әрі – «ҚМГ»)»,
# 'Acme Corp., hereinafter referred to as "ACME"' (detection.v21, expanded in detection.v30).
_DEFINED_SHORT = re.compile(
    r"[ \t]*(?:"
    r"\([ \t]*(?:(?:(?:именуем(?:ое|ый|ая)[ \t]+)?далее|бұдан[ \t]+әрі|hereinafter|herein|collectively|together)"
    r"(?:[ \t]+(?:по[ \t]+тексту|мәтін[ \t]+бойынша|referred[ \t]+to[ \t]+(?:herein[ \t]+)?as|called))?[ \t]*[-–—:,]?[ \t]*|"
    r"referred[ \t]+to[ \t]+(?:herein[ \t]+)?as[ \t]*|"
    r"the[ \t]+)?[«\"“'‘]?(?P<short>[^()«»\"“”'‘’\r\n]{2,40}?)[»\"”'’]?[ \t]*\)"
    r"|,[ \t]*(?:(?:именуем(?:ое|ый|ая)[ \t]+)?далее|бұдан[ \t]+әрі|hereinafter)"
    r"(?:[ \t]+(?:по[ \t]+тексту|мәтін[ \t]+бойынша|referred[ \t]+to[ \t]+(?:herein[ \t]+)?as))?[ \t]*[-–—:,]?[ \t]*"
    r"[«\"“'‘](?P<short_clause>[^()«»\"“”'‘’\r\n]{2,40}?)[»\"”'’]"
    r")",
    re.IGNORECASE,
)
# Label-only cell/line preceding an adjacent value element (e.g. table row: ["ИИН:", "850101300015"]
# or ["Договор №", "47/2026"] or ["Контрагент:", "Береке Агро"]).
_FIELD_LABEL_CUE = re.compile(
    r"^\s*(?:ИИН|БИН|ЖСН|БСН|ИНН|ОГРН|БИК|СНИЛС|КПП|ИИК|IBAN|Р/с|Расч[её]тный\s+сч[её]т|"
    r"Телефон|Тел\.?|Phone|Tel\.?|E-?mail|Почта|Эл\.?\s*почта|"
    r"ФИО|Ф\.И\.О\.|Заявитель|Подписант|Контактное\s+лицо|Ответственное\s+лицо|Аты-жөні|"
    r"Контрагент|Организация|Поставщик|Заказчик|Подрядчик|Работодатель|Жеткізуші|Мердігер|"
    r"Адрес|Мекенжай|Address|Договор|Контракт|Шарт|Contract|Agreement|Паспорт|Passport|Дело|Іс|Case)"
    r"(?:\s*(?:№|No\.?|#))?\s*:?\s*$",
    re.IGNORECASE,
)
_FRAGMENT_LEGAL_END = re.compile(
    r"(?:ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ЖШС|АҚ|ИП|ГУ|КГУ|РГП|ГКП|Mr\.|Mrs\.|Ms\.|Dr\.|Prof\.|ул\.|пр\.|д\.)\s*$"
)
_FRAGMENT_MAX_CHECKS = 512
_FRAGMENT_WINDOW = 120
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
серіктестік компания тапсырыс беруші орындаушы жеткізуші тараптар шарт мекеме кәсіпорын қоғам
""".split())


_ACRONYM_FILLERS = frozenset("және мен бен пен мен немесе и или по в на для of and the for in on at de".split())
# Head words of organization names (prefixes of the case-folded last word), Kazakh, Russian, English.
_ORG_HEADS = tuple("""
ұйым одақ қор банк агенттіг агенттік комитет министрліг министрлік кеңес орталығ орталық институт университет
корпорац компания бірлестіг бірлестік ассоциац палата қызмет партия академия федерац кәсіпорн кәсіпорын
организац союз фонд агентств министерств совет центр корпорац компани объединени ассоциац палат служб парти
академи федерац предприяти
organization organisation union fund bank agency committee ministry council centre center institute
university corporation company association chamber service party academy federation
""".split())
# A name defined with its acronym in brackets right after it: «Экономикалық ынтымақтастық ұйымы (ЭЫҰ)»,
# «Организация экономического сотрудничества (ОЭС)». Both are organizations when the acronym spells the
# initials of the name's last words and the name ends with an organization head word (detection.v33).
_DEFINED_ACRONYM = re.compile(r"(?P<name>(?:[^\W\d_][\w’'-]*[ \t]+){1,9}?[^\W\d_][\w’'-]*)[ \t]*\([ \t]*"
                              r"(?P<acronym>[^\W\d_a-zа-яәғқңөұүһі]{2,8})[ \t]*\)")
_KAZAKH_HYPHEN_CASE = re.compile(r"[-‐‑–](?:ның|нің|дың|дің|тың|тің|ға|ге|қа|ке|на|не|да|де|та|те|"
                                 r"дан|ден|тан|тен|нан|нен|мен|бен|пен|ны|ні|ды|ді|ты|ті|дағы|дегі|тағы|тегі)(?![^\W\d_])")
# A one-word organization core followed by a territorial noun names the place, not the organization:
# the newspaper «"Қарқаралы" газеті» repeats as «Қарқаралы ауданының» (detection.v34).
_KAZAKH_TERRITORY_AFTER = re.compile(r"[ \t\u00a0]+(?:аудан|қала|облыс|ауыл|кент|өңір|шағынаудан|ауылдық|қалалық|"
                                     r"аудандық|облыстық|селолық|ауданы|қаласы|облысы|ауылы|кенті)\w*", re.IGNORECASE)


def _defined_acronyms(text: str):
    """(name start, name end, acronym start, acronym end) of every acronym defined after a name."""
    for match in _DEFINED_ACRONYM.finditer(text):
        acronym = match["acronym"]
        if not acronym.isupper():
            continue
        words = list(re.finditer(r"[^\W\d_][\w’'-]*", match["name"]))
        content = [w for w in words if w.group(0).casefold() not in _ACRONYM_FILLERS]
        if len(content) < len(acronym):
            continue
        tail = content[-len(acronym):]
        if "".join(w.group(0)[0].upper() for w in tail) != acronym:
            continue
        head = (tail[-1].group(0).casefold(), tail[0].group(0).casefold())  # Kazakh: last; Russian, English: first
        if not any(word.startswith(_ORG_HEADS) for word in head) or not tail[0].group(0)[0].isupper():
            continue
        base = match.start("name")
        yield base + tail[0].start(), base + tail[-1].end(), match.start("acronym"), match.end("acronym")


def _short_form(value: str, short: str) -> bool:
    """A defined short form of `value`: its own words in order, or the initials of its capitalised
    words ("Immigration and Naturalization Service" → INS, "ҚазМұнайГаз" → ҚМГ)."""
    short = short.strip()
    if (not short or short.casefold() in _GENERIC_SHORT or not short[0].isupper()
            or not any(char.isalpha() for char in short)):
        return False
    words = re.findall(r"[^\W\d_][\w’'.&-]*", value)
    parts = short.split()
    words_cf = [w.casefold() for w in words]
    parts_cf = [p.casefold() for p in parts]
    if parts_cf and any(parts_cf == words_cf[i:i + len(parts_cf)] for i in range(len(words_cf) - len(parts_cf) + 1)):
        return len(parts_cf) < len(words_cf)
    if 2 <= len(short) <= 8 and short.isupper() and short.isalpha():
        initials = "".join(word[0].upper() for word in words if word[0].isupper())
        if short in initials:
            return True
        # Kazakh and Russian names keep later words in lower case: «Еуропадағы қауіпсіздік және
        # ынтымақтастық ұйымы» → ЕҚЫҰ (detection.v33).
        content = "".join(word[0].upper() for word in words if word.casefold() not in _ACRONYM_FILLERS)
        if short in content:
            return True
        # Handle camelCase compound names like "ҚазМұнайГаз" -> "ҚМГ" or "КазТрансОйл" -> "КТО"
        caps = "".join(ch for word in words if not word.isupper() for ch in word if ch.isupper())
        if short in caps:
            return True
    return False


def _same_container(left_path: Path, right_path: Path) -> bool:
    """Whether two consecutive elements belong to the same structural container (same page/body/table row)."""
    if len(left_path) != len(right_path):
        return False
    return left_path[:-1] == right_path[:-1]


def _needs_fragment_check(left_text: str, right_text: str) -> tuple[bool, bool]:
    """Return (check_straddle, check_label_value) for consecutive elements."""
    ls = left_text.rstrip()
    rs = right_text.lstrip()
    if not ls or not rs:
        return False, False
    # Check 2: short field label in left element, value in right element.
    if len(ls) <= 48 and _FIELD_LABEL_CUE.match(ls):
        return False, True
    # Check 1: unclosed quote at end of left + closing quote near start of right.
    tail = ls[-_FRAGMENT_WINDOW:]
    head = rs[:_FRAGMENT_WINDOW]
    unclosed_quote = (
        (tail.count("«") > tail.count("»") and "»" in head)
        or (tail.count('"') % 2 == 1 and '"' in head)
        or (tail.count("“") > tail.count("”") and "”" in head)
    )
    if unclosed_quote:
        return True, False
    # Trailing legal form or honorific at end of left + capitalized/quoted start in right.
    if _FRAGMENT_LEGAL_END.search(tail) and (rs[0].isupper() or rs[0] in '«"“'):
        return True, False
    return False, False


def _append_spans(
    element, path: Path, decision: PolicyDecision, new_spans: list, *,
    profile: Profile, context: PolicyContext,
) -> tuple[Path, PolicyDecision]:
    all_spans = tuple(sorted((*decision.spans, *new_spans), key=lambda sp: (sp.finding.start, sp.finding.end)))
    action = max((sp.action for sp in all_spans), key=_ACTION_ORDER.index, default=decision.action)
    reasons = tuple(sorted({*decision.reasons, *(r for sp in new_spans for r in sp.reasons)}))
    report = replace(decision.report, findings=tuple(sp.finding for sp in all_spans))
    return path, replace(decision, action=action, reasons=reasons, report=report, spans=all_spans)


def _recover_fragmented_entities(
    document: DocumentIR,
    planned: list[tuple[Path, PolicyDecision]],
    *,
    policy: PolicyEngine,
    profile: Profile,
    context: PolicyContext,
    language: str,
) -> list[tuple[Path, PolicyDecision]]:
    """Recover sensitive entities split across consecutive elements (unclosed quotes, legal-form
    line wraps, or label-in-previous-cell / value-in-next-cell pairs) while preserving exact
    per-element source offsets (doc.fragment.v1 / doc.context.v1)."""
    if len(document.elements) < 2:
        return planned
    updated = list(planned)
    checks = 0
    for idx in range(len(document.elements) - 1):
        if checks >= _FRAGMENT_MAX_CHECKS:
            break
        left_el, right_el = document.elements[idx], document.elements[idx + 1]
        left_path, left_dec = updated[idx]
        right_path, right_dec = updated[idx + 1]
        if (left_dec.action is Action.BLOCK or right_dec.action is Action.BLOCK
                or left_dec.report is None or right_dec.report is None
                or left_el.element_type is ElementType.METADATA or right_el.element_type is ElementType.METADATA
                or left_path[-1] == "formula_cache" or right_path[-1] == "formula_cache"):
            continue
        if not _same_container(left_path, right_path):
            continue
        left_text, right_text = left_el.segment.text, right_el.segment.text
        check_straddle, check_label = _needs_fragment_check(left_text, right_text)
        if not (check_straddle or check_label):
            continue
        checks += 1
        left_offset = max(0, len(left_text) - _FRAGMENT_WINDOW)
        tail_left = left_text[left_offset:]
        if check_label:
            stripped_tail = tail_left.rstrip()
            if stripped_tail.endswith((":",)) and len(stripped_tail) >= 2 and stripped_tail[-2] in "№#.":
                tail_left = stripped_tail[:-1]
        head_right = right_text[:_FRAGMENT_WINDOW]
        joined = f"{tail_left} {head_right}"
        sep_pos = len(tail_left)
        try:
            probe = policy.evaluate(
                Segment(segment_id=f"frag:{idx}", text=joined),
                profile=profile, context=context, language=language, structured=False,
            )
        except Exception:
            continue
        if probe.action is Action.BLOCK or not probe.spans:
            continue
        left_occ = [(sp.finding.start, sp.finding.end) for sp in left_dec.spans]
        right_occ = [(sp.finding.start, sp.finding.end) for sp in right_dec.spans]
        left_add = []
        right_add = []
        for sp in probe.spans:
            f = sp.finding
            if check_straddle and f.start < sep_pos and f.end > sep_pos + 1:
                ls = left_offset + f.start
                le = len(left_text)
                while ls < le and left_text[le - 1].isspace():
                    le -= 1
                rs = 0
                re_ = min(len(right_text), f.end - (sep_pos + 1))
                while rs < re_ and right_text[rs].isspace():
                    rs += 1
                if ls < le and not any(os_ < le and ls < oe for os_, oe in left_occ):
                    ev = Evidence(f.entity_type, ls, le, "doc.fragment.v1", 0.65, Validation.CONTEXTUAL, 1)
                    left_add.append(_decide_span(Finding(left_el.segment.segment_id, ls, le, (ev,), False), profile, context))
                    left_occ.append((ls, le))
                if rs < re_ and not any(os_ < re_ and rs < oe for os_, oe in right_occ):
                    ev = Evidence(f.entity_type, rs, re_, "doc.fragment.v1", 0.65, Validation.CONTEXTUAL, 1)
                    right_add.append(_decide_span(Finding(right_el.segment.segment_id, rs, re_, (ev,), False), profile, context))
                    right_occ.append((rs, re_))
            elif check_label and f.end > sep_pos + 1:
                rs = max(0, f.start - (sep_pos + 1))
                re_ = min(len(right_text), f.end - (sep_pos + 1))
                while rs < re_ and right_text[rs].isspace():
                    rs += 1
                if rs < re_ and not any(os_ < re_ and rs < oe for os_, oe in right_occ):
                    ev = Evidence(f.entity_type, rs, re_, "doc.context.v1", f.score, f.validation,
                                  f.evidence[0].priority if f.evidence else 1)
                    right_add.append(_decide_span(Finding(right_el.segment.segment_id, rs, re_, (ev,), False), profile, context))
                    right_occ.append((rs, re_))
        if left_add:
            updated[idx] = _append_spans(left_el, left_path, left_dec, left_add, profile=profile, context=context)
        if right_add:
            updated[idx + 1] = _append_spans(right_el, right_path, right_dec, right_add, profile=profile, context=context)
    return updated


_WORD_SPAN_RE = re.compile(r"[^\W\d_]+(?:[-‐‑–][^\W\d_]+)*")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")


def _extend_quoted_kk_type(text: str, pos: int, end: int, has_kk: bool) -> tuple[int, int]:
    """If a propagated organization brand sits inside matching quotes followed by a Kazakh
    organization type phrase («Бәйтерек» ұлттық инвестициялық холдингінің), cover the whole name."""
    if not has_kk or pos <= 0 or end >= len(text):
        return pos, end
    opener = text[pos - 1]
    closer = _OPEN_QUOTE.get(opener)
    if closer is None or text[end] != closer:
        return pos, end
    m = _KK_TYPE_AFTER.match(text[end + 1:end + 200])
    if m is not None:
        return pos - 1, end + 1 + m.end()
    return pos, end


def _extract_person_initials(val: str) -> list[tuple[str, str]]:
    """For a 3-word Cyrillic/Kazakh full name ('Иванов Иван Петрович' or 'Әлихан Нұрланұлы Сәрсенов'),
    return [(surname_key, form), ...] for conservative initialed-name propagation."""
    words = [w for w in val.split() if w and w[0].isupper() and w.isalpha()]
    if len(words) != 3 or not _CYRILLIC_RE.search(val):
        return []
    # Heuristic: if word[2] ends with Russian/Kazakh patronymic marker -> Surname Given Patronymic
    w0, w1, w2 = words
    if re.search(r"(?:ович|евич|овна|евна|ұлы|қызы|улы|кызы)[а-яёәғқңөұүһі]{0,3}\Z", w2, re.IGNORECASE):
        surname, i1, i2 = w0, w1[0], w2[0]
    elif re.search(r"(?:ович|евич|овна|евна|ұлы|қызы|улы|кызы)[а-яёәғқңөұүһі]{0,3}\Z", w1, re.IGNORECASE):
        surname, i1, i2 = w2, w0[0], w1[0]
    else:
        return []
    if len(surname) < 4:
        return []
    key = surname.casefold()
    return [
        (key, f"{i1}.{i2}. {surname}"),
        (key, f"{i1}. {i2}. {surname}"),
        (key, f"{surname} {i1}.{i2}."),
        (key, f"{surname} {i1}. {i2}."),
    ]


def _title_variant(val: str) -> str | None:
    """Convert an ALL-CAPS multi-word name ('ACME TECHNOLOGIES') to Title Case ('Acme Technologies')."""
    if not (val.isupper() and any(ch.isalpha() for ch in val)):
        return None
    titled = " ".join(w[0].upper() + w[1:].lower() if w and w[0].isalpha() else w for w in val.split())
    return titled if titled != val else None


def _propagate_document_repeats(
    document: DocumentIR,
    planned: list[tuple[Path, PolicyDecision]],
    *,
    profile: Profile,
    context: PolicyContext,
) -> list[tuple[Path, PolicyDecision]]:
    """Propagate exact, ALL-CAPS, inflected (Russian/Kazakh morphology), legal-form-stripped,
    defined short-form, and unambiguous initialed repeats of PERSON/ORGANIZATION surfaces found
    anywhere in the document to other segments where they were missed. Recorded as unconfirmed
    `doc.repeat.v1` so the user still reviews them cleanly."""
    import re as _re
    from dataclasses import replace as _replace
    from .policies import _decide_span

    surfaces: dict[str, str] = {}
    # Inflected multi-word templates: (tuple of (fold_word, must_be_upper), entity_type)
    inflected_templates: dict[tuple[tuple[str, bool], ...], str] = {}
    # Explicit single-token/hyphenated organization brand cores (from quotes, legal-form strips,
    # or defined short forms) for case-variant and Kazakh morphological repeat propagation
    # (e.g. «КаР-Тел» -> «Кар-Тел», «Кар-Тел-ге»; «Бәйтерек» -> «Бәйтеректің»).
    brand_exact: set[str] = set()
    brand_by_stem: dict[str, set[str]] = {}
    # Candidate initialed person forms keyed by surname so ambiguous surnames are skipped.
    person_initials_by_surname: dict[str, set[str]] = {}
    person_surname_owners: dict[str, set[str]] = {}

    def _is_generic_org_token(word: str) -> bool:
        cf = word.casefold().replace("ё", "е")
        return (cf in _GENERIC_SHORT or cf in _BRAND_STOP or cf in _LINK_LEGAL_FORMS
                or bool(_KK_GENERIC_ORG.fullmatch(word)))

    def _register_brand(core: str) -> None:
        if len(brand_exact) >= 512:
            return
        core = core.strip(" «»\"“”'‘’,.")
        if not core or " " in core or "\t" in core or len(core) < 4:
            return
        # Keep ALL-CAPS acronyms in exact case-sensitive `surfaces` so "INS" never matches "Ins...".
        if core.isupper() or not any(ch.isupper() for ch in core) or not any(ch.isalpha() for ch in core):
            return
        if _is_generic_org_token(core):
            return
        fold = core.casefold().replace("ё", "е")
        # Normalize any internal non-ASCII dash to ASCII hyphen for matching.
        norm_fold = re.sub(r"[‐‑–]", "-", fold)
        brand_exact.add(norm_fold)
        if _CYRILLIC_RE.search(core) and "-" not in norm_fold and len(norm_fold) >= 5:
            for stem in _link_org_stems(norm_fold):
                if len(stem) >= 4 and not stem.startswith("§"):
                    brand_by_stem.setdefault(stem, set()).add(norm_fold)

    def _register_inflected(phrase: str, ent: str) -> None:
        if not _CYRILLIC_RE.search(phrase):
            return
        toks = _WORD_SPAN_RE.findall(phrase)
        if not (2 <= len(toks) <= 10):
            return
        if not toks[0][0].isupper():
            return
        if len(toks[0]) < 4 and not (len(toks[0]) >= 2 and toks[0].isupper() and len(phrase) >= 6):
            return
        if ent == "PERSON" and not all(t[0].isupper() for t in toks):
            return
        if ent == "ORGANIZATION" and all(_is_generic_org_token(t) for t in toks):
            return
        tpl = tuple((t.casefold().replace("ё", "е"), t[0].isupper()) for t in toks)
        inflected_templates.setdefault(tpl, ent)

    rule_of: dict[str, str] = {}
    for element, (_, decision) in zip(document.elements, planned, strict=True):
        if decision.action is Action.BLOCK or decision.report is None:
            continue
        text = element.segment.text
        for name_start, name_end, acronym_start, acronym_end in _defined_acronyms(text):
            for surface in (text[name_start:name_end], text[acronym_start:acronym_end]):
                if surface not in surfaces:
                    surfaces[surface] = "ORGANIZATION"
                    rule_of[surface] = "doc.acronym.v1"
            _register_inflected(text[name_start:name_end], "ORGANIZATION")
        for span in decision.spans:
            ent = span.finding.entity_type
            if ent not in ("PERSON", "ORGANIZATION"):
                continue
            val = text[span.finding.start:span.finding.end].strip()
            if len(val) >= 6 and len(val.split()) >= 2:
                surfaces.setdefault(val, ent)
                _register_inflected(val, ent)
                upper_val = val.upper()
                if upper_val != val and any(ch.isalpha() for ch in upper_val):
                    surfaces.setdefault(upper_val, ent)
                titled_val = _title_variant(val)
                if titled_val:
                    surfaces.setdefault(titled_val, ent)
                    _register_inflected(titled_val, ent)
            if ent == "PERSON":
                for skey, form in _extract_person_initials(val):
                    person_surname_owners.setdefault(skey, set()).add(val.casefold())
                    person_initials_by_surname.setdefault(skey, set()).add(form)
            defined = _DEFINED_SHORT.match(text, span.finding.end)
            if defined:
                raw_short = (defined["short"] or defined["short_clause"] or "").strip()
                if raw_short and _short_form(val, raw_short):
                    surfaces.setdefault(raw_short, ent)
                    if ent == "ORGANIZATION":
                        _register_brand(raw_short)
                        _register_inflected(raw_short, ent)
                    if raw_short.upper() != raw_short and len(raw_short) >= 4:
                        surfaces.setdefault(raw_short.upper(), ent)
            if ent == "ORGANIZATION":
                # «Береке Агро» of «ТОО «Береке Агро»»: later mentions usually drop the legal form.
                for core in _QUOTED_CORE.findall(val):
                    core = core.strip()
                    if len(core) >= 4 and any(char.isupper() for char in core) and len(core) < len(val):
                        if not _is_generic_org_token(core):
                            surfaces.setdefault(core, ent)
                            _register_brand(core)
                            _register_inflected(core, ent)
                            if core.upper() != core and len(core) >= 6:
                                surfaces.setdefault(core.upper(), ent)
                # Leading or trailing Cyrillic legal form without quotes:
                # "ТОО Береке Агро" or "Береке Агро ЖШС-нің" -> "Береке Агро"
                for strip_re in (_LEADING_CYR_LEGAL, _TRAILING_CYR_LEGAL):
                    cyr_core = strip_re.sub("", val).strip(" «»\"“”,")
                    if cyr_core and cyr_core != val and not _is_generic_org_token(cyr_core):
                        if (len(cyr_core) >= 6 and len(cyr_core.split()) >= 2
                                and all(w[0].isupper() for w in cyr_core.split() if w and w[0].isalpha())):
                            surfaces.setdefault(cyr_core, ent)
                            _register_inflected(cyr_core, ent)
                            if cyr_core.upper() != cyr_core:
                                surfaces.setdefault(cyr_core.upper(), ent)
                        elif len(cyr_core.split()) == 1 and len(cyr_core) >= 4 and cyr_core[0].isupper():
                            surfaces.setdefault(cyr_core, ent)
                            _register_brand(cyr_core)
                stripped = _TRAILING_LEGAL_SUFFIX.sub("", val).strip(" ,")
                if (stripped and stripped != val and not _is_generic_org_token(stripped)
                        and all(w[0].isupper() for w in stripped.split() if w and w[0].isalpha())):
                    is_multi = len(stripped) >= 6 and len(stripped.split()) >= 2
                    is_single_brand = len(stripped.split()) == 1 and len(stripped) >= 5 and stripped.isalpha()
                    if is_multi or is_single_brand:
                        surfaces.setdefault(stripped, ent)
                        if is_single_brand:
                            _register_brand(stripped)
                        if stripped.upper() != stripped:
                            surfaces.setdefault(stripped.upper(), ent)
                        titled_stripped = _title_variant(stripped)
                        if titled_stripped:
                            surfaces.setdefault(titled_stripped, ent)

    # Only add initialed person forms when the surname is unambiguous within the document.
    for skey, forms in person_initials_by_surname.items():
        if len(person_surname_owners.get(skey, ())) == 1:
            for form in forms:
                surfaces.setdefault(form, "PERSON")

    if not surfaces and not inflected_templates and not brand_exact:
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

    # Index inflected Cyrillic/Kazakh multi-word templates by first-word stem.
    # ORGANIZATION templates use `_link_org_stems` (possessive+case chains & administrative units);
    # PERSON templates use `_link_stems`.
    inflected_by_stem: dict[str, list[tuple[tuple[tuple[str, bool], ...], str]]] = {}
    for tpl, ent in list(inflected_templates.items())[:1024]:
        first_fold, first_upper = tpl[0]
        stems = _link_org_stems(first_fold) if ent == "ORGANIZATION" else _link_stems(first_fold)
        added_key = False
        for stem in stems:
            if len(stem) >= 4 and not stem.startswith("§"):
                inflected_by_stem.setdefault(stem, []).append((tpl, ent))
                added_key = True
        if not added_key and first_upper and len(first_fold) >= 2:
            inflected_by_stem.setdefault(first_fold, []).append((tpl, ent))
    stem_keys = frozenset(inflected_by_stem)
    brand_stem_keys = frozenset(brand_by_stem)

    updated = list(planned)
    for idx, (element, (path, decision)) in enumerate(zip(document.elements, planned, strict=True)):
        if decision.action is Action.BLOCK or decision.report is None or element.locator.path[-1] == "formula_cache":
            continue
        if element.element_type is ElementType.METADATA:
            continue
        text = element.segment.text
        if not text:
            continue
        has_kk = not KAZAKH_LETTERS.isdisjoint(text)
        candidates = list(fallback)
        if anchor_keys:
            seen_anchors = set()
            for wm in word_re.finditer(text):
                w = wm.group(0)
                if w in anchor_keys and w not in seen_anchors:
                    seen_anchors.add(w)
                    candidates.extend(by_anchor[w])
        occupied = [(sp.finding.start, sp.finding.end) for sp in decision.spans]
        added_spans = []
        text_len = len(text)
        if candidates:
            if len(candidates) > 1:
                candidates.sort(key=lambda item: len(item[0]), reverse=True)
            for surf, ent in candidates:
                slen = len(surf)
                pos = text.find(surf)
                while pos != -1:
                    end = pos + slen
                    left_ok = pos == 0 or not (text[pos - 1].isalnum() or text[pos - 1] == "_")
                    right_ok = end == text_len or not (text[end].isalnum() or text[end] == "_")
                    if left_ok and right_ok and ent == "ORGANIZATION":
                        suffix = _KAZAKH_HYPHEN_CASE.match(text, end)
                        if suffix is not None:  # «ЕҚЫҰ-ның»: the case ending belongs to the name
                            end = suffix.end()
                    if (left_ok and right_ok and ent == "ORGANIZATION" and " " not in surf
                            and _KAZAKH_TERRITORY_AFTER.match(text, end)):
                        right_ok = False
                    if left_ok and right_ok:
                        cand_pos, cand_end = pos, end
                        if ent == "ORGANIZATION":
                            cand_pos, cand_end = _extend_quoted_kk_type(text, cand_pos, cand_end, has_kk)
                        if not any(os_ < cand_end and cand_pos < oe for os_, oe in occupied):
                            ev = Evidence(ent, cand_pos, cand_end, rule_of.get(surf, "doc.repeat.v1"), 0.65,
                                          Validation.CONTEXTUAL, 1)
                            finding = Finding(element.segment.segment_id, cand_pos, cand_end, (ev,), False)
                            added_spans.append(_decide_span(finding, profile, context))
                            occupied.append((cand_pos, cand_end))
                    pos = text.find(surf, pos + 1)
        # Tokenized pass for (a) multi-word inflected repeats and (b) case-variant / Kazakh-inflected
        # single-token or hyphenated organization brand cores.
        need_inflected = bool(stem_keys and _CYRILLIC_RE.search(text))
        need_brand = bool(brand_exact)
        if need_inflected or need_brand:
            tok_matches = list(_WORD_SPAN_RE.finditer(text))
            n_toks = len(tok_matches)
            for ti, m in enumerate(tok_matches):
                tok = m.group(0)
                if not tok[0].isupper():
                    continue
                fold = tok.casefold().replace("ё", "е")
                # (a) Multi-word inflected repeat pass
                matched_multi = False
                if need_inflected and (len(tok) >= 4 or (len(tok) >= 2 and tok.isupper())):
                    matched_tpls = []
                    seen_tpls = set()
                    for stem in (_link_org_stems(fold) | {fold}):
                        if stem in stem_keys:
                            for pair in inflected_by_stem[stem]:
                                if pair[0] not in seen_tpls:
                                    seen_tpls.add(pair[0])
                                    matched_tpls.append(pair)
                    if matched_tpls:
                        matched_tpls.sort(key=lambda item: len(item[0]), reverse=True)
                        for tpl, ent in matched_tpls:
                            tlen = len(tpl)
                            if ti + tlen > n_toks:
                                continue
                            same_fn = _link_same_org_word if ent == "ORGANIZATION" else _link_same_word
                            ok = True
                            for offset in range(tlen):
                                cur_m = tok_matches[ti + offset]
                                if offset > 0:
                                    gap = text[tok_matches[ti + offset - 1].end():cur_m.start()]
                                    if not gap or len(gap) > 5 or any(c not in " \t\u00a0-–—«»\"“”" for c in gap):
                                        ok = False
                                        break
                                cur_tok = cur_m.group(0)
                                want_fold, want_upper = tpl[offset]
                                if want_upper and not cur_tok[0].isupper():
                                    ok = False
                                    break
                                if not same_fn(cur_tok.casefold().replace("ё", "е"), want_fold):
                                    ok = False
                                    break
                            if ok:
                                pos, end = m.start(), tok_matches[ti + tlen - 1].end()
                                if ent == "ORGANIZATION":
                                    if pos > 0 and text[pos - 1] in _OPEN_QUOTE and _OPEN_QUOTE[text[pos - 1]] in text[pos:end]:
                                        pos -= 1
                                    suffix = _KAZAKH_HYPHEN_CASE.match(text, end)
                                    if suffix is not None:
                                        end = suffix.end()
                                if not any(os_ < end and pos < oe for os_, oe in occupied):
                                    ev = Evidence(ent, pos, end, "doc.repeat.v1", 0.65, Validation.CONTEXTUAL, 1)
                                    finding = Finding(element.segment.segment_id, pos, end, (ev,), False)
                                    added_spans.append(_decide_span(finding, profile, context))
                                    occupied.append((pos, end))
                                matched_multi = True
                                break
                if matched_multi or not need_brand or len(tok) < 4:
                    continue
                # (b) Case-variant, hyphen-inflected, or morphologically inflected brand repeat
                norm_fold = _re.sub(r"[‐‑–]", "-", fold)
                brand_hit = norm_fold in brand_exact
                if not brand_hit and "-" in norm_fold:
                    head, tail = norm_fold.rsplit("-", 1)
                    if head in brand_exact and tail in _LINK_ORG_ENDINGS:
                        brand_hit = True
                if not brand_hit and brand_stem_keys and _CYRILLIC_RE.search(tok) and "-" not in norm_fold:
                    for stem in _link_org_stems(norm_fold):
                        if stem in brand_stem_keys:
                            if any(_link_same_org_word(norm_fold, bf) for bf in brand_by_stem[stem]):
                                brand_hit = True
                                break
                if brand_hit:
                    pos, end = m.start(), m.end()
                    suffix = _KAZAKH_HYPHEN_CASE.match(text, end)
                    if suffix is not None:
                        end = suffix.end()
                    if _KAZAKH_TERRITORY_AFTER.match(text, end):
                        continue
                    pos, end = _extend_quoted_kk_type(text, pos, end, has_kk)
                    if not any(os_ < end and pos < oe for os_, oe in occupied):
                        ev = Evidence("ORGANIZATION", pos, end, "doc.repeat.v1", 0.65, Validation.CONTEXTUAL, 1)
                        finding = Finding(element.segment.segment_id, pos, end, (ev,), False)
                        added_spans.append(_decide_span(finding, profile, context))
                        occupied.append((pos, end))
        if not added_spans:
            continue
        all_spans = tuple(sorted((*decision.spans, *added_spans), key=lambda sp: (sp.finding.start, sp.finding.end)))
        action = max((sp.action for sp in all_spans), key=_ACTION_ORDER.index, default=decision.action)
        reasons = tuple(sorted({*decision.reasons, *(r for sp in added_spans for r in sp.reasons)}))
        report = _replace(decision.report, findings=tuple(sp.finding for sp in all_spans))
        updated[idx] = (path, _replace(decision, action=action, reasons=reasons, report=report, spans=all_spans))
    return updated
