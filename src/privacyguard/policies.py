"""Plan protection over one segment."""

import re
from dataclasses import dataclass, replace
from enum import StrEnum

from .categories import CATEGORIES
from .detection import PRESIDIO_RULES, DetectionContext, DetectionError, DetectionReport, Detector, Finding
from .detection_context import CONTEXT_RULES
from .detection_document import REPEAT_RULE_ID
from .detection_rules import BASE_RULES
from .segments import Segment
from .validation import Validation


POLICY_VERSION = "detection.v7"
REVIEW_PREFIX = "review."


class Action(StrEnum):
    ALLOW = "ALLOW"
    TOKENIZE = "TOKENIZE"
    MASK = "MASK"
    BLOCK = "BLOCK"


class Profile(StrEnum):
    STRICT = "strict"
    FINANCIAL_ANALYSIS = "financial_analysis"
    BASIC_PII = "basic_pii"


class Channel(StrEnum):
    LOCAL = "local"
    EXTERNAL = "external"


@dataclass(frozen=True, slots=True)
class CategoryRule:
    entity_type: str
    action: Action


@dataclass(frozen=True, slots=True)
class PolicyContext:
    """Inputs from the trusted caller's access decision and projection schema."""

    channel: Channel = Channel.EXTERNAL
    access_granted: bool = False
    projection_approved: bool = False
    coverage_complete: bool = False
    public_field: bool = False
    required_categories: frozenset[str] = frozenset()
    required_rules: frozenset[str] = frozenset()
    category_rules: tuple[CategoryRule, ...] = ()


@dataclass(frozen=True, slots=True)
class SpanDecision:
    finding: Finding
    action: Action
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    action: Action
    reasons: tuple[str, ...]
    profile: Profile | None = None
    channel: Channel | None = None
    report: DetectionReport | None = None
    spans: tuple[SpanDecision, ...] = ()
    policy_version: str = POLICY_VERSION


_RANK = {action: rank for rank, action in enumerate(Action)}
_SCANNED = frozenset(rule.entity_type for rule in BASE_RULES + CONTEXT_RULES + PRESIDIO_RULES)
_CATEGORIES = _SCANNED | frozenset(CATEGORIES)
_COMMERCIAL = frozenset({"COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS"})
_CONFIRMED = frozenset({Validation.CHECKSUM_VALID, Validation.STRUCTURE_VALID})


def _valid_context(context: PolicyContext) -> bool:
    return (
        type(context) is PolicyContext
        and type(context.channel) is Channel
        and all(type(value) is bool for value in (
            context.access_granted, context.projection_approved,
            context.coverage_complete, context.public_field,
        ))
        and type(context.required_categories) is frozenset
        and all(type(item) is str and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", item)
                for item in context.required_categories)
        and type(context.required_rules) is frozenset
        and all(type(item) is str and re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", item)
                for item in context.required_rules)
        and type(context.category_rules) is tuple
        and all(type(rule) is CategoryRule and type(rule.action) is Action
                and type(rule.entity_type) is str and rule.entity_type in _CATEGORIES
                for rule in context.category_rules)
    )


def _decide_span(finding: Finding, profile: Profile, context: PolicyContext) -> SpanDecision:
    constraints: list[tuple[Action, str]] = []
    evidence = finding.evidence
    if evidence[0].rule_id.startswith(REVIEW_PREFIX):
        # A person confirmed this exact range and one category. That decision
        # supersedes the automated evidence for the same range, never widens it.
        evidence = tuple(item for item in evidence if item.rule_id.startswith(REVIEW_PREFIX))
        if len(evidence) != 1 or (evidence[0].start, evidence[0].end) != (finding.start, finding.end):
            constraints.append((Action.BLOCK, "REVIEW_INVALID"))
    elif finding.requires_mask:
        constraints.append((Action.MASK, "OVERLAP_REQUIRES_MASK"))
    for item in evidence:
        entity = item.entity_type
        overrides = [rule.action for rule in context.category_rules if rule.entity_type == entity]
        if entity not in _CATEGORIES:
            constraints.append((Action.BLOCK, "CATEGORY_UNKNOWN"))
        elif profile is Profile.BASIC_PII and entity in _COMMERCIAL and not overrides:
            constraints.append((Action.BLOCK, "CATEGORY_POLICY_REQUIRED"))
        elif profile is Profile.STRICT:
            constraints.append((Action.MASK, "PROFILE_MASK"))
        else:
            constraints.append((Action.TOKENIZE, "PROFILE_TOKENIZE"))
        if overrides:
            constraints.append((max(overrides, key=_RANK.__getitem__), "CATEGORY_RULE"))
        confirmed = item.validation in _CONFIRMED or (
            item.validation is Validation.CONTEXTUAL and item.rule_id.startswith(("field.", REVIEW_PREFIX))
        )
        if not confirmed:
            constraints.append((Action.MASK, "MATCH_UNCONFIRMED"))
    return SpanDecision(
        finding, max((action for action, _ in constraints), key=_RANK.__getitem__),
        tuple(sorted({reason for _, reason in constraints})),
    )


class PolicyEngine:
    """Run detection and apply a versioned policy in one operation."""

    def __init__(self, detector: Detector | None = None) -> None:
        self._detector = detector if detector is not None else Detector()

    def prefetch(self, segments) -> None:
        """Let the detector batch the statistical model over the next segments; results are unchanged."""
        if isinstance(self._detector, Detector):
            self._detector.prefetch(segments)

    def release(self) -> None:
        if isinstance(self._detector, Detector):
            self._detector.release()

    def evaluate(
        self, segment: Segment, *, profile: Profile | str = Profile.STRICT,
        context: PolicyContext = PolicyContext(), language: str = "mixed",
        detection_context: DetectionContext | None = None,
    ) -> PolicyDecision:
        if (
            type(profile) not in (str, Profile) or profile not in Profile
            or not _valid_context(context) or not isinstance(self._detector, Detector)
        ):
            return PolicyDecision(Action.BLOCK, ("POLICY_CONFIG_INVALID",))
        profile = Profile(profile)
        if not context.access_granted:
            return PolicyDecision(Action.BLOCK, ("AUTH_SCOPE_INVALID",), profile, context.channel)
        try:
            report = self._detector.scan(segment, language=language, context=detection_context)
        except DetectionError as error:
            return PolicyDecision(Action.BLOCK, (error.code,), profile, context.channel)
        return self._decide(segment, report, profile, context)

    def repeat(
        self, items: tuple[tuple[Segment, PolicyDecision], ...], *, context: PolicyContext = PolicyContext(),
    ) -> tuple[PolicyDecision, ...]:
        """Document consistency (PR-12): decide again every segment whose findings a recurrence of a
        name or organization found elsewhere in the same document extends. Blocked decisions stay."""
        if not isinstance(self._detector, Detector) or not _valid_context(context):
            raise DetectionError("POLICY_CONFIG_INVALID")
        scanned = [(segment, decision) for segment, decision in items
                   if decision.report is not None and decision.profile is not None]
        extended = iter(self._detector.repeat(tuple((segment, decision.report.findings)
                                                    for segment, decision in scanned)))
        result = []
        for segment, decision in items:
            if decision.report is None or decision.profile is None:
                result.append(decision)
                continue
            findings = next(extended)
            if findings == decision.report.findings:
                result.append(decision)
                continue
            report = replace(decision.report, findings=findings,
                             rules_run=decision.report.rules_run | {REPEAT_RULE_ID})
            result.append(self._decide(segment, report, decision.profile, context))
        return tuple(result)

    def _decide(self, segment: Segment, report: DetectionReport, profile: Profile,
                context: PolicyContext) -> PolicyDecision:
        spans = tuple(_decide_span(finding, profile, context) for finding in report.findings)
        reasons = set()
        required = context.required_categories
        if context.channel is Channel.EXTERNAL:
            required = required | _SCANNED
            if not context.coverage_complete:
                reasons.add("COVERAGE_INCOMPLETE")
            if not context.projection_approved:
                reasons.add("PROJECTION_UNAPPROVED")
            if not context.public_field and not self._whole_field_covered(segment, spans):
                reasons.add("FIELD_UNVERIFIED")
        if not required <= report.categories_scanned or not context.required_rules <= report.rules_run:
            reasons.add("RECOGNIZER_COVERAGE_INCOMPLETE")
        action = max((span.action for span in spans), key=_RANK.__getitem__, default=Action.ALLOW)
        if reasons:
            action = Action.BLOCK
        reasons.update(reason for span in spans for reason in span.reasons)
        if not reasons:
            reasons.add("PUBLIC_FIELD_APPROVED" if context.channel is Channel.EXTERNAL else "LOCAL_ACCESS")
        return PolicyDecision(action, tuple(sorted(reasons)), profile, context.channel, report, spans)

    @staticmethod
    def _whole_field_covered(segment: Segment, spans: tuple[SpanDecision, ...]) -> bool:
        """Require an exact whole-value finding from explicitly typed schema context."""
        start = len(segment.text) - len(segment.text.lstrip())
        end = len(segment.text.rstrip())
        return any(
            (span.finding.start, span.finding.end) == (start, end)
            and any(item.rule_id.startswith("field.") for item in span.finding.evidence)
            for span in spans
        )
