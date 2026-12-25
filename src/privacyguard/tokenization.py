"""Typed local projections. Only the Vault can persist and authorize their references."""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from .categories import CATEGORIES
from .detection import PRESIDIO_RULES
from .detection_context import CONTEXT_RULES
from .detection_rules import BASE_RULES, LANGUAGES
from .document_ir import EXTRACTION_VERSION, DocumentFormat, Locator, ValueKind
from .ingestion import DocumentAnalysis
from .policies import POLICY_VERSION, Action, Channel, Profile


class FragmentKind(StrEnum):
    TEXT = "TEXT"
    REF = "REF"
    MASK = "MASK"


@dataclass(frozen=True, slots=True)
class Text:
    text: str = field(repr=False)
    kind: FragmentKind = field(default=FragmentKind.TEXT, init=False)


@dataclass(frozen=True, slots=True)
class TokenRef:
    ref_id: str = field(repr=False)
    category: str
    value_kind: ValueKind
    kind: FragmentKind = field(default=FragmentKind.REF, init=False)


@dataclass(frozen=True, slots=True)
class Mask:
    kind: FragmentKind = field(default=FragmentKind.MASK, init=False)


Fragment = Text | TokenRef | Mask


@dataclass(frozen=True, slots=True)
class SanitizedElement:
    locator: Locator = field(repr=False)
    value_kind: ValueKind
    fragments: tuple[Fragment, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class SanitizedDocument:
    projection_id: str = field(repr=False)
    format: DocumentFormat
    extraction_version: str
    profile: Profile
    policy_version: str
    elements: tuple[SanitizedElement, ...] = field(repr=False)
    external_action: Action = field(default=Action.BLOCK, init=False)


@dataclass(frozen=True, slots=True)
class RestoredElement:
    locator: Locator = field(repr=False)
    value_kind: ValueKind
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class RestoredDocument:
    format: DocumentFormat
    elements: tuple[RestoredElement, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class _Original:
    category: str
    value_kind: ValueKind
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class _Plan:
    profile: Profile
    policy_version: str
    elements: tuple[tuple[Text | Mask | _Original, ...], ...] = field(repr=False)


_RULES = BASE_RULES + CONTEXT_RULES + PRESIDIO_RULES
_CATEGORIES = frozenset(rule.entity_type for rule in _RULES) | frozenset(CATEGORIES)
_LANGUAGE_RULES = {
    lang: tuple(rule for rule in _RULES if lang == "mixed" or lang in rule.languages)
    for lang in (*LANGUAGES, "mixed")
}
_REQUIRED = {
    lang: (frozenset(rule.rule_id for rule in rules), frozenset(rule.entity_type for rule in rules))
    for lang, rules in _LANGUAGE_RULES.items()
}
_ACTION_RANK = {action: rank for rank, action in enumerate(Action)}


def _plan(analysis: DocumentAnalysis) -> _Plan:
    if (type(analysis) is not DocumentAnalysis or not analysis._verified or type(analysis.profile) is not Profile
            or not analysis.document.complete or analysis.action is Action.BLOCK):
        raise ValueError
    document = analysis.document
    paths = tuple(element.locator.path for element in document.elements)
    expected = {item.path for item in document.coverage.inventory if item.kind == "value"}
    if (len(expected) != len(paths) or set(paths) != expected
            or tuple(path for path, _ in analysis.decisions) != paths
            or document.extraction_version != EXTRACTION_VERSION):
        raise ValueError

    planned = []
    profile = analysis.profile
    for element, (_, decision) in zip(document.elements, analysis.decisions, strict=True):
        segment, report = element.segment, decision.report
        if (decision.action is Action.BLOCK or decision.channel is not Channel.LOCAL
                or decision.profile is not profile or decision.policy_version != POLICY_VERSION
                or report is None or report.segment_id != segment.segment_id
                or tuple(span.finding for span in decision.spans) != report.findings):
            raise ValueError
        rules, categories = _REQUIRED[report.language]
        if not rules <= report.rules_run or not categories <= report.categories_scanned:
            raise ValueError
        fragments: list[Text | Mask | _Original] = []
        cursor = 0
        for span in decision.spans:
            finding = span.finding
            start, end = finding.start, finding.end
            if (finding.segment_id != segment.segment_id or not cursor <= start < end <= len(segment.text)
                    or not finding.evidence or span.action is Action.BLOCK
                    or type(span.action) is not Action or type(start) is not int or type(end) is not int):
                raise ValueError
            if any(not start <= evidence.start < evidence.end <= end for evidence in finding.evidence):
                raise ValueError
            if start > cursor:
                fragments.append(Text(segment.text[cursor:start]))
            if span.action is Action.MASK or finding.requires_mask:
                fragments.append(Mask())
            elif span.action is Action.TOKENIZE:
                if finding.entity_type not in _CATEGORIES:
                    raise ValueError
                # A value inside a formula is string-literal text: it shares the label of the same text elsewhere.
                kind = ValueKind.TEXT if element.kind is ValueKind.FORMULA else element.kind
                fragments.append(_Original(finding.entity_type, kind, segment.text[start:end]))
            else:
                fragments.append(Text(segment.text[start:end]))
            cursor = end
        if cursor < len(segment.text) or not fragments:
            fragments.append(Text(segment.text[cursor:]))
        if decision.action is not max((s.action for s in decision.spans),
                                      key=_ACTION_RANK.__getitem__, default=Action.ALLOW):
            raise ValueError
        planned.append(tuple(fragments))
    return _Plan(profile, POLICY_VERSION, tuple(planned))


def _valid_id(value: object) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _valid_ref(value: object) -> bool:
    return (type(value) is TokenRef and _valid_id(value.ref_id)
            and type(value.category) is str and value.category in _CATEGORIES
            and type(value.value_kind) is ValueKind)


def _fragment_wire(fragment: Fragment | _Original) -> tuple:
    if type(fragment) is Text:
        return (FragmentKind.TEXT, fragment.text)
    if type(fragment) is Mask:
        return (FragmentKind.MASK,)
    if type(fragment) is TokenRef:
        return (FragmentKind.REF, fragment.ref_id, fragment.category, fragment.value_kind)
    return ("original", fragment.category, fragment.value_kind, fragment.text)


def _locator_wire(locator: Locator) -> tuple:
    return locator.path, locator.bbox, locator.source_range, locator.fragments, locator.hidden


def _restore_fragment(data: list) -> Fragment:
    match data:
        case ["TEXT", str(text)]:
            return Text(text)
        case ["MASK"]:
            return Mask()
        case ["REF", str(ref_id), str(category), str(value_kind)]:
            ref = TokenRef(ref_id, category, ValueKind(value_kind))
            if _valid_ref(ref):
                return ref
    raise ValueError


def _document_wire(document: SanitizedDocument) -> tuple:
    return (
        document.format, document.extraction_version, document.profile, document.policy_version,
        tuple((_locator_wire(item.locator), item.value_kind, tuple(map(_fragment_wire, item.fragments)))
              for item in document.elements),
    )


# Historical policy versions sharing the wire format (prevents Vault lockout across upgrades).
COMPATIBLE_POLICY_VERSIONS = frozenset({
    "stage3.v1",
    "detection.v2", "detection.v3", "detection.v4", "detection.v5", "detection.v6",
    "detection.v7", "detection.v8", "detection.v9", "detection.v10", "detection.v11", "detection.v12",
    "detection.v13", "detection.v14", "detection.v15", "detection.v16", "detection.v17", "detection.v18",
    "detection.v19", "detection.v20", "detection.v21", "detection.v22", "detection.v23", "detection.v24", "detection.v25",
    "detection.v26", "detection.v27", "detection.v28", "detection.v29", "detection.v30", "detection.v31", "detection.v32",
    "detection.v33", "detection.v34", "detection.v35", "detection.v36", "detection.v37", "detection.v38", "detection.v39",
    POLICY_VERSION,
})


def later_policy(data: object) -> bool:
    """A stored projection of a later PrivacyGuard: authentic, but this version cannot read it.

    After a rollback (`-AllowDowngrade`) such records are left for the newer version; they are not
    damage and must not lock every other record out of the Vault."""
    if type(data) is not list or len(data) != 5 or type(data[3]) is not str:
        return False
    match = re.fullmatch(r"detection\.v([1-9][0-9]{0,5})", data[3])
    return match is not None and int(match[1]) > int(POLICY_VERSION.removeprefix("detection.v"))


def _rebuild_document(projection_id: str, data: list) -> SanitizedDocument:
    format, extraction, profile, policy, elements = data
    # These versions share the stored wire format. The Security Gate still
    # requires the active policy before issuing or consuming a permit.
    if extraction != EXTRACTION_VERSION or policy not in COMPATIBLE_POLICY_VERSIONS:
        raise ValueError
    sanitized = []
    for (path, bbox, source_range, fragments, hidden), kind, nodes in elements:
        locator = Locator(tuple(path), None if bbox is None else tuple(bbox),
                          None if source_range is None else tuple(source_range),
                          tuple(tuple(span) for span in fragments), hidden)
        sanitized.append(SanitizedElement(locator, ValueKind(kind), tuple(map(_restore_fragment, nodes))))
    return SanitizedDocument(projection_id, DocumentFormat(format), extraction, Profile(profile),
                             policy, tuple(sanitized))
