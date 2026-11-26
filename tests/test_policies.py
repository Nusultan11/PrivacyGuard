"""Validators, language rules and protection policy decisions (PR-01 to PR-07)."""

from dataclasses import replace

import pytest

from privacyguard.detection import DetectionContext, DetectionError, Detector, Rule, Validation
from privacyguard.policies import (
    Action, CategoryRule, Channel, PolicyContext, PolicyEngine, Profile,
)
from privacyguard.segments import Segment


@pytest.fixture(scope="module")
def detector():
    return Detector(ner_model=None)  # rule behaviour; the model is covered in test_ner.py


@pytest.mark.parametrize(("text", "entity", "validation"), [
    ("ИИН: 990101301207", "KZ_IIN", Validation.CHECKSUM_VALID),  # second pass
    ("ИИН: 990101301208", "KZ_IIN", Validation.CHECKSUM_INVALID),
    ("ИИН: 990101301270", "KZ_IIN", Validation.CHECKSUM_INVALID),  # both remainders are 10
    ("Жеке сәйкестендіру нөмірі: 000229501234", "KZ_IIN", Validation.CHECKSUM_VALID),
    ("ИИН: 041332501234", "KZ_IIN", Validation.AMBIGUOUS),
    ("БИН: 230440123452", "KZ_BIN", Validation.CHECKSUM_VALID),
    ("БИН: 250641937404", "KZ_BIN", Validation.CHECKSUM_VALID),  # second pass
    ("БИН: 230440123453", "KZ_BIN", Validation.CHECKSUM_INVALID),
    ("БИН: 231340123452", "KZ_BIN", Validation.INVALID),
    ("БИН: 230443123452", "KZ_BIN", Validation.INVALID),
    ("БИН: 230480123450", "KZ_BIN", Validation.AMBIGUOUS),
    ("KZ86\u00a0125K\u00a0ZT50\u00a00410\u00a00100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    ("KZ8612AKZT5004100100", "IBAN_CODE", Validation.INVALID),
    ("KZ89125KZT5004100100", "IBAN_CODE", Validation.CHECKSUM_INVALID),
    ("+1 (202) 555-0163", "PHONE_NUMBER", Validation.STRUCTURE_VALID),
    ("+7 123 000 00 00", "PHONE_NUMBER", Validation.INVALID),
    ("+99999999999", "PHONE_NUMBER", Validation.INVALID),
    ("Phone: (202) 555-0116", "PHONE_NUMBER", Validation.AMBIGUOUS),
    ("Паспорт № A76543210", "DOCUMENT_NUMBER", Validation.FORMAT_ONLY),
    ("д" * 33 + "@example.test", "EMAIL_ADDRESS", Validation.INVALID),
])
def test_validation_statuses(detector, text, entity, validation):
    finding, = detector.detect(Segment("id", text))
    assert finding.entity_type == entity
    assert finding.validation is validation


@pytest.mark.parametrize(("language", "text", "entity", "value"), [
    ("kk", "Аты-жөні: Мөлдір Әсетқызы", "PERSON", "Мөлдір Әсетқызы"),
    ("ru", "ФИО: Рудина И. Е.", "PERSON", "Рудина И. Е."),
    ("en", "Employee name: Senna D’Ávila", "PERSON", "Senna D’Ávila"),
    ("ru", "Почтовый адрес: ул. Малая, д. 14", "ADDRESS", "ул. Малая, д. 14"),
    ("kk", "Компания атауы: «Қарағай» АҚ", "ORGANIZATION", "«Қарағай» АҚ"),
    ("en", "Revenue: €8,000.50", "COMMERCIAL_AMOUNT", "€8,000.50"),
    ("ru", "Коммерческие условия: отсрочка по заявке", "COMMERCIAL_TERMS", "отсрочка по заявке"),
])
def test_context_in_original_unicode(detector, language, text, entity, value):
    segment = Segment("id", "🙂\r\n" + text)
    finding, = detector.detect(segment, language=language)
    assert finding.entity_type == entity
    assert finding.validation is Validation.CONTEXTUAL
    assert segment.read_span(finding.start, finding.end) == value


def test_mixed_only_applies_non_selected_language_rules_in_mixed_mode(detector):
    segment = Segment("id", "Employee name: Eva Winter; Мекенжайы: Арал көшесі 7")
    assert [f.entity_type for f in detector.detect(segment)] == ["PERSON", "ADDRESS"]
    assert [f.entity_type for f in detector.detect(segment, language="en")] == ["PERSON"]
    assert not detector.detect(Segment("id", "Address the issue; Eve Frost; margins are rising"))


def test_trusted_schema_including_nonstandard_and_conflicting_values(detector):
    segment = Segment("id", "\u00a0 990101301207 ")
    finding, = detector.detect(segment, context=DetectionContext(header=" ИИН "))
    assert (finding.start, finding.end) == (2, 14)
    assert finding.validation is Validation.CHECKSUM_VALID
    assert finding.entity_type == "KZ_IIN"
    assert not finding.requires_mask
    result, = detector.detect(segment, context=DetectionContext(header="ИИН", metadata_key="БСН"))
    assert result.requires_mask
    assert {e.entity_type for e in result.evidence} == {"KZ_IIN", "KZ_BIN"}

    bad, = detector.detect(Segment("id", "ABC123"), context=DetectionContext(field_name="phone"))
    assert bad.validation is Validation.INVALID
    local, = detector.detect(Segment("id", "555-1045"), context=DetectionContext(field_name="phone"))
    assert local.validation is Validation.AMBIGUOUS
    unsupported, = detector.detect(
        Segment("id", "GB82 WEST 1234 5698 7654 32"), context=DetectionContext(field_name="iban"),
    )
    assert unsupported.validation is Validation.AMBIGUOUS


_LOCAL = PolicyContext(channel=Channel.LOCAL, access_granted=True)
_EXTERNAL = PolicyContext(access_granted=True, coverage_complete=True, projection_approved=True)


def test_profiles_and_external_defaults(detector):
    engine = PolicyEngine(detector)
    email = Segment("id", "bot@example.test")
    detection_context = DetectionContext(metadata_key="email")
    assert engine.evaluate(email).action is Action.BLOCK
    assert engine.evaluate(email, context=_EXTERNAL).action is Action.BLOCK
    assert engine.evaluate(email, context=_EXTERNAL, detection_context=detection_context).action is Action.MASK
    assert engine.evaluate(email, profile=Profile.FINANCIAL_ANALYSIS, context=_EXTERNAL,
                           detection_context=detection_context).action is Action.TOKENIZE
    assert engine.evaluate(Segment("id", "free text"), context=_EXTERNAL).action is Action.BLOCK
    approved_public = replace(_EXTERNAL, public_field=True)
    assert engine.evaluate(Segment("id", "approved code"), context=approved_public).action is Action.ALLOW
    assert engine.evaluate(email, context=approved_public).action is Action.MASK
    assert engine.evaluate(Segment("id", ""), context=replace(
        approved_public, coverage_complete=False,
    )).reasons == ("COVERAGE_INCOMPLETE",)
    assert engine.evaluate(email, context=_LOCAL, profile="basic_pii").action is Action.TOKENIZE


def test_commercial_policy_and_order_independent_conflicts(detector):
    engine = PolicyEngine(detector)
    amount = Segment("id", "230 RUB")
    context = DetectionContext(field_name="commercial_amount")
    policy = engine.evaluate(amount, profile="basic_pii", context=_EXTERNAL, detection_context=context)
    assert policy.action is Action.BLOCK
    assert "CATEGORY_POLICY_REQUIRED" in policy.reasons
    assert engine.evaluate(amount, profile="financial_analysis", context=_EXTERNAL,
                           detection_context=context).action is Action.TOKENIZE
    overrides = tuple(CategoryRule("COMMERCIAL_AMOUNT", action) for action in Action)
    both = engine.evaluate(amount, profile="basic_pii", detection_context=context,
                           context=replace(_EXTERNAL, category_rules=overrides))
    reverse = engine.evaluate(amount, profile="basic_pii", detection_context=context,
                              context=replace(_EXTERNAL, category_rules=overrides[::-1]))
    assert both == reverse
    assert both.action is Action.BLOCK


def test_policy_uses_all_overlap_evidence_and_keeps_union(detector):
    engine = PolicyEngine(detector)
    segment = Segment("id", "Company: Example bot@example.test LLC")
    blocked = replace(_LOCAL, category_rules=(CategoryRule("EMAIL_ADDRESS", Action.BLOCK),))
    decision = engine.evaluate(segment, profile="basic_pii", context=blocked)
    span, = decision.spans
    assert span.action is Action.BLOCK
    assert span.finding.requires_mask
    assert segment.read_span(span.finding.start, span.finding.end) == "Example bot@example.test LLC"
    assert "OVERLAP_REQUIRES_MASK" in decision.reasons
    assert "bot@example.test" not in repr(decision)


def test_policy_masks_unconfirmed_value_instead_of_tokenizing(detector):
    result = PolicyEngine(detector).evaluate(
        Segment("id", "private unverified value"), profile="basic_pii", context=_EXTERNAL,
        detection_context=DetectionContext(field_name="iin"),
    )
    assert result.action is Action.MASK
    assert "MATCH_UNCONFIRMED" in result.reasons
    assert "private unverified value" not in repr(result)


def test_coverage_is_checked_on_empty_input_and_after_missing_recognizer(monkeypatch):
    detector = Detector(ner_model=None)
    engine = PolicyEngine(detector)
    empty = Segment("id", "")
    assert "email.format.v1" in detector.scan(empty).rules_run
    context = replace(_LOCAL, required_categories=frozenset({"UNIMPLEMENTED"}))
    assert engine.evaluate(empty, context=context).reasons == ("RECOGNIZER_COVERAGE_INCOMPLETE",)
    context = replace(_LOCAL, required_rules=frozenset({"context.person.kk.v1"}))
    assert engine.evaluate(empty, context=context, language="en").action is Action.BLOCK
    # The execution plan is fixed when the detector is built; a registry that lost a
    # recognizer cannot produce a detector, so no scan can run with partial coverage.
    from presidio_analyzer import RecognizerRegistry

    original = RecognizerRegistry.get_recognizers

    def incomplete(self, **kwargs):
        return [rule for rule in original(self, **kwargs) if rule.name != "email.format.v1"]

    monkeypatch.setattr(RecognizerRegistry, "get_recognizers", incomplete)
    with pytest.raises(DetectionError) as error:
        Detector()
    assert error.value.code == "DETECTION_CONFIG_INVALID"


def test_policy_blocks_on_failed_validator_and_sanitizes_configuration(caplog):
    def fail(value):
        raise RuntimeError(value)

    engine = PolicyEngine(Detector(ner_model=None, extra_rules=(Rule("test.error", "ERROR", ".+", 0.7, validator=fail),)))
    source = "private marker"
    segment = Segment("id", source)
    error = engine.evaluate(segment, context=_LOCAL)
    assert (error.action, error.reasons, error.report) == (Action.BLOCK, ("COVERAGE_INCOMPLETE",), None)
    invalid = replace(_LOCAL, category_rules=(CategoryRule("UNKNOWN", Action.ALLOW),))
    assert engine.evaluate(segment, context=invalid).reasons == ("POLICY_CONFIG_INVALID",)
    assert engine.evaluate(segment, profile=source, context=_LOCAL).reasons == ("POLICY_CONFIG_INVALID",)
    assert engine.evaluate(segment, context=_LOCAL, detection_context=DetectionContext(
        header=42,
    )).reasons == ("DETECTION_CONTEXT_INVALID",)
    assert source not in caplog.text + repr(error)
