"""Document consistency (PR-12): a name found once is protected wherever the document repeats it."""

import json

import pytest

from privacyguard import detection_document
from privacyguard._parser_worker import extract
from privacyguard.detection import DetectionError, Detector
from privacyguard.detection_document import REPEAT_RULE_ID, repeats
from privacyguard.document_ir import DocumentFormat, decode_ir
from privacyguard.ingestion import analyze_document, apply_review
from privacyguard.policies import Action, Profile
from privacyguard.segments import Segment


@pytest.fixture(autouse=True)
def _candidate_mode(monkeypatch):
    """The candidate mode under test; the shipped REPEAT_MODE is checked separately."""
    monkeypatch.setattr(detection_document, "REPEAT_MODE", "inflect")


def _values(texts, found, mode="inflect"):
    return [[(item.entity_type, text[item.start:item.end]) for item in result]
            for text, result in zip(texts, repeats(texts, found, mode), strict=True)]


def _analysis(text, detector=None):
    from privacyguard.policies import PolicyEngine

    payload = json.loads(json.dumps(extract(text.encode(), DocumentFormat.TEXT, [None, None, False])))
    document = decode_ir(payload, "doc-repeat", 1, DocumentFormat.TEXT)
    engine = PolicyEngine(detector or Detector(ner_model=None))
    return document, analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
                                      engine=engine)


def _found(document, analysis):
    return [(span.finding.entity_type, element.segment.text[span.finding.start:span.finding.end],
             span.finding.rule_id)
            for element, (_, decision) in zip(document.elements, analysis.decisions, strict=True)
            for span in decision.spans]


def test_modes_widen_in_order():
    texts = ["Иван Петров подписал договор.", "Петрову позвонили; Петров Н. ответил.", "Иван Петров пришёл."]
    found = [[("PERSON", 0, 11)], [], []]
    assert _values(texts, found, "off") == [[], [], []]
    assert _values(texts, found, "surface") == [[("PERSON", "Иван Петров")], [], [("PERSON", "Иван Петров")]]
    assert _values(texts, found, "parts")[1] == [("PERSON", "Петров Н.")]
    assert _values(texts, found, "inflect")[1] == [("PERSON", "Петрову"), ("PERSON", "Петров Н.")]


def test_surname_propagates_only_last_word_of_cyrillic_person_anchors():
    values = ["Анна Петрова", "Нұрлан Әбенов", "Will Turner", "А. Смирнов", "Борис Cмит", "АО Родник"]
    text = "Анна, Петрова, Петровой, Абенов, Нурлан, Turner, Смирнов, Cмит, Родник, @Петрова"
    found = [[("PERSON", 0, len(value))] for value in values[:-1]] + [[("ORGANIZATION", 0, len(values[-1]))]]
    assert _values([*values, text], [*found, []], "surname")[-1] == [
        ("PERSON", "Петрова"), ("PERSON", "Абенов"),
    ]


def test_kazakh_letters_and_kazakh_case_endings_match_the_same_name():
    texts = ["Нұрлан Әбенов келді.", "Нурлан Абенов", "Әбеновтың өтініші", "Абеновке хат"]
    found = [[("PERSON", 0, 13)], [], [], []]
    values = _values(texts, found)
    assert values[1][0] == ("PERSON", "Нурлан Абенов")
    assert values[2:] == [[("PERSON", "Әбеновтың")], [("PERSON", "Абеновке")]]


def test_organization_surface_quoted_core_and_case_forms():
    texts = ["ТОО «Ромашка» поставщик.", "Оплата «Ромашка»; Ромашкой подписано.", "Ромашка"]
    found = [[("ORGANIZATION", 0, 13)], [], []]
    values = _values(texts, found)
    assert ("ORGANIZATION", "Ромашка") in values[1] and ("ORGANIZATION", "Ромашкой") in values[1]
    assert values[2] == [("ORGANIZATION", "Ромашка")]


def test_a_word_the_document_writes_in_lower_case_is_not_propagated_alone():
    texts = ["Dear Will Turner,", "Will you send it? We will.", "Turner agreed. Роза Ли и роза."]
    found = [[("PERSON", 5, 16)], [], []]
    values = _values(texts, found, "parts")
    assert values[1] == []
    assert values[2] == [("PERSON", "Turner")]


def test_short_words_lower_case_findings_and_other_categories_are_no_anchors():
    texts = ["Ли сказал", "ли", "Ли", "info@example.kz example"]
    found = [[("PERSON", 0, 2)], [("PERSON", 0, 2)], [], [("EMAIL_ADDRESS", 0, 15)]]
    values = _values(texts, found)
    assert values[2] == [("PERSON", "Ли")]  # the whole surface still recurs
    assert values[3] == []


def test_repeat_is_bounded_by_word_boundaries():
    texts = ["Анна Смит", "Аннаполис, Смитсон, @Смит, Смит-Джонс"]
    found = [[("PERSON", 0, 9)], []]
    assert _values(texts, found, "parts")[1] == []


def test_repeat_in_a_document_adds_unconfirmed_evidence_and_keeps_other_findings():
    text = "Иван Петров подписал акт.\nПозже Петрову позвонили, почта ivan@example.kz.\nПетров"
    document, analysis = _analysis(text)
    found = _found(document, analysis)
    assert ("PERSON", "Петрову", REPEAT_RULE_ID) in found
    assert ("PERSON", "Петров", REPEAT_RULE_ID) in found
    assert any(entity == "EMAIL_ADDRESS" for entity, _, _ in found)
    for _, decision in analysis.decisions:
        for span in decision.spans:
            if span.finding.rule_id == REPEAT_RULE_ID:
                assert span.action is Action.MASK and "MATCH_UNCONFIRMED" in span.reasons
    reviewed = apply_review(analysis)
    assert all(span.action is Action.TOKENIZE for _, decision in reviewed.decisions for span in decision.spans
               if span.finding.entity_type == "PERSON")


def test_repeat_never_shortens_or_retypes_a_finding():
    detector = Detector(ner_model=None)
    segment = Segment("s", "Иван Петров, ИИН 950101300038")
    findings = detector.detect(segment)
    assert detector.repeat(((segment, findings),)) == [findings]


def test_document_without_names_is_unchanged():
    document, analysis = _analysis("Счёт оплачен.\nСпасибо.")
    assert _found(document, analysis) == []


def test_repeat_timeout_blocks_the_document(monkeypatch):
    def slow(self, text):
        raise TimeoutError

    monkeypatch.setattr(detection_document.Anchors, "find", slow)
    _, analysis = _analysis("Иван Петров.\nПетров")
    assert analysis.action is Action.BLOCK and analysis.reasons == ("DETECTION_TIMEOUT",)


def test_repeat_input_is_checked():
    detector = Detector(ner_model=None)
    with pytest.raises(DetectionError) as error:
        detector.repeat((("not a segment", ()),))
    assert error.value.code == "COVERAGE_INCOMPLETE"
    with pytest.raises(ValueError):
        detection_document.anchors([], mode="everything")


@pytest.mark.parametrize("text", [
    "Иван Петров\n" + "Петров " * 20_000,
    "Иван Петров\n" + "a" * 200_000,
    "Иван Петров​\nПет​ров\nИван Петров",
    "\ud800" if False else "Иван Петров\n\U0001f600Петров\U0001f600",
])
def test_adverse_documents_complete_with_exact_coordinates(text):
    document, analysis = _analysis(text)
    for element, (_, decision) in zip(document.elements, analysis.decisions, strict=True):
        for span in decision.spans:
            assert 0 <= span.finding.start < span.finding.end <= len(element.segment.text)
