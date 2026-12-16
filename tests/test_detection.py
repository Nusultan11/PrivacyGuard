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
    ("mixed", "IBAN: ", "КZ07 0000 0000 0000 0000", "IBAN_CODE", Validation.AMBIGUOUS),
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
    ("СНИЛС: 89215550127", "89215550127", "RU_SNILS", Validation.CHECKSUM_INVALID),
    ("SNILS 892-155-501 27", "892-155-501 27", "RU_SNILS", Validation.CHECKSUM_INVALID),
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


@pytest.mark.parametrize(("text", "values"), [
    # detection.v13: Kazakh state bodies with place chains and case suffixes (synthetic sentences).
    ("Ақтөбе облысы Алға аудандық мәслихатының шешімі күшін жойды.",
     [("ORGANIZATION", "Ақтөбе облысы Алға аудандық мәслихатының")]),
    ("Заңына сәйкес, Әйтеке би аудандық мәслихаты ШЕШТІ:", [("ORGANIZATION", "Әйтеке би аудандық мәслихаты")]),
    ("Аққайың ауданы мәслихатының хатшысы Б. Сәрсенов қол қойды.",
     [("ORGANIZATION", "Аққайың ауданы мәслихатының"), ("PERSON", "Б. Сәрсенов")]),
    ("Петропавл қаласы әкімдігінің қаулысы.", [("ORGANIZATION", "Петропавл қаласы әкімдігінің")]),
    ("Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитеті хабарлады.",
     [("ORGANIZATION", "Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитеті")]),
    ("Цифрлық даму, инновациялар және аэроғарыш өнеркәсібі министрлігінің бұйрығы.",
     [("ORGANIZATION", "Цифрлық даму, инновациялар және аэроғарыш өнеркәсібі министрлігінің")]),
    ("Ауыл шаруашылығы министрлігі мен Ұлттық қауіпсіздік комитетінің өкілдері келді.",
     [("ORGANIZATION", "Ауыл шаруашылығы министрлігі"), ("ORGANIZATION", "Ұлттық қауіпсіздік комитетінің")]),
    ("Ақмола облысы әкімдігінің білім басқармасы мәлімдеді.",
     [("ORGANIZATION", "Ақмола облысы әкімдігінің білім басқармасы")]),
    ("Ақкөл аудандық мәдениет және тілдерді дамыту бөлімінің басшысы келді.",
     [("ORGANIZATION", "Ақкөл аудандық мәдениет және тілдерді дамыту бөлімінің")]),
    ('"Арал аудандық мәслихат аппараты" мемлекеттік мекемесінің қызметшілері.',
     [("ORGANIZATION", '"Арал аудандық мәслихат аппараты" мемлекеттік мекемесінің')]),
    ("қосымшаСолтүстік Қазақстан облысы әкімдігінің қаулысы",
     [("ORGANIZATION", "Солтүстік Қазақстан облысы әкімдігінің")]),
    ("Мәслихат хатшысыЕ. Лдибаев", [("PERSON", "Е. Лдибаев")]),
    ("Ұлттық экономика министрі А.Б. Құлымбетовке жүктелсін.", [("PERSON", "А.Б. Құлымбетовке")]),
    ("Президенті Қ.ТОҚАЕВ", [("PERSON", "Қ.ТОҚАЕВ")]),
    # Adverse: generic bodies, possessor phrases, lists, streets named after people, item letters.
    ("Осы шешімнің орындалуын бақылау аудандық мәслихаттың тұрақты комиссиясына жүктелсін.", []),
    ("Осы бұйрықтың орындалуын бақылау Комитет төрағасына жүктелсін.", []),
    ("Жұмыспен қамтудың жекеше агенттігінің өкілі келді.", []),
    ("Бұл жұмыс Қазақстан Республикасының шет елдердегі мекемелерімен жүргізіледі.", []),
    ("Учаске Ш. Уәлиханов көшесінен басталады.", []),
    ("Мен бүгін келдім. Б. Шешім туралы ақпарат.", []),
])
def test_kazakh_state_bodies_and_initialled_names(detector, text, values):
    segment = Segment("synthetic", text)
    found = [(f.entity_type, segment.read_span(f.start, f.end)) for f in detector.detect(segment, language="kk")]
    assert found == values
    assert [(f.entity_type, segment.read_span(f.start, f.end))
            for f in detector.detect(segment, language="mixed")] == values


def test_short_cell_prefilters_match_full_scan(detector, monkeypatch):
    from dataclasses import replace

    texts = ["+12345678", "ИНН 1234567890", "БИК 041234567", "СНИЛС 112-233-445 95",
             "Паспорт серия 12 34 номер 123456", "ИИН １２３４５６７８９０１２",
             "Қаржы министрлігі", "Астана қаласы білім басқармасы", "No matches"]
    segments = [Segment(str(i), text) for i, text in enumerate(texts)]
    filtered = [detector.scan(s) for s in segments]
    plan = detector._plans["mixed"]
    monkeypatch.setitem(detector._plans, "mixed", tuple(replace(s, min_digits=0) for s in plan))
    for step in plan:
        if isinstance(step.recognizer, _RuleRecognizer):
            monkeypatch.setattr(step.recognizer, "_head", None)
    assert filtered == [detector.scan(s) for s in segments]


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


@pytest.mark.parametrize(("text", "value", "entity", "status"), [
    # Official KZ BIN 6th digit '3' for joint peasant/farming enterprise (KH)
    ("БИН: 230563000016", "230563000016", "KZ_BIN", Validation.CHECKSUM_VALID),
    # Bare grouped KZ IIN/BIN with valid checksum (no label)
    ("Данные 990101 301207 получены.", "990101 301207", "KZ_IIN", Validation.CHECKSUM_VALID),
    ("Реквизиты 2304 4012 3452 проверены.", "2304 4012 3452", "KZ_BIN", Validation.CHECKSUM_VALID),
    # Dashed KZ IBAN
    ("Счёт: KZ86-125K-ZT50-0410-0100", "KZ86-125K-ZT50-0410-0100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    # Official RU SNILS Federal Law 27-FZ checksum: normal, sum=100->00, sum=101->00, <=001-001-998, bare formatted
    ("СНИЛС: 112-233-445 95", "112-233-445 95", "RU_SNILS", Validation.CHECKSUM_VALID),
    ("СНИЛС 001-392-272 00", "001-392-272 00", "RU_SNILS", Validation.CHECKSUM_VALID),
    ("СНИЛС 001-742-517 00", "001-742-517 00", "RU_SNILS", Validation.CHECKSUM_VALID),
    ("СНИЛС: 001-001-998 11", "001-001-998 11", "RU_SNILS", Validation.FORMAT_ONLY),
    ("Карточка 112-233-445 95 выдана.", "112-233-445 95", "RU_SNILS", Validation.CHECKSUM_VALID),
    # Russian foreign passport
    ("Загранпаспорт: 75 1234567", "75 1234567", "DOCUMENT_NUMBER", Validation.FORMAT_ONLY),
    # Kazakhstan bank account labels (ИИК / ЖСК / р/с) & bare dashed / multiline IBAN
    ("ИИК: KZ86125KZT5004100100", "KZ86125KZT5004100100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    ("ЖСК: KZ86 125K ZT50 0410 0100", "KZ86 125K ZT50 0410 0100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    ("р/с: KZ86-125K-ZT50-0410-0100", "KZ86-125K-ZT50-0410-0100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    ("Оплата на KZ86-125K-ZT50-0410-0100 выполнена.", "KZ86-125K-ZT50-0410-0100", "IBAN_CODE", Validation.CHECKSUM_VALID),
    ("ИИК:\nKZ86125KZT\n5004100100", "KZ86125KZT\n5004100100", "IBAN_CODE", Validation.AMBIGUOUS),
    # Unusually grouped / nbsp / dot / multiline IIN, BIN, SNILS, international passport
    ("Номер 990 101 301 207 принят.", "990 101 301 207", "KZ_IIN", Validation.CHECKSUM_VALID),
    ("Данные 230440-123-452 проверены.", "230440-123-452", "KZ_BIN", Validation.CHECKSUM_VALID),
    ("ИИН: 990101.301207", "990101.301207", "KZ_IIN", Validation.CHECKSUM_VALID),
    ("БИН:\n2304\n4012\n3452", "2304\n4012\n3452", "KZ_BIN", Validation.AMBIGUOUS),
    ("Карточка 112 233 445 95 выдана.", "112 233 445 95", "RU_SNILS", Validation.CHECKSUM_VALID),
    ("СНИЛС:\n112-233-445 95", "112-233-445 95", "RU_SNILS", Validation.CHECKSUM_VALID),
    ("ID number: AB1234567", "AB1234567", "DOCUMENT_NUMBER", Validation.FORMAT_ONLY),
    ("Факс: +7\u00a0(701)\u00a0555\u00a001\u00a019", "+7\u00a0(701)\u00a0555\u00a001\u00a019", "PHONE_NUMBER", Validation.STRUCTURE_VALID),
])
def test_formal_identifier_validators_and_grouped_forms(detector, text, value, entity, status):
    segment = Segment("synthetic-formal", text)
    finding, = detector.detect(segment)
    assert (finding.entity_type, finding.validation) == (entity, status)
    assert segment.read_span(finding.start, finding.end) == value


@pytest.mark.parametrize("text", [
    "Код заказа 892-155-501 27 не подтверждён.",
    "Код заказа 123 456 789 01 не подтверждён.",
    "Партия 123456 789012 отгружена.",
    "Справочник 2305 6300 0010 устарел.",
    "Партия 990 101 301 200 отклонена.",
])
def test_bare_invalid_grouped_identifiers_are_not_false_positives(detector, text):
    assert detector.detect(Segment("synthetic-formal-neg", text)) == ()


@pytest.mark.parametrize(("language", "text", "value"), [
    ("kk", "Жеткізу: 010000, Астана қаласы, Достық к-сі, 18-үй, 45-пәтер.",
     "010000, Астана қаласы, Достық к-сі, 18-үй, 45-пәтер"),
    ("kk", "A05B2C3, Алматы қ., Абай даңғ., 10/1, 12-кеңсе",
     "A05B2C3, Алматы қ., Абай даңғ., 10/1, 12-кеңсе"),
    ("ru", "Доставка: 125009, г. Москва, ул. Тверская, д. 7, корп. 2, стр. 1, кв. 12.",
     "125009, г. Москва, ул. Тверская, д. 7, корп. 2, стр. 1, кв. 12"),
    ("ru", "Московская область, г. Химки, пр-кт Мира, д. 14А, оф. 5",
     "Московская область, г. Химки, пр-кт Мира, д. 14А, оф. 5"),
    ("ru", "125009, г. Москва,\nул. Тверская, д. 7,\nкв. 12",
     "125009, г. Москва,\nул. Тверская, д. 7,\nкв. 12"),
    ("en", "Office at 10 Downing Street, London, SW1A 2AA.",
     "10 Downing Street, London, SW1A 2AA"),
    ("en", "Mail to Flat 3, 221B Baker Street, London NW1 6XE.",
     "Flat 3, 221B Baker Street, London NW1 6XE"),
    ("en", "Send forms to P.O. Box 1234, Austin, TX 78701.",
     "P.O. Box 1234, Austin, TX 78701"),
    ("en", "14 Market Avenue\nSuite 400\nAustin, TX 78701",
     "14 Market Avenue\nSuite 400\nAustin, TX 78701"),
])
def test_multilingual_postal_addresses(detector, language, text, value):
    segment = Segment("synthetic-addr", text)
    finding, = detector.detect(segment, language=language)
    assert finding.entity_type == "ADDRESS"
    assert segment.read_span(finding.start, finding.end) == value


@pytest.mark.parametrize("text", [
    "Офис открыт в г. Москва и в Алматы қаласы.",
    "Регион поставки: Московская область и Республика Казахстан.",
    "Conferences in London, UK and New York, USA.",
    "Столица — Астана, крупнейший город — Алматы.",
])
def test_standalone_geographical_names_are_not_postal_addresses(detector, text):
    assert not [f for f in detector.detect(Segment("synthetic-geo-neg", text)) if f.entity_type == "ADDRESS"]


@pytest.mark.parametrize(("language", "text", "entity", "value"), [
    ("ru", "Должностной оклад составляет 450 000 руб.", "COMMERCIAL_AMOUNT", "450 000 руб."),
    ("kk", "Қызметкердің жалақысы 650 000 тг.", "COMMERCIAL_AMOUNT", "650 000 тг."),
    ("en", "Executive annual salary of $120,000.", "COMMERCIAL_AMOUNT", "$120,000"),
    ("en", "Aggregate liability cap of $2.5 million.", "COMMERCIAL_AMOUNT", "$2.5 million"),
    ("en", "Reported EBITDA of EUR 4.2M.", "COMMERCIAL_AMOUNT", "EUR 4.2M"),
    ("en", "Total liability shall not exceed $1,000,000 under this contract.", "COMMERCIAL_AMOUNT", "$1,000,000"),
    ("en", "Minimum annual commitment of USD 250,000.", "COMMERCIAL_AMOUNT", "USD 250,000"),
    ("ru", "Установлена неустойка в размере 0.1% за каждый день просрочки.",
     "COMMERCIAL_TERMS", "неустойка в размере 0.1% за каждый день"),
    ("kk", "Келісімде айыппұл мөлшері 0.5% күніне бекітілді.",
     "COMMERCIAL_TERMS", "айыппұл мөлшері 0.5% күніне"),
    ("en", "Subject to a late fee of 1.5% per month.", "COMMERCIAL_TERMS", "late fee of 1.5% per month"),
    ("en", "Licensee shall pay a royalty rate of 7.5% on products.", "COMMERCIAL_TERMS", "royalty rate of 7.5%"),
    ("en", "Partner receives 15% of net sales each quarter.", "COMMERCIAL_TERMS", "15% of net sales"),
    ("en", "Includes a non-compete period of 24 months.", "COMMERCIAL_TERMS", "non-compete period of 24 months"),
    ("en", "A non-competition obligation for a period of two (2) years applies.",
     "COMMERCIAL_TERMS", "non-competition obligation for a period of two (2) years"),
    ("ru", "Согласовано условие эксклюзивности на 3 года.", "COMMERCIAL_TERMS", "условие эксклюзивности на 3 года"),
    ("ru", "Предусмотрена скидка за объём 12%.", "COMMERCIAL_TERMS", "скидка за объём 12%"),
    ("kk", "Шарт бойынша алдын ала төлем 30%.", "COMMERCIAL_TERMS", "30%"),
    ("en", "Aggregate liability under this Agreement shall not exceed the fees paid in the prior year.",
     "COMMERCIAL_TERMS", "Aggregate liability under this Agreement shall not exceed the fees paid in the prior year"),
    ("en", "Licensor grants Licensee the sole and exclusive right to distribute in Europe.",
     "COMMERCIAL_TERMS", "sole and exclusive right"),
    ("en", "Vendor agrees not to directly or indirectly solicit or hire any employees of Client.",
     "COMMERCIAL_TERMS", "agrees not to directly or indirectly solicit or hire any employees"),
    ("en", "Partner shall not directly or indirectly compete with the business.",
     "COMMERCIAL_TERMS", "shall not directly or indirectly compete with"),
    ("en", "Buyer agrees to purchase at least 10,000 units per year.",
     "COMMERCIAL_TERMS", "agrees to purchase at least 10,000 units per year"),
    ("en", "Supplier offers most-favored-nation pricing under this schedule.",
     "COMMERCIAL_TERMS", "most-favored-nation"),
    ("en", "Delay triggers liquidated damages equal to $5,000 per week.",
     "COMMERCIAL_TERMS", "liquidated damages equal to $5,000 per week"),
    ("ru", "Совокупная ответственность стороны не превышает сумму договора за 12 месяцев.",
     "COMMERCIAL_TERMS", "Совокупная ответственность стороны не превышает сумму договора за 12 месяцев"),
    ("ru", "Партнёр назначается эксклюзивным дистрибьютором на территории РФ.",
     "COMMERCIAL_TERMS", "эксклюзивным дистрибьютором"),
    ("ru", "Установлен минимальный годовой объём закупок по графику.",
     "COMMERCIAL_TERMS", "минимальный годовой объём закупок"),
    ("ru", "Стороны согласовали режим наибольшего благоприятствования при поставках.",
     "COMMERCIAL_TERMS", "режим наибольшего благоприятствования"),
    ("en", "Invoices shall be paid within thirty (30) calendar days of receipt.",
     "COMMERCIAL_TERMS", "thirty (30) calendar days"),
    ("ru", "Оплата производится в течение 15 (пятнадцати) банковских дней.",
     "COMMERCIAL_TERMS", "15 (пятнадцати) банковских дней"),
    ("kk", "Төлем 10 жұмыс күні ішінде жүргізіледі.", "COMMERCIAL_TERMS", "10 жұмыс күні"),
    ("ru", "Выплата роялти в размере 6.5% ежеквартально.",
     "COMMERCIAL_TERMS", "роялти в размере 6.5%"),
    ("kk", "Жеткізушіге айрықша құқық беріледі.", "COMMERCIAL_TERMS", "айрықша құқық"),
    ("kk", "Жалпы жауапкершілік шарт сомасынан аспауы тиіс.",
     "COMMERCIAL_TERMS", "Жалпы жауапкершілік шарт сомасынан аспауы тиіс"),
])
def test_confidential_commercial_information(detector, language, text, entity, value):
    segment = Segment("synthetic-comm", text)
    finding, = detector.detect(segment, language=language)
    assert (finding.entity_type, finding.validation) == (entity, Validation.CONTEXTUAL)
    assert segment.read_span(finding.start, finding.end) == value


@pytest.mark.parametrize("text", [
    "Купили 5 кг яблок за 1500 тенге в магазине.",
    "Invoices shall be reviewed within thirty (30) calendar days.",
    "Проверка производится в течение 15 банковских дней.",
    "Кездесу 10 жұмыс күні ішінде өтеді.",
    "The conference lasted 30 days in total.",
    "Temperature increased by 15% over the decade.",
    "The building has 500 windows and 12 floors.",
    "The report shall not exceed 50 pages.",
    "More than 20% of voters participated.",
    "The West Bank region is discussed in the article.",
    "U.S. Congress passed a public resolution.",
    "He works at New York headquarters.",
    "Облыс орталығы бүгін ашылды.",
])
def test_ordinary_numbers_and_clauses_are_not_commercial_confidential(detector, text):
    assert not [f for f in detector.detect(Segment("synthetic-comm-neg", text))
                if f.entity_type in {"COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS", "ORGANIZATION", "PERSON"}]


# detection.v11: Russian requisites (checksum/structure validated, label-anchored).
@pytest.mark.parametrize(("text", "value", "entity", "status"), [
    ("ИНН 7707083893", "7707083893", "RU_INN", Validation.CHECKSUM_VALID),
    ("ИНН: 500100732259", "500100732259", "RU_INN", Validation.CHECKSUM_VALID),
    ("ОГРН 1027700132195", "1027700132195", "RU_OGRN", Validation.CHECKSUM_VALID),
    ("БИК 044525225", "044525225", "RU_BIK", Validation.STRUCTURE_VALID),
    ("р/с 40702810938000012345", "40702810938000012345", "RU_BANK_ACCOUNT", Validation.STRUCTURE_VALID),
])
def test_russian_requisites_are_found_by_label(detector, text, value, entity, status):
    found = [f for f in detector.detect(Segment("requisites", text), language="ru") if f.entity_type == entity]
    assert [(text[f.start:f.end], f.validation) for f in found] == [(value, status)]


def test_russian_requisite_validators_reject_bad_checksums_and_shapes():
    from privacyguard.validation import validate_ru_bank_account, validate_ru_bik, validate_ru_inn, validate_ru_ogrn

    assert validate_ru_inn("7707083894") is Validation.CHECKSUM_INVALID
    assert validate_ru_inn("500100732250") is Validation.CHECKSUM_INVALID
    assert validate_ru_inn("0000000000") is Validation.INVALID
    assert validate_ru_inn("12345") is Validation.INVALID
    assert validate_ru_ogrn("1027700132196") is Validation.CHECKSUM_INVALID
    assert validate_ru_ogrn("123") is Validation.INVALID
    assert validate_ru_bik("123456789") is Validation.INVALID
    assert validate_ru_bank_account("12345678901234567890") is Validation.INVALID


def test_cyrillic_homoglyph_iban_is_folded_but_never_trusted():
    from privacyguard.validation import validate_iban

    assert validate_iban("KZ07 0000 0000 0000 0000") is Validation.CHECKSUM_VALID
    assert validate_iban("КZ07 0000 0000 0000 0000") is Validation.AMBIGUOUS  # Cyrillic К
    assert validate_iban("КZ08 0000 0000 0000 0000") is Validation.CHECKSUM_INVALID


# detection.v20: court case, complaint and application numbers after their label (CASE_NUMBER).
@pytest.mark.parametrize(("text", "values"), [
    ("The case originated in an application (no. 40593/04) against Poland.", ["40593/04"]),
    ("The case originated in two applications (nos. 31706/10 and 33088/10) against Turkey.",
     ["31706/10", "33088/10"]),
    ("joined to applications nos. 58372/00, 61878/00, 63477/00 and 63961/00 lodged",
     ["58372/00", "61878/00", "63477/00", "63961/00"]),
    ("Civil Court (file nos. 2004/351 and 2004/352)", ["2004/351", "2004/352"]),
    ("see Prencipe v. Monaco, no. 43376/06, §§ 62-63", ["43376/06"]),
    ("Решение по делу № А40-123456/2023 от 5 мая.", ["А40-123456/2023"]),
    ("Уголовное дело №12101450001000123 возбуждено.", ["12101450001000123"]),
    ("Номер дела 2-1234/2024; жалоба № 33-5678/2023 и № 33-5679/2023.",
     ["2-1234/2024", "33-5678/2023", "33-5679/2023"]),
    ("Іс № 7599-23-00-2/1234 бойынша шешім шығарылды.", ["7599-23-00-2/1234"]),
    # detection.v21: a court registry number in parentheses, and a joined range after "nos."
    ("The case originated in an application (32340/96) against the United Kingdom.", ["32340/96"]),
    ("the applicants Beet (47676/99) and Lloyd ( 9214/80 ), see (47675/99, McAndrew)",
     ["47676/99", "9214/80", "47675/99"]),
    ("two applications against the United Kingdom (nos. 14553-14554/89)", ["14553-14554/89"]),
])
def test_case_numbers_are_found_after_their_label(detector, text, values):
    found = [f for f in detector.detect(Segment("case", text)) if f.entity_type == "CASE_NUMBER"]
    assert [text[f.start:f.end] for f in found] == values
    assert {f.validation for f in found} == {Validation.FORMAT_ONLY}


@pytest.mark.parametrize("text", [
    "Article 6 of the Convention and Article 1 of Protocol No. 1 apply.",
    "In case no one answers, call again.",
    "Дело № 5 рассмотрено; дело № жалоба отклонена.",
    "Budget item 15/2026 covers 3/4 of the costs; no. 3/4 is a fraction.",
    "No. 12 and nos. 1/2 are page numbers.",
    "Application no. 00000/00 and no. 000/00 are placeholders.",
    "Іс жүргізу 2024 жылы басталды.",
    "The academic year (1998/99) and the season (2019/20) are dates; (123/45) is too short.",
    "A ratio (12345/678) or a path (12345/67/8) and text(12345/67) are not registry numbers.",
])
def test_numbers_without_a_case_label_or_shape_are_not_case_numbers(detector, text):
    assert not [f for f in detector.detect(Segment("case-negative", text)) if f.entity_type == "CASE_NUMBER"]


def test_case_number_validator_needs_a_case_shape():
    from privacyguard.validation import validate_case_number

    assert validate_case_number("40593/04") is Validation.FORMAT_ONLY
    assert validate_case_number("2-15") is Validation.FORMAT_ONLY
    assert validate_case_number("123") is Validation.FORMAT_ONLY
    assert validate_case_number("12") is Validation.INVALID
    assert validate_case_number("жалоба") is Validation.INVALID
    assert validate_case_number("000/00") is Validation.INVALID
    assert validate_case_number("1" * 41) is Validation.INVALID


def test_case_numbers_are_an_unlocked_category_in_three_languages():
    from privacyguard.categories import describe, localized

    assert describe("CASE_NUMBER").locked is False
    assert localized("CASE_NUMBER", "kk")[0] == "Іс нөмірі"
    assert localized("CASE_NUMBER", "en")[0] == "Case number"
    assert localized("CASE_NUMBER", "ru")[0] == "Номер дела"


# detection.v21: US court and government records (English prose rules).
@pytest.mark.parametrize(("text", "organizations", "people"), [
    ("William S. Fish, Jr., Tyler, Cooper & Alcorn, LLP, Hartford, CT, for the debtor.",
     ["Tyler, Cooper & Alcorn, LLP"], ["William S. Fish"]),
    ("v. MILBERG, WEISS, BERSHAD, HYNES & LERACH et al.; Bernard J. Rhodes, Lathrop & Gage, LC, Kansas City",
     ["MILBERG, WEISS, BERSHAD, HYNES & LERACH", "Lathrop & Gage, LC"], []),
    ("Dennis J. Cogan, Cogan Petrone & Associates, Philadelphia, PA, for the defendant.",
     ["Cogan Petrone & Associates"], []),
    ("J. Eric Holloway, Office of the Attorney General, Corrections Litigation Section, Columbus",
     ["Office of the Attorney General", "Corrections Litigation Section"], []),
    ("the United States Court of Appeals for the Federal Circuit and the Board of Directors met",
     ["United States Court of Appeals for the Federal Circuit"], []),
    ("v. IMMIGRATION AND NATURALIZATION SERVICE; the U.S. Attorney’s Office; the Ohio Parole Board",
     ["IMMIGRATION AND NATURALIZATION SERVICE", "U.S. Attorney’s Office", "Ohio Parole Board"], []),
    ("Before RYAN, BOGGS, and COLE, Circuit Judges.", [], ["RYAN", "BOGGS", "COLE"]),
    ("Marvel, Judge:", [], ["Marvel"]),
    ("in which KENNEDY, Circuit Judge, joined", [], ["KENNEDY"]),
    ("see Moncharsh v. Heily & Blase (1992) and People v. Alexander and Franks v. Delaware",
     [], ["Moncharsh", "Franks"]),
])
def test_us_court_records_name_firms_bodies_and_judges(text, organizations, people):
    found = [f for f in Detector(ner_model=None).detect(Segment("court", text), language="en")]
    assert [text[f.start:f.end] for f in found if f.entity_type == "ORGANIZATION"] == organizations
    assert [text[f.start:f.end] for f in found if f.entity_type == "PERSON"] == people


@pytest.mark.parametrize("text", [
    "Research & Development, Terms & Conditions, Sales, Marketing & Support",
    "The Customer Service Department and the Legal Department of the Company reply.",
    "Peter McBride, Kreger & McBride, Chesapeake, VA",
    "Philadelphia, PA and Columbia, S.C. and the Board of Directors",
    "The State of Delaware v. Smith and Commonwealth v. Jones",
    "the Fourth Section held under the Administration of Justice Act that a Swedish company",
    "Great Service, Thanks For The Prompt Service and the Davis Administration; Smith and Others v. Turkey",
])
def test_ordinary_business_words_are_not_court_record_names(text):
    found = Detector(ner_model=None).detect(Segment("court-negative", text), language="en")
    assert not [text[f.start:f.end] for f in found
                if f.entity_type == "ORGANIZATION" or f.rule_id.startswith("prose.person.case")]
