import logging
import socket
import traceback

import pytest
import spacy
import spacy.cli
from presidio_analyzer import RecognizerResult
from presidio_analyzer.nlp_engine import NoOpNlpEngine

from privacyguard import detection_ner
from privacyguard.detection import DetectionError, Detector, Rule, Validation, _RuleRecognizer
from privacyguard.segments import Segment


@pytest.fixture(scope="module")
def detector() -> Detector:
    return Detector(ner_model=None)  # rule behaviour; the model is covered in test_ner.py


@pytest.mark.parametrize(
    ("language", "text", "value", "entity", "rule_id", "validation"),
    [
        ("en", "Email: name+test@example.test", "name+test@example.test",
         "EMAIL_ADDRESS", "email.format.v1", Validation.STRUCTURE_VALID),
        ("ru", "Почта: имя@пример.рф.", "имя@пример.рф",
         "EMAIL_ADDRESS", "email.format.v1", Validation.STRUCTURE_VALID),
        ("kk", "Байланыс: +7 (701) 000-00-00", "+7 (701) 000-00-00",
         "PHONE_NUMBER", "phone.kz_ru.v1", Validation.STRUCTURE_VALID),
        ("en", "Call +12025550100", "+12025550100",
         "PHONE_NUMBER", "phone.international.v1", Validation.STRUCTURE_VALID),
        ("ru", "Телефон 8 900 000 00 00", "8 900 000 00 00",
         "PHONE_NUMBER", "phone.kz_ru.v1", Validation.STRUCTURE_VALID),
        ("kk", "ЖСН № 012345678901", "012345678901",
         "KZ_IIN", "kz.iin.label.v1", Validation.CHECKSUM_INVALID),
        ("ru", "бин: 123456789012", "123456789012",
         "KZ_BIN", "kz.bin.label.v1", Validation.INVALID),
        ("mixed", "Код 012345678901", "012345678901",
         "KZ_IDENTIFIER", "kz.identifier.shape.v1", Validation.AMBIGUOUS),
        ("ru", "Паспорт: 00 00 000000", "00 00 000000",
         "DOCUMENT_NUMBER", "document.label.v1", Validation.INVALID),
        ("kk", "Төлқұжат № n00000000", "n00000000",
         "DOCUMENT_NUMBER", "document.label.v1", Validation.INVALID),
        ("en", "Document number: 000000000", "000000000",
         "DOCUMENT_NUMBER", "document.label.v1", Validation.INVALID),
        ("en", "IBAN: kz070000000000000000", "kz070000000000000000",
         "IBAN_CODE", "kz.iban.v1", Validation.CHECKSUM_VALID),
        ("mixed", "IBAN: KZ08 0000 0000 0000 0000", "KZ08 0000 0000 0000 0000",
         "IBAN_CODE", "kz.iban.v1", Validation.CHECKSUM_INVALID),
    ],
)
def test_baseline_rules(detector, language, text, value, entity, rule_id, validation):
    segment = Segment("opaque-1", text)
    finding, = detector.detect(segment, language=language)
    assert (finding.start, finding.end) == (text.index(value), text.index(value) + len(value))
    assert segment.read_span(finding.start, finding.end) == value
    assert (finding.entity_type, finding.rule_id, finding.validation) == (entity, rule_id, validation)
    assert finding.segment_id == segment.segment_id
    assert finding.source == "presidio"
    assert 0 < finding.score <= 1
    assert not finding.requires_mask


@pytest.mark.parametrize(
    "text",
    [
        "", " \n\t ", "Обычный мәтін without identifiers 🙂",
        "bad..mail@example.test bad@-example.test bad@example bad@host.t",
        "БИН: 1234567890123 X123456789012 １２３４５６７８９０１２",
        "Паспорт: N0000000000; +1234567; +1234567890123456",
        "KZ07AAAAAAAABBBBBBBBB; KZ07000000000000000; KZ07АААА000000000000",
    ],
)
def test_empty_and_negative_examples(detector, text):
    assert detector.detect(Segment("opaque-1", text)) == ()


def test_original_unicode_offsets_and_repeats(detector):
    value = "e\u0301@example.test"
    prefix = "👩🏽‍💻\r\nӘлия: "
    between = "\nRepeat🙂: "
    text = prefix + value + between + value
    segment = Segment("opaque-1", text)
    first, second = detector.detect(segment)
    assert (first.start, first.end) == (len(prefix), len(prefix + value))
    assert (second.start, second.end) == (len(prefix + value + between), len(text))
    assert segment.read_span(first.start, first.end).encode() == value.encode()
    assert segment.read_span(second.start, second.end).encode() == value.encode()
    assert segment.text == text


@pytest.mark.parametrize(("language", "prefix", "value", "entity", "status"), [
    ("kk", "Куәліктің нөмірі — ", "Ｎ－０４１６２０３４", "DOCUMENT_NUMBER", Validation.FORMAT_ONLY),
    ("ru", "БИН контрагента:\r\n", "٢٣٠٤‑٤٠١٢‑٣٤٥٢", "KZ_BIN", Validation.CHECKSUM_VALID),
    ("mixed", "ЖСН / IIN: ", "990101\u202f301207", "KZ_IIN", Validation.CHECKSUM_VALID),
    ("en", "Call ", "＋1（202）555‑0111", "PHONE_NUMBER", Validation.STRUCTURE_VALID),
    ("en", "Mail ", "name＠xn--e1afmkfd．xn--p1ai", "EMAIL_ADDRESS", Validation.STRUCTURE_VALID),
    ("ru", "Доставка ", "e\u0301@cafe\u0301.test", "EMAIL_ADDRESS", Validation.STRUCTURE_VALID),
    ("mixed", "IBAN: ", "КZ07 0000 0000 0000 0000", "IBAN_CODE", Validation.INVALID),
    ("mixed", "Send to ", "contact@ex\u200bample.test", "EMAIL_ADDRESS", Validation.AMBIGUOUS),
    ("mixed", "IIN: ", "990101\u2060301208", "KZ_IIN", Validation.AMBIGUOUS),
])
def test_compatibility_formatting_and_original_span(detector, language, prefix, value, entity, status):
    segment = Segment("synthetic", "🧾\r\n" + prefix + value + "; end")
    finding, = detector.detect(segment, language=language)
    assert (finding.entity_type, finding.validation) == (entity, status)
    assert segment.read_span(finding.start, finding.end) == value


@pytest.mark.parametrize(("language", "text", "entity", "value"), [
    ("kk", "Тізімге Айдос Сарым қосылды.", "PERSON", "Айдос Сарым"),
    ("ru", "Согласовано с Олегом Михайловичем.", "PERSON", "Олегом Михайловичем"),
    ("en", "Send to Alice O’Neill or wait.", "PERSON", "Alice O’Neill"),
    ("mixed", "Review with Ms. Zehra van Dalen, кейін қайта тексеріңіз.", "PERSON", "Zehra van Dalen"),
    ("ru", "Акт отправлен в г. Казань, ул. Малая, д. 14, кв. 3.", "ADDRESS",
     "г. Казань, ул. Малая, д. 14, кв. 3"),
    ("kk", "Мынаған жеткізіңіз: Арал көшесі 7.", "ADDRESS", "Арал көшесі 7"),
    ("en", "Send to 14 Market Avenue, Apt 2.", "ADDRESS", "14 Market Avenue, Apt 2"),
    ("mixed", "Контрагент — «Қарағай» АҚ.", "ORGANIZATION", "«Қарағай» АҚ"),
    ("en", "Vendor is Redwood Instruments LLC.", "ORGANIZATION", "Redwood Instruments LLC"),
    ("kk", "Келісімде әр данасына 850 ₸ төленеді.", "COMMERCIAL_AMOUNT", "850 ₸"),
    ("ru", "Закупочная цена составляет 15 000 RUB.", "COMMERCIAL_AMOUNT", "15 000 RUB"),
    ("en", "They offered payment due within 30 business days.", "COMMERCIAL_TERMS",
     "payment due within 30 business days"),
])
def test_prose_without_field_labels(detector, language, text, entity, value):
    segment = Segment("synthetic", text)
    finding, = detector.detect(segment, language=language)
    assert (finding.entity_type, finding.validation) == (entity, Validation.CONTEXTUAL)
    assert segment.read_span(finding.start, finding.end) == value


def test_custom_rules_still_scan_the_source(detector):
    rule = Rule("custom.source", "OTHER", "ＡＢＣ", 1)
    assert not Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("synthetic", "ABC"))
    finding, = Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("synthetic", "ＡＢＣ"))
    assert finding.rule_id == rule.rule_id


@pytest.mark.parametrize(("text", "value", "entity", "status"), [
    ("Связаться по 77015550119", "77015550119", "PHONE_NUMBER", Validation.AMBIGUOUS),
    ("Call 00 1 ( 202 ) 555-0111.", "00 1 ( 202 ) 555-0111", "PHONE_NUMBER", Validation.STRUCTURE_VALID),
    ("Позвонить: +7 ( 701 ) 555 01 19", "+7 ( 701 ) 555 01 19", "PHONE_NUMBER", Validation.STRUCTURE_VALID),
    ("СНИЛС: 89215550127", "89215550127", "RU_SNILS", Validation.AMBIGUOUS),
    ("SNILS 892-155-501 27", "892-155-501 27", "RU_SNILS", Validation.AMBIGUOUS),
    ("ИИН / БИН: 990101301207", "990101301207", "KZ_IDENTIFIER", Validation.AMBIGUOUS),
    ("ЖСН: 990101\r\n301207", "990101\r\n301207", "KZ_IIN", Validation.AMBIGUOUS),
    ("Согласовано с Ивановым Иваном.", "Ивановым Иваном", "PERSON", Validation.CONTEXTUAL),
    ("Орындаушы Астана зертханасының маманы.", "Астана зертханасының", "ORGANIZATION", Validation.CONTEXTUAL),
    ('Оплатил банк «речной берег».', 'банк «речной берег»', "ORGANIZATION", Validation.CONTEXTUAL),
    ("Ship to 14 Green Avenue, Apt 8, Brookville, NY 11545.",
     "14 Green Avenue, Apt 8, Brookville, NY 11545", "ADDRESS", Validation.CONTEXTUAL),
    ("В согласовании срок неразглашения составляет 12 месяцев.",
     "срок неразглашения составляет 12 месяцев", "COMMERCIAL_TERMS", Validation.CONTEXTUAL),
    ("Hi Amina,\nCould you review this?", "Amina", "PERSON", Validation.CONTEXTUAL),
    ("Please review.\nKind regards,\nLeona Vale", "Leona Vale", "PERSON", Validation.CONTEXTUAL),
    ("They reviewed Amberwell's annual report.", "Amberwell", "ORGANIZATION", Validation.CONTEXTUAL),
])
def test_stage12_local_variants(detector, text, value, entity, status):
    segment = Segment("synthetic", text)
    finding, = detector.detect(segment)
    assert (finding.entity_type, finding.validation) == (entity, status)
    assert segment.read_span(finding.start, finding.end) == value


def test_unlabelled_invalid_compact_number_is_not_guessed(detector):
    assert not detector.detect(Segment("synthetic", "Внутренний номер 81234567890"))
    assert not detector.detect(Segment("synthetic", "Dear Team,\nPlease review the schedule."))


def test_mixed_mode_runs_language_specific_rules_once():
    rules = (
        Rule("kk.field", "KZ_FIELD", "Құпия", 0.7, languages=("kk",)),
        Rule("ru.field", "RU_FIELD", "Секрет", 0.7, languages=("ru",)),
        Rule("en.field", "EN_FIELD", "Private", 0.7, languages=("en",)),
    )
    detector = Detector(ner_model=None, extra_rules=rules)
    segment = Segment("opaque-1", "Құпия Секрет Private a@example.test")
    mixed = detector.detect(segment)
    assert [finding.entity_type for finding in mixed] == [
        "KZ_FIELD", "RU_FIELD", "EN_FIELD", "EMAIL_ADDRESS"
    ]
    assert all(len(finding.evidence) == 1 for finding in mixed)
    for index, language in enumerate(("kk", "ru", "en")):
        assert detector.detect(segment, language=language) == (mixed[index], mixed[-1])


def test_overlap_chain_preserves_union_and_adjacent_span():
    rules = (
        Rule("first", "CUSTOM", "abc", 0.8),
        Rule("second", "CUSTOM", "cde", 0.9, priority=2),
        Rule("third", "CUSTOM", "efg", 0.8),
        Rule("adjacent", "CUSTOM", "hi", 0.9),
    )
    segment = Segment("opaque-1", "abcdefghi")
    detector = Detector(ner_model=None, extra_rules=rules)
    joined, adjacent = detector.detect(segment)
    assert (joined.start, joined.end, joined.requires_mask) == (0, 7, True)
    assert [e.rule_id for e in joined.evidence] == ["second", "first", "third"]
    assert (adjacent.start, adjacent.end, adjacent.requires_mask) == (7, 9, False)
    assert Detector(ner_model=None, extra_rules=rules[::-1]).detect(segment) == (joined, adjacent)
    assert all(detector.detect(segment) == (joined, adjacent) for _ in range(5))


def test_containment_and_ties_rank_by_priority_validation_length_and_rule_id():
    rules = (
        Rule("outer", "CUSTOM", "abcdef", 0.5, priority=5, checksum=lambda _: True),
        Rule("z.outer", "CUSTOM", "abcdef", 0.9, priority=5, checksum=lambda _: True),
        Rule("nested", "CUSTOM", "bcd", 0.8, priority=5, checksum=lambda _: True),
        Rule("format", "CUSTOM", "abcdef", 0.8, priority=5),
        Rule("invalid", "CUSTOM", "abcdef", 0.8, priority=5, checksum=lambda _: False),
        Rule("lower", "CUSTOM", "abcdef", 1, priority=4, checksum=lambda _: True),
    )
    finding, = Detector(ner_model=None, extra_rules=rules).detect(Segment("opaque-1", "abcdef"))
    assert (finding.start, finding.end, finding.requires_mask) == (0, 6, False)
    assert [e.rule_id for e in finding.evidence] == [
        "outer", "z.outer", "nested", "format", "invalid", "lower"
    ]


@pytest.mark.parametrize("other_type", ["CUSTOM", "OTHER"])
def test_required_mask_for_higher_ranked_inner_or_incompatible_category(other_type):
    rules = (
        Rule("outer", "CUSTOM", "abcdef", 0.8),
        Rule("inner", other_type, "bcd", 0.8, priority=2),
    )
    finding, = Detector(ner_model=None, extra_rules=rules).detect(Segment("opaque-1", "abcdef"))
    assert (finding.start, finding.end, finding.rule_id, finding.requires_mask) == (0, 6, "inner", True)
    assert (finding.evidence[0].start, finding.evidence[0].end) == (1, 4)


def test_exact_cross_category_conflict_requires_mask():
    rule = Rule("other", "OTHER", "user@example.test", 0.8)
    finding, = Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("opaque-1", "user@example.test"))
    assert finding.requires_mask
    assert {e.entity_type for e in finding.evidence} == {"EMAIL_ADDRESS", "OTHER"}


@pytest.mark.parametrize(("language", "text", "value", "entity"), [
    ("ru", "Обратная связь: trial . inbox @ example . test; ответ в четверг.",
     "trial . inbox @ example . test", "EMAIL_ADDRESS"),
    ("en", "Callback + 44 20 7946 0958; next window.", "+ 44 20 7946 0958", "PHONE_NUMBER"),
    ("ru", "СНИЛС № 000 - 000 - 000 04; копия.", "000 - 000 - 000 04", "RU_SNILS"),
    ("ru", "Доставить: ул . Сиреневая, д . 38; часы приёма.", "ул . Сиреневая, д . 38", "ADDRESS"),
    ("kk", "Қол қоюшы: Әсима Жетен; қолтаңба күтілуде.", "Әсима Жетен", "PERSON"),
    ("mixed", "Жеткізуші: «Ақбұлақ-Маяк»; confirmed.", "«Ақбұлақ-Маяк»", "ORGANIZATION"),
    ("en", "The renewal price is GBP 17.25.", "GBP 17.25", "COMMERCIAL_AMOUNT"),
])
def test_structural_and_contextual_variants_keep_original_range(detector, language, text, value, entity):
    segment = Segment("synthetic-variant", text)
    finding, = detector.detect(segment, language=language)
    assert (finding.entity_type, finding.start, finding.end) == (entity, text.index(value), text.index(value) + len(value))


def test_split_passport_protects_both_values_and_keeps_labels(detector):
    segment = Segment("synthetic-passport", "Паспорт, серия 13 82, номер 000004; оригинал в архиве.")
    findings = detector.detect(segment, language="ru")
    assert [(item.entity_type, segment.read_span(item.start, item.end), item.validation) for item in findings] == [
        ("DOCUMENT_NUMBER", "13 82", Validation.AMBIGUOUS),
        ("DOCUMENT_NUMBER", "000004", Validation.AMBIGUOUS),
    ]


@pytest.mark.parametrize("text", (
    "Reminder: a speaker @ a venue. Programme attached.",
    "The supplier is due Monday.",
    "Applicant: requires additional review.",
    "Version 13 - 82 - 000004; released.",
))
def test_contextual_variants_avoid_similar_public_text(detector, text):
    assert detector.detect(Segment("synthetic-negative", text)) == ()


def test_canonical_unicode_and_removed_control_have_distinct_validation(detector):
    first = "re\u0301sume\u0301@example.test"
    second = "loc\u200bal@example.test"
    segment = Segment("synthetic-unicode", f"Å / {first}; {second}")
    canonical, removed = detector.detect(segment)
    assert segment.read_span(canonical.start, canonical.end) == first
    assert canonical.validation is Validation.STRUCTURE_VALID
    assert segment.read_span(removed.start, removed.end) == second
    assert removed.validation is Validation.AMBIGUOUS


def test_spaced_candidate_does_not_extend_confirmed_mail_into_prose(detector):
    segment = Segment("synthetic-mail", "Questions - dispatch@fixture.test . Next steps")
    finding, = detector.detect(segment)
    assert segment.read_span(finding.start, finding.end) == "dispatch@fixture.test"
    assert finding.validation is Validation.STRUCTURE_VALID


def test_same_rule_overlap_preserves_tail():
    rule = Rule("custom", "CUSTOM", "aba", 0.7)
    finding, = Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("opaque-1", "ababa"))
    assert (finding.start, finding.end, finding.requires_mask) == (0, 5, True)
    assert [(item.start, item.end) for item in finding.evidence] == [(0, 3), (2, 5)]


@pytest.mark.parametrize(
    "extra_rules",
    [
        [],
        (Rule("email.format.v1", "CUSTOM", "x", 0.8),),
        (Rule("bad id", "CUSTOM", "x", 0.8),),
        (Rule("custom", "bad type", "x", 0.8),),
        (Rule("custom", "CUSTOM", "[secret", 0.8),),
        (Rule("custom", "CUSTOM", "a*", 0.8),),
        (Rule("custom", "CUSTOM", "x", float("nan")),),
        (Rule("custom", "CUSTOM", "x", -1),),
        (Rule("custom", "CUSTOM", "x", 0.8, priority=True),),
        (Rule("custom", "CUSTOM", "x", 0.8, languages=()),),
        (Rule("custom", "CUSTOM", "x", 0.8, languages=("kk", "kk")),),
        (Rule("custom", "CUSTOM", "x", 0.8, languages=("invalid",)),),
        (Rule("custom", "CUSTOM", "x", 0.8, checksum="invalid"),),
    ],
)
def test_invalid_configuration(extra_rules):
    with pytest.raises(DetectionError, match="^DETECTION_CONFIG_INVALID$") as failure:
        Detector(ner_model=None, extra_rules=extra_rules)
    assert failure.value.__context__ is None


def test_unsupported_parameters_fail_before_empty_shortcut(detector):
    segment = Segment("opaque-1", "")
    with pytest.raises(DetectionError, match="^DETECTION_LANGUAGE_UNSUPPORTED$"):
        detector.detect(segment, language="sample-private-input")
    with pytest.raises(DetectionError, match="^DETECTION_SEGMENT_INVALID$"):
        detector.detect("sample-private-input")
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        detector.detect(segment, score_threshold=0.99)


@pytest.mark.parametrize("pattern", ["(?=a)", "(?P<value>z)?a"])
def test_invalid_bounds_from_rules_fail_scan(pattern):
    rule = Rule("custom", "CUSTOM", pattern, 0.7)
    with pytest.raises(DetectionError, match="^COVERAGE_INCOMPLETE$"):
        Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("opaque-1", "a"))


@pytest.mark.parametrize(
    ("exception", "code"),
    [(RuntimeError, "COVERAGE_INCOMPLETE"), (TimeoutError, "DETECTION_TIMEOUT")],
)
def test_failure_discards_other_matches_and_sanitizes_exception(exception, code, caplog):
    text = "private@example.test"

    def fail(value):
        raise exception(value)

    rule = Rule("custom", "CUSTOM", r"private@example\.test", 0.8, checksum=fail)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(DetectionError, match=f"^{code}$") as failure:
            Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("opaque-1", text))
    assert failure.value.code == code
    assert failure.value.__context__ is None
    assert text not in "".join(traceback.format_exception(failure.value))
    assert text not in caplog.text


def test_recognizer_invalid_span_is_rejected(monkeypatch, detector):
    monkeypatch.setattr(
        _RuleRecognizer,
        "analyze",
        lambda self, *args: [RecognizerResult(self.rule.entity_type, 0, 999, self.rule.score)],
    )
    with pytest.raises(DetectionError, match="^COVERAGE_INCOMPLETE$"):
        detector.detect(Segment("opaque-1", "a"))


def test_regex_timeout_is_fail_closed():
    rule = Rule("custom", "CUSTOM", r"(?:a+)+b", 0.7)
    with pytest.raises(DetectionError, match="^DETECTION_TIMEOUT$"):
        Detector(ner_model=None, extra_rules=(rule,)).detect(Segment("opaque-1", "a" * 50_000))


def test_presidio_recognizer_timeout_blocks_instead_of_dropping(monkeypatch):
    """Presidio's own loop logs a timeout and returns the partial scan as complete (SR-12)."""
    from presidio_analyzer import pattern_recognizer

    from privacyguard import detection

    text = "4111 1111 1111 1111; " * 10_000
    card = next(step.recognizer for step in Detector(ner_model=None)._plans["mixed"]
                if step.recognizer.name == "presidio.credit_card.v1")
    full = card.analyze(text, ["CREDIT_CARD"])
    assert len(full) == 10_000
    assert full == card._inner.analyze(text, ["CREDIT_CARD"], None)  # same patterns and checksum
    monkeypatch.setattr(pattern_recognizer, "REGEX_TIMEOUT_SECONDS", 1e-6)
    assert len(card._inner.analyze(text, ["CREDIT_CARD"], None)) < len(full)  # upstream: silent partial
    monkeypatch.setattr(detection, "REGEX_SECONDS", 1e-6)
    with pytest.raises(TimeoutError):
        card.analyze(text, ["CREDIT_CARD"])
    with pytest.raises(DetectionError, match="^DETECTION_TIMEOUT$"):
        Detector(ner_model=None).detect(Segment("opaque-1", text))


def test_presidio_loggers_cannot_print_values():
    # IbanRecognizer logs "Failed to validate text <value>"; values never reach a console (SR-11).
    assert logging.getLogger("presidio-analyzer").disabled
    assert logging.getLogger("presidio-anonymizer").disabled


def test_local_run_without_network_or_model_download(monkeypatch, caplog):
    attempts = []

    def forbidden(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("unexpected network call or model download")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(spacy.cli, "download", forbidden)
    # The packaged recognizer is loaded from the program folder after its hash check;
    # the rule pass itself keeps Presidio's NoOpNlpEngine.
    monkeypatch.setattr(detection_ner, "_PACKAGED", None)
    source = "private@example.test"
    segment = Segment("opaque-test", source)
    with caplog.at_level(logging.DEBUG):
        detector = Detector()
        result = detector.detect(segment)
    assert isinstance(detector._nlp, NoOpNlpEngine)
    assert len(result) == 1
    assert not attempts
    assert source not in repr(result)
    assert source not in caplog.text
