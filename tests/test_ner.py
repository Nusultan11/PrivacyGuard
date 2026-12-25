"""Statistical name/organization recognizer: integrity, fail-closed behaviour, coordinates (E2).

These tests prove behaviour of the pinned model, not recognition quality; quality is
measured only on admitted real data (evaluation/real_data.py, QR-01).
"""

import json
import shutil
import socket
import threading
import time

import pytest
import spacy.cli

from privacyguard import detection_ner
from privacyguard._parser_worker import extract
from privacyguard.detection import DetectionError, Detector
from privacyguard.detection_ner import (
    MODEL_DIR, MODEL_LABELS, MODEL_SCOPE, MODEL_SHA256, MODEL_THRESHOLD,
    PERSON_MODEL_DIR, PERSON_MODEL_LABELS, PERSON_MODEL_SCOPE, PERSON_MODEL_SHA256, PERSON_MODEL_THRESHOLD,
    ORG_MODEL_DIR, ORG_MODEL_LABELS, ORG_MODEL_SCOPE, ORG_MODEL_SHA256, ORG_MODEL_THRESHOLD,
    NerModel, NerModelError, OnnxNerModel, model_digest,
)
from privacyguard.document_ir import DocumentFormat, decode_ir
from privacyguard.ingestion import analyze_document, apply_review
from privacyguard.messages import explain
from privacyguard.policies import Action, Channel, PolicyContext, PolicyEngine, Profile
from privacyguard.segments import Segment

_LOCAL = PolicyContext(channel=Channel.LOCAL, access_granted=True, coverage_complete=True)
NBSP, ZWSP, LSEP = chr(0xA0), chr(0x200B), chr(0x2028)


@pytest.fixture(scope="module")
def detector() -> Detector:
    return Detector()


def _ner(detector, text, language="mixed"):
    segment = Segment("opaque-ner", text)
    return [(segment.read_span(item.start, item.end), item.entity_type)
            for finding in detector.detect(segment, language=language)
            for item in finding.evidence if item.rule_id.startswith("ner.")]


def _forbid_network(monkeypatch, calls):
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("network or download attempted")

    monkeypatch.setattr(spacy.cli, "download", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def test_packaged_models_are_pinned_and_registered(detector):
    assert model_digest(MODEL_DIR) == MODEL_SHA256
    assert model_digest(PERSON_MODEL_DIR) == PERSON_MODEL_SHA256
    assert model_digest(ORG_MODEL_DIR) == ORG_MODEL_SHA256
    assert detector.ner_model_sha256 == f"{PERSON_MODEL_SHA256}+{detection_ner.KK_PERSON_MODEL_SHA256}+{MODEL_SHA256}+{ORG_MODEL_SHA256}"
    report = detector.scan(Segment("opaque-ner", "x"))
    assert {"ner.person.v1", "ner.organization.v1"} <= set(report.rules_run)
    assert {"PERSON", "ORGANIZATION"} <= set(report.categories_scanned)
    for language in ("kk", "ru", "en", "mixed"):
        names = [step.recognizer.name for step in detector._plans[language]]
        assert names.count("ner.person.v1") == 1 and names.count("ner.organization.v1") == 1


def test_each_category_comes_from_its_own_model(detector):
    text = "«ҚазМұнайГаз» ұлттық компаниясы есеп берді. ҚМГ басшылары кездесті."
    names_only = Detector(ner_model=OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels={"PERSON": "PERSON"},
                                                 scope=MODEL_SCOPE, threshold=0.50))
    assert not any(item.rule_id == "ner.organization.v1" for finding in names_only.detect(Segment("opaque-ner", text))
                   for item in finding.evidence)
    evidence = [item.rule_id for finding in detector.detect(Segment("opaque-ner", text)) for item in finding.evidence]
    assert "ner.organization.v1" in evidence
    person, organization = detection_ner.packaged_model()
    assert person.entities == {"PERSON"} and organization.entities == {"ORGANIZATION"}
    with pytest.raises(DetectionError):  # two models may never serve the same category
        Detector(ner_model=(person, OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels={"PERSON": "PERSON"},
                                                 scope=MODEL_SCOPE, threshold=0.50)))


def _copy_model(tmp_path):
    target = tmp_path / "ner-kk"
    shutil.copytree(MODEL_DIR, target)
    return target


def test_altered_model_is_refused_and_blocks_analysis(tmp_path, monkeypatch):
    target = _copy_model(tmp_path)
    weights = target / "labels.json"
    weights.write_bytes(weights.read_bytes() + b" ")
    with pytest.raises(NerModelError) as error:
        OnnxNerModel(target, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD)
    assert str(error.value) == "NER_MODEL_INTEGRITY"
    monkeypatch.setattr(detection_ner, "MODEL_DIR", target)
    monkeypatch.setattr(detection_ner, "_PACKAGED", None)
    with pytest.raises(DetectionError) as error:
        Detector()
    assert error.value.code == "NER_MODEL_UNAVAILABLE"
    payload = json.loads(json.dumps(extract("Ерлан Сапаров".encode(), DocumentFormat.TEXT, [None, None, False])))
    analysis = analyze_document(decode_ir(payload, "doc-ner", 1, DocumentFormat.TEXT), access_granted=True,
                                profile=Profile.FINANCIAL_ANALYSIS)
    assert analysis.action is Action.BLOCK and analysis.reasons == ("NER_MODEL_UNAVAILABLE",)
    message = explain("NER_MODEL_UNAVAILABLE")
    assert "NER" not in message.title + message.detail + message.action
    assert "установщик" in message.action


def test_missing_model_never_downloads(tmp_path, monkeypatch):
    calls: list = []
    _forbid_network(monkeypatch, calls)
    monkeypatch.setattr(detection_ner, "MODEL_DIR", tmp_path / "absent")
    monkeypatch.setattr(detection_ner, "_PACKAGED", None)
    with pytest.raises(DetectionError) as error:
        Detector()
    assert error.value.code == "NER_MODEL_UNAVAILABLE"
    (tmp_path / "empty").mkdir()
    with pytest.raises(NerModelError):
        OnnxNerModel(tmp_path / "empty", MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE)
    assert not calls


def test_extra_file_in_model_directory_is_refused(tmp_path):
    target = _copy_model(tmp_path)
    (target / "extra.bin").write_bytes(b"\0")
    with pytest.raises(NerModelError):
        OnnxNerModel(target, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE)


def test_model_loads_and_runs_offline(monkeypatch):
    calls: list = []
    _forbid_network(monkeypatch, calls)
    detector = Detector(ner_model=OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS,
                                               scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD))
    detector.detect(Segment("opaque-ner", "Келісімшартқа директор Ерлан Сапаров қол қойды."))
    assert not calls


def test_inference_failure_blocks_the_segment(monkeypatch):
    model = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD)
    detector = Detector(ner_model=model)

    def broken(texts):
        raise RuntimeError(texts[0])

    monkeypatch.setattr(model, "predict", broken)
    segment = Segment("opaque-ner", "Нұрлан Әбенов банкте жұмыс істейді.")
    with pytest.raises(DetectionError) as error:
        detector.scan(segment)
    assert error.value.code == "COVERAGE_INCOMPLETE"
    assert "Нұрлан" not in repr(error.value) and error.value.__context__ is None
    decision = PolicyEngine(detector).evaluate(segment, profile=Profile.FINANCIAL_ANALYSIS, context=_LOCAL)
    assert decision.action is Action.BLOCK and decision.reasons == ("COVERAGE_INCOMPLETE",)


def test_missing_artifacts_are_not_a_clean_scan(monkeypatch):
    model = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD)
    detector = Detector(ner_model=model)
    monkeypatch.setattr(model, "artifacts", lambda text: None)
    with pytest.raises(DetectionError):
        detector.scan(Segment("opaque-ner", "Нұрлан Әбенов"))


def test_model_reads_only_text_in_its_qualified_scope(monkeypatch):
    model = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD)
    assert model.scope == detection_ner.MODEL_SCOPE == "kazakh"
    detector = Detector(ner_model=model)
    seen = []
    original = model.artifacts

    def tracking(text):
        seen.append(text)
        return original(text)

    monkeypatch.setattr(model, "artifacts", tracking)
    outside = ("", "   ", "+7 701 000 00 00", "12.05.2024 - 15 000,00", "αβ", "иван петров",
               "Договор подписал директор Ерлан Сапаров.", "Meeting with John Carter.")
    for text in outside:
        report = detector.scan(Segment("opaque-ner", text))
        assert "ner.organization.v1" in report.rules_run
    assert not seen
    for text in ("Айгерім", "ұлы", "Сапаров Ерлан Қайратұлы", "HEAD office Нұр-Сұлтан", "ІІМ"):
        seen.clear()
        detector.scan(Segment("opaque-ner", text))
        assert set(seen) == {text}


def test_model_scope_options_are_checked():
    broad = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope="all")
    assert broad.applies_to("αβ") and not broad.applies_to("12 345")
    with pytest.raises(NerModelError):
        OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope="russian")


def test_routed_model_keeps_each_models_capital_letter_rule(monkeypatch):
    """RoutedNerModel applies each composed model's own `require_upper` flag."""
    from presidio_analyzer.nlp_engine import NlpArtifacts
    from privacyguard.detection_ner import RoutedNerModel, _Entity, packaged_model

    _, organization = packaged_model()
    kazakh, multi = organization._models
    assert isinstance(organization, RoutedNerModel)
    person = organization
    monkeypatch.setattr(kazakh, "require_upper", True)
    text = "аудандық мәслихат шешімі Айгерім Сейітова, хатшы john"
    lower, upper, latin = (0, 8), (25, 41), (49, 53)

    def fake(spans):
        return lambda value: NlpArtifacts(entities=[_Entity("ORGANIZATION", s, e) for s, e in spans], tokens=None,
                                          tokens_indices=[], lemmas=[], nlp_engine=None, language="xx")

    monkeypatch.setattr(kazakh, "artifacts", fake([lower, upper]))
    monkeypatch.setattr(multi, "artifacts", fake([latin]))
    monkeypatch.setattr(multi, "applies_to", lambda value: False)
    assert [(e.start_char, e.end_char) for e in person.artifacts(text).entities] == [upper]
    monkeypatch.setattr(multi, "applies_to", lambda value: True)
    assert [(e.start_char, e.end_char) for e in person.artifacts(text).entities] == [upper, latin]


def test_both_categories_share_one_model_pass(monkeypatch):
    model = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=MODEL_THRESHOLD)
    detector = Detector(ner_model=model)
    calls = []
    original = model.predict

    def counting(texts):
        calls.append(len(texts))
        return original(texts)

    monkeypatch.setattr(model, "predict", counting)
    detector.scan(Segment("opaque-ner", "Айгерім Сейітова Kaspi Bank компаниясында жұмыс істейді."))
    assert len(calls) == 1
    # The next segment is a new text: the cached artifacts are never reused for it.
    detector.scan(Segment("opaque-ner", "Айгерім Сейітова Halyk Bank компаниясында жұмыс істейді."))
    assert len(calls) == 2


def test_rules_only_detector_has_no_model_rules():
    text = "Келісімшартқа директор Ерлан Сапаров қол қойды."
    detector = Detector(ner_model=None)
    assert not [f for f in detector.detect(Segment("opaque-ner", text))
                if any(e.rule_id.startswith("ner.") for e in f.evidence)]
    assert "ner.person.v1" not in detector.scan(Segment("opaque-ner", text)).rules_run


def test_wrong_model_type_is_a_configuration_error():
    with pytest.raises(DetectionError) as error:
        Detector(ner_model="model")
    assert error.value.code == "DETECTION_CONFIG_INVALID"


@pytest.mark.parametrize("text", [
    "Ива" + chr(0x301) + "нов Иван" + ZWSP + " Петрович",
    "Нурлан" + NBSP + "Абенов\tи" + LSEP + "ТОО «Сункар»",
    "\x00\x01\x02 Abenov",
    "А" * 5000,
    "Абенов " * 3000,
    "Meeting with Айгерім Сейітова (Kaspi Bank) – ﻿BOM inside",
])
def test_adverse_input_either_completes_with_exact_coordinates_or_fails_closed(detector, text):
    segment = Segment("opaque-ner", text)
    try:
        findings = detector.detect(segment)
    except DetectionError as error:
        assert error.code in {"COVERAGE_INCOMPLETE", "DETECTION_TIMEOUT"}
        return
    for finding in findings:
        assert 0 <= finding.start < finding.end <= len(text)
        assert segment.read_span(finding.start, finding.end) == text[finding.start:finding.end]
    for value, _ in _ner(detector, text):
        assert value == value.strip() and not value.endswith(ZWSP)


def test_lone_surrogate_never_reaches_the_model():
    with pytest.raises(ValueError):
        Segment("opaque-ner", chr(0xD800) + " Нурлан Абенов")


def test_shared_tokenizer_keeps_per_occurrence_offsets_and_distinct_encoders(monkeypatch):
    person, org = detection_ner.packaged_model()
    name, extra, kk, multi = *person._models, *org._models
    assert name._tokenizer is extra._tokenizer is kk._tokenizer
    assert len({id(m._session) for m in (name, extra, kk, multi)}) == 4
    assert name._executor is extra._executor is kk._executor is multi._executor
    line = "Meeting with Айгерім Сейітова at Halyk Bank"
    texts = [line, "😀\n" + line + "\n" + line, line.replace("with ", "with  ")]
    expected = [name.predict([text])[0] for text in texts]
    rows = []
    run = name._session.run

    def count(outputs, feed):
        rows.extend(map(tuple, feed["input_ids"]))
        return run(outputs, feed)

    monkeypatch.setattr(name._session, "run", count)
    actual = name.predict(texts)
    assert len(rows) == 2  # one normalized line and the emoji
    assert [[m[:3] for m in group] for group in actual] == [[m[:3] for m in group] for group in expected]
    assert any(texts[1][a:b] == "Айгерім Сейітова" for a, b, *_ in actual[1])


@pytest.mark.parametrize("bad", ["nan", "shape"])
def test_invalid_onnx_output_cannot_pass_as_an_empty_scan(detector, monkeypatch, bad):
    import numpy as np

    model = detection_ner.packaged_model()[0]._models[0]
    segment = Segment("failure", "Contact John Carter at the office")

    def invalid(outputs, feed):
        shape = (*feed["input_ids"].shape, len(detection_ner.LABELS))
        return [np.full(shape, np.nan) if bad == "nan" else np.zeros(shape[:2])]

    monkeypatch.setattr(model._session, "run", invalid)
    detector.prefetch([segment])
    try:
        with pytest.raises(DetectionError) as error:
            detector.scan(segment)
        assert error.value.code == "COVERAGE_INCOMPLETE" and error.value.__context__ is None
    finally:
        detector.release()


def test_structured_scope_handles_long_non_matches():
    for text in ("u@" * 100_000, "1" + " " * 180_000 + "Title"):
        assert detection_ner._scope_matches("non_kazakh", text)
    for value in ("u@a@b.c", "  1   KZT ", "https://example.org"):
        assert not detection_ner._scope_matches("non_kazakh", value)


def test_two_person_routes_share_views_only_inside_the_current_part(monkeypatch):
    person, _ = detection_ner.packaged_model()
    lines = ["ӘселСерікқызы", "Әсел Серікқызы"]
    texts = [*lines, "\n".join(lines)]
    expected = [[model.predict([text])[0] for text in texts] for model in person._models]
    original, calls = detection_ner.glue_view, []

    def counted(line):
        calls.append(line)
        return original(line)

    monkeypatch.setattr(detection_ner, "glue_view", counted)
    for _ in range(2):
        calls.clear()
        try:
            detection_ner.prefetch_models((person,), texts)
            for model, predictions in zip(person._models, expected, strict=True):
                for text, spans in zip(texts, predictions, strict=True):
                    future, index = model._local.steps[text]
                    assert [s[:3] for s in future.result()[index]] == [s[:3] for s in spans]
            assert sorted(calls) == sorted(lines)
        finally:
            person.release()


def test_spacy_release_drops_the_last_unbatched_input():
    from types import SimpleNamespace

    model = object.__new__(NerModel)
    model._lock, model._local = threading.Lock(), threading.local()
    model._engine = SimpleNamespace(process_text=lambda *_: object())
    first = model.artifacts("fixture")
    assert model.artifacts("fixture") is first
    model.release()
    assert model._local.last is None
    assert model.artifacts("fixture") is not first


def test_packaged_queue_interleaves_routes_and_reuses_identical_parts(detector, monkeypatch):
    from concurrent.futures import Future

    name, org = detection_ner.packaged_model()
    models = (*name._models, *org._models)
    calls = []
    for model in models:
        def record(texts, *, encodings, current=model):
            calls.append((current, len(texts), encodings))
            future = Future()
            current._local.steps.update((text, (future, i)) for i, text in enumerate(texts))

        monkeypatch.setattr(model, "_submit", record)
    segments = [Segment(str(i), f"Әсел Smith {i}") for i in range(detection_ner.BATCH + 1)]
    try:
        detector.prefetch(segments)
        detector.prefetch(segments)
        assert [m for m, _, _ in calls] == list(models) * 2
        by_tok = {}
        for m, _, cache in calls:
            by_tok.setdefault(id(m._tokenizer), set()).add(id(cache))
        assert all(len(caches) == 1 for caches in by_tok.values())
        assert [count for _, count, _ in calls] == [detection_ner.BATCH] * 4 + [1] * 4
    finally:
        detector.release()


def test_scope_checked_once_per_text_and_category_routing_preserved(monkeypatch):
    model = detection_ner.packaged_model()[1]._models[1]
    calls = []
    original = detection_ner._scope_matches

    def counted(scope, text):
        calls.append(scope)
        return original(scope, text)

    monkeypatch.setattr(detection_ner, "_scope_matches", counted)
    mentions = [(i, i + 3, "ORGANIZATION", 0.95) for i in range(0, 400, 4)]
    assert not model._make(mentions, "ҚРҰ " * 100).entities
    assert len(model._make(mentions, "ABC " * 100).entities) == 100
    assert calls == ["non_kazakh", "non_kazakh"]


def test_long_segment_is_bounded(detector):
    # The document path (`ingestion`) prefetches, so the name and organization models run side by
    # side; Kazakh text has two PERSON passes and one ORGANIZATION pass.
    text = ("Өтініш беруші Нұрлан Әбенов «Қазақтелеком» АҚ-қа шағым түсірді. " * 3500)[:250_000]
    segment = Segment("opaque-ner", text)
    started = time.perf_counter()
    detector.prefetch([segment])
    findings = detector.detect(segment)
    assert time.perf_counter() - started < 60
    assert all(0 <= f.start < f.end <= len(text) for f in findings)


def test_concurrent_scans_match_sequential_results(detector):
    texts = [
        "Нурлан Абенов работает в АО «Казахтелеком».",
        "Meeting with John Carter of Halyk Bank on Monday.",
        "Айгерім Сейітова Астана қаласында тұрады.",
        "Сапаров Е. Қ. «Самұрық-Қазына» АҚ басқармасының мүшесі.",
        "Иван Петров и Мария Сидорова подписали договор с ООО «Ромашка».",
    ] * 10
    expected = [detector.detect(Segment("opaque-ner", text)) for text in texts]
    results: list = [None] * len(texts)

    def run(indexes):
        for index in indexes:
            results[index] = detector.detect(Segment("opaque-ner", texts[index]))

    threads = [threading.Thread(target=run, args=(range(start, len(texts), 4),)) for start in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == expected


def test_model_finding_is_unconfirmed_until_review_and_then_tokenized(detector):
    text = "Келісімшартқа директор Ерлан Сапаров қол қойды."
    payload = json.loads(json.dumps(extract(text.encode(), DocumentFormat.TEXT, [None, None, False])))
    document = decode_ir(payload, "doc-ner", 1, DocumentFormat.TEXT)
    analysis = analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
                                engine=PolicyEngine(detector))
    (path, decision), = analysis.decisions
    span, = [span for span in decision.spans if span.finding.entity_type == "PERSON"]
    assert any(item.rule_id == "ner.person.v1" for item in span.finding.evidence)
    assert span.action is Action.MASK and "MATCH_UNCONFIRMED" in span.reasons
    reviewed = apply_review(analysis)
    assert reviewed.decisions[0][1].action is Action.TOKENIZE
    kept = apply_review(analysis, keep=frozenset({(path, span.finding.start, span.finding.end)}))
    assert kept.decisions[0][1].action is Action.ALLOW


@pytest.mark.parametrize(("text", "values", "entity"), [
    ("Бүгін Ерлан Сапаров мәжіліске келмеді.", ["Ерлан Сапаров"], "PERSON"),             # full name
    ("Айгерім Сейітованың өтініші қаралды.", ["Айгерім Сейітованың"], "PERSON"),       # genitive suffix
    ("Нұрсұлтан Назарбаевтың сөзі.", ["Нұрсұлтан Назарбаевтың"], "PERSON"),
    ("Шартқа Е. Қ. Сапаров қол қойды.", ["Е. Қ. Сапаров"], "PERSON"),                  # initials (with rules)
    ("Иван Петров пен Анна Смирнова Алматыда тұрады.", ["Иван Петров", "Анна Смирнова"], "PERSON"),
    ("Мен John Smith-пен кездестім.", ["John Smith"], "PERSON"),                       # Latin name in Kazakh
    ("«Қазақтелеком» АҚ директоры Бауыржан Омаров", ["«Қазақтелеком» АҚ"], "ORGANIZATION"),  # rules keep legal forms
])
def test_pinned_model_hides_kazakh_names_and_organizations(detector, text, values, entity):
    """Functional regression of the pinned model (E2), not quality evidence."""
    segment = Segment("opaque-ner", text)
    findings = detector.detect(segment)
    for value in values:
        start = text.index(value)
        assert any(f.start <= start and start + len(value) <= f.end and f.entity_type == entity
                   for f in findings), value


def test_pinned_model_leaves_a_place_name_alone(detector):
    findings = detector.detect(Segment("opaque-ner", "Ол Астана қаласында тұрады."))
    assert not [f for f in findings if f.entity_type in {"PERSON", "ORGANIZATION"}]


def test_disjoint_model_scopes_are_checked_per_recognizer(monkeypatch):
    person_model = OnnxNerModel(PERSON_MODEL_DIR, PERSON_MODEL_SHA256, labels={"PERSON": "PERSON"}, scope="all")
    org_model = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels={"ORGANIZATION": "ORGANIZATION"}, scope="kazakh")
    org_calls = []
    original = org_model.artifacts

    def spy(text):
        org_calls.append(text)
        return original(text)

    monkeypatch.setattr(org_model, "artifacts", spy)
    det = Detector(ner_model=(person_model, org_model))
    det.detect(Segment("opaque-ner", "John Smith works at Acme."))
    assert org_calls == []


@pytest.mark.parametrize("extra", [False, True])
def test_person_onnx_model_tamper_missing_and_offline(tmp_path, monkeypatch, extra):
    directory = detection_ner.KK_PERSON_MODEL_DIR if extra else PERSON_MODEL_DIR
    digest = detection_ner.KK_PERSON_MODEL_SHA256 if extra else PERSON_MODEL_SHA256
    scope = MODEL_SCOPE if extra else PERSON_MODEL_SCOPE
    target = tmp_path / "ner-person"
    shutil.copytree(directory, target)
    # Tamper labels.json -> NER_MODEL_INTEGRITY
    (target / "labels.json").write_bytes((target / "labels.json").read_bytes() + b" ")
    with pytest.raises(NerModelError) as error:
        OnnxNerModel(target, digest, labels=PERSON_MODEL_LABELS,
                     scope=scope, threshold=PERSON_MODEL_THRESHOLD)
    assert str(error.value) == "NER_MODEL_INTEGRITY"
    # Missing directory never downloads
    calls: list = []
    _forbid_network(monkeypatch, calls)
    monkeypatch.setattr(detection_ner, "KK_PERSON_MODEL_DIR" if extra else "PERSON_MODEL_DIR", tmp_path / "absent-person")
    monkeypatch.setattr(detection_ner, "_PACKAGED", None)
    with pytest.raises(DetectionError) as det_err:
        Detector()
    assert det_err.value.code == "NER_MODEL_UNAVAILABLE"
    # Offline loading and inference of the genuine model makes zero network calls
    model = OnnxNerModel(directory, digest, labels=PERSON_MODEL_LABELS,
                         scope=scope, threshold=PERSON_MODEL_THRESHOLD)
    det = Detector(ner_model=model)
    assert det.detect(Segment("opaque-ner", "Айгерім Сейітова" if extra else "Вчера Иван Петров встретился с Марией Сидоровой."))
    assert not calls


@pytest.mark.parametrize(("text", "expected"), [
    ("Вчера Иван Петров и Мария Сидорова обсудили условия договора.", ["Иван Петров", "Мария Сидорова"]),
    ("Yesterday John Carter met Sarah Mitchell to review the contract.", ["John Carter", "Sarah Mitchell"]),
])
def test_packaged_person_model_finds_russian_and_english_names(detector, text, expected):
    """Functional regression of the pinned ner-person model (E2), not quality evidence."""
    findings = detector.detect(Segment("opaque-ner", text))
    for name in expected:
        start = text.index(name)
        assert any(
            f.start <= start and start + len(name) <= f.end
            and f.entity_type == "PERSON"
            and any(e.rule_id == "ner.person.v1" for e in f.evidence)
            for f in findings
        ), name
    # Sentences with only personal names trigger no spurious organization findings.
    assert not any(
        e.rule_id == "ner.organization.v1" for f in findings for e in f.evidence
    )


@pytest.mark.parametrize(("text", "expected"), [
    ("Бұйрыққа Асқар Жұмабекұлы Серікбаев қол қойды.", ["Асқар Жұмабекұлы Серікбаев"]),
    ("Келісімшартты директорСерік Ахметов бекітті.", ["Серік Ахметов"]),
    ("Договор подписали Айгерим Сапарова и John Carter.", ["Айгерим Сапарова", "John Carter"]),
])
def test_packaged_person_model_finds_kazakh_glued_and_mixed_names(detector, text, expected):
    """detection.v18: one trilingual PERSON model on Kazakh, glued and mixed text (E2, not quality evidence)."""
    findings = detector.detect(Segment("opaque-ner", text))
    for name in expected:
        start = text.index(name)
        assert any(f.start <= start and start + len(name) <= f.end and f.entity_type == "PERSON"
                   and any(e.rule_id == "ner.person.v1" for e in f.evidence) for f in findings), name


def test_kazakh_model_no_longer_routes_person():
    """The original ner-kk remains ORGANIZATION-only. A separate encoder adds PERSON."""
    person, organization = detection_ner.packaged_model()
    assert person.entities == frozenset({"PERSON"}) and len(person._models) == 2
    assert person._models[0].sha256 == PERSON_MODEL_SHA256 and person._models[0].scope == "all"
    extra = person._models[1]
    assert extra.sha256 == detection_ner.KK_PERSON_MODEL_SHA256
    assert extra.applies_to("😀 Айгерім Сейітова") and not extra.applies_to("John Carter")
    assert not extra.applies_to("Иван Петров")
    assert MODEL_LABELS == {"ORGANIZATION": "ORGANIZATION"}
    assert {m.sha256 for m in organization._models} == {MODEL_SHA256, ORG_MODEL_SHA256}


@pytest.mark.parametrize(("text", "expected"), [
    ("Сотрудники Сбербанка и Министерства финансов провели совещание в Москве.", ["Сбербанка", "Министерства финансов"]),
    ("Microsoft and Goldman Sachs announced a new compliance agreement.", ["Microsoft", "Goldman Sachs"]),
])
def test_packaged_org_model_finds_russian_and_english_organizations(detector, text, expected):
    """Functional regression of the pinned ner-org model (E2), not quality evidence."""
    findings = detector.detect(Segment("opaque-ner", text))
    for org in expected:
        start = text.index(org)
        assert any(
            f.start <= start and start + len(org) <= f.end
            and f.entity_type == "ORGANIZATION"
            and any(e.rule_id == "ner.organization.v1" for e in f.evidence)
            for f in findings
        ), org


def test_org_onnx_model_tamper_missing_and_offline(tmp_path, monkeypatch):
    calls: list = []
    _forbid_network(monkeypatch, calls)
    target = tmp_path / "ner-org"
    shutil.copytree(ORG_MODEL_DIR, target)
    (target / "labels.json").write_bytes((target / "labels.json").read_bytes() + b" ")
    with pytest.raises(NerModelError) as err:
        OnnxNerModel(target, ORG_MODEL_SHA256, labels=ORG_MODEL_LABELS,
                     scope=ORG_MODEL_SCOPE, threshold=ORG_MODEL_THRESHOLD)
    assert str(err.value) == "NER_MODEL_INTEGRITY"
    monkeypatch.setattr(detection_ner, "ORG_MODEL_DIR", tmp_path / "absent-org")
    monkeypatch.setattr(detection_ner, "_PACKAGED", None)
    with pytest.raises(DetectionError) as det_err:
        Detector()
    assert det_err.value.code == "NER_MODEL_UNAVAILABLE"
    assert not calls


def test_non_kazakh_scope_skips_structured_non_name_cells():
    from privacyguard.detection_ner import _scope_matches

    for skipped in ("user0@example.kz", "https://example.com/a", "1000 KZT", "250.50 USD", "12.5 kg", "500 руб."):
        assert not _scope_matches("non_kazakh", skipped), skipped
    for kept in ("1. John Carter", "2. Anna Smith", "Иван Петров", "John Carter", "@JohnSmith", "Иванов И.И.",
                 "Ответственный: Иванов", "Сапарова_Айгерим", "Contact user@example.kz or Jane Doe"):
        assert _scope_matches("non_kazakh", kept), kept


@pytest.mark.parametrize("structured", [True, False])
def test_structured_elements_drop_model_names_on_one_word_lines(detector, structured):
    # On one word the multilingual model marked «Итого» 0.94, «Сальдо» 0.96 and "Max" 0.96 as names,
    # as confidently as «Иванов» 0.95 (Excel defined name «Итого», v5 run). In table structure such
    # structure words are dropped; running text keeps them (one-word signatures such as "John" are
    # names). A capitalised one-word surname in a cell is a name and stays (detection.v11).
    text = "\n".join(("Ответственный: Иванов", "Итого", "Сальдо", "Менеджер Айгерим Сапарова, телефон +7 701 555 01 19"))
    names = [text[f.start:f.end] for f in detector.detect(Segment("opaque-ner", text), structured=structured)
             if f.entity_type == "PERSON"]
    assert names[0] == "Иванов" and "Айгерим Сапарова" in names  # No comma inside the label.
    # In table structure a structure word is never a name; detection.v18's name model also leaves
    # «Итого» alone in running text, so only the structured case is a requirement.
    if structured:
        assert "Итого" not in names
    for single in ("Итого", "ИТОГО", "Сальдо", "Max"):
        found = detector.detect(Segment("opaque-ner", single), structured=True)
        assert not any(e.rule_id == "ner.person.v1" for f in found for e in f.evidence), single
    found = detector.detect(Segment("opaque-ner", "Иванов"), structured=True)
    assert any(e.rule_id == "ner.person.v1" for f in found for e in f.evidence)


def test_one_word_line_counts_identifier_parts_as_words():
    from privacyguard.detection_ner import one_word_line

    for single in ("Итого", "Итого;", "- Итого", "2. Сальдо", "Max", "Пеня 5%", "ИТОГО"):
        assert one_word_line(single, 0, len(single)), single
    for context in ("Сапарова_Айгерим", "SaparovaAigerim", "ИтогоНДС", "Иванов И.И.", "Ответственный: Иванов"):
        assert not one_word_line(context, 0, len(context)), context
    text = "\n".join(("Ответственный: Иванов", "Итого"))
    assert one_word_line(text, 22, 27) and not one_word_line(text, 15, 21)







def test_unglue_view_inserts_blanks_only_at_glued_places_and_maps_back():
    from privacyguard.detection_ner import glue_view, view_offsets

    text = "директорыВ.И. Тараскин2017 жылғы, РеспубликасыныңПрезиденті Н. НазарбаевҚазақстан"
    view, origin = glue_view(text)
    assert view == "директоры В.И. Тараскин 2017 жылғы, Республикасының Президенті Н. Назарбаев Қазақстан"
    assert len(origin) == len(view)
    assert all(view[i] == text[origin[i]] for i in range(len(view)) if not (view[i] == " " and text[origin[i]] != " "))
    start = view.index("В.И. Тараскин")
    assert text[slice(*view_offsets(origin, start, start + len("В.И. Тараскин")))] == "В.И. Тараскин"
    start = view.index("Н. Назарбаев")
    assert text[slice(*view_offsets(origin, start, start + len("Н. Назарбаев")))] == "Н. Назарбаев"
    for unchanged in ("McDonald DiCaprio MacArthur iPhone", "A.B. Smith", "обычный текст", "2017 жыл"):
        assert glue_view(unchanged) == (unchanged, None)
    assert glue_view("SaparovaAigerim")[0] == "Saparova Aigerim"
    assert glue_view("2017Қазақстан")[0] == "2017 Қазақстан"


def test_unknown_input_view_is_refused(tmp_path):
    import shutil

    from privacyguard.detection_ner import PERSON_MODEL_DIR, NerModelError, OnnxNerModel, model_digest

    target = tmp_path / "model"
    shutil.copytree(PERSON_MODEL_DIR, target)
    config = json.loads((target / "labels.json").read_text(encoding="utf-8"))
    (target / "labels.json").write_text(json.dumps({**config, "view": "lowercase"}), encoding="utf-8")
    with pytest.raises(NerModelError):
        OnnxNerModel(target, model_digest(target), labels={"PERSON": "PERSON"}, scope="all")
    (target / "labels.json").write_text(json.dumps({**config, "view": "unglue-v1"}), encoding="utf-8")
    model = OnnxNerModel(target, model_digest(target), labels={"PERSON": "PERSON"}, scope="all")
    glued = "Приказ подписал директорИван Петров вчера."
    assert "Иван Петров" in [glued[s:e] for s, e, *_ in model.predict([glued])[0]]


def test_kazakh_organization_findings_drop_dates_formulas_positions_and_generic_words(monkeypatch):
    """detection.v33: a model ORGANIZATION never keeps a trailing date or operative formula, the title
    of an official, a person position (akim, minister, president) or a lone generic word."""
    from presidio_analyzer.nlp_engine import NlpArtifacts
    from privacyguard.detection_ner import _Entity, packaged_model

    person, organization = packaged_model()
    kazakh, multi = organization._models
    cases = [
        ("Жаңақорған ауданы әкімдігінің 2016 жылғы қаулысы күшін жойды.", "Жаңақорған ауданы әкімдігінің 2016 жылғы",
         "Жаңақорған ауданы әкімдігінің"),
        ("ШЕШТІ:Маңғыстау аудандық мәслихатының шешімі қабылданды.", "ШЕШТІ:Маңғыстау аудандық мәслихатының",
         "Маңғыстау аудандық мәслихатының"),
        ("Ақтау қалалық мәслихатының төрағасы қол қойды.", "Ақтау қалалық мәслихатының төрағасы",
         "Ақтау қалалық мәслихатының"),
        ("Бақылау Денсаулық сақтау вице-министріне жүктелсін.", "Денсаулық сақтау вице", None),
        ("Бақылау Семей қаласы әкімінің орынбасарына жүктелсін.", "Семей қаласы әкімінің", None),
        ("Алакөл ауданы әкімі аппаратының басшысы келді.", "Алакөл ауданы әкімі", "Алакөл ауданы әкімі аппаратының"),
        ("Сөз сөйлеген Ұйым өкілі мақұлдады.", "Ұйым", None),
        ("Келісім Агенттікпен жасалды.", "Агенттікпен", None),
        ("Келісім Үкіметпен жасалды.", "Үкіметпен", "Үкіметпен"),  # KazNERD: the Government is an organization
        ("Сессиясы XХХХII сессиясында шешті.", "XХХХII", None),
        ("Бұл туралы Хабар арнасы хабарлады.", "Хабар", "Хабар"),
        ("Осы актілерінің күші жойылды.", "актілерінің", None),
        ("Осы аудандық мәслихат шешті.", "аудандық мәслихат", None),
        ("Мәслихаттың Регламентін бекіту.", "Регламентін", None),
        ("Қала бойынша 41-інші мектепте өтті.", "41-інші мектепте", "41-інші мектепте"),
        ("The MCI board approved the merger.", "MCI", "MCI"),  # Kazakh hygiene never touches other text
        ("Решение принял Банк в 2020 году.", "Банк", "Банк"),
    ]
    for text, predicted, expected in cases:
        start = text.index(predicted)
        monkeypatch.setattr(kazakh, "artifacts", lambda value, s=start, e=start + len(predicted): NlpArtifacts(
            entities=[_Entity("ORGANIZATION", s, e)], tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None,
            language="xx"))
        monkeypatch.setattr(multi, "applies_to", lambda value: False)
        monkeypatch.setattr(kazakh, "applies_to", lambda value: True)  # route every case to the mocked model
        detector = Detector(ner_model=(person, organization))
        found = [text[f.start:f.end] for f in detector.detect(Segment("opaque-org", text))
                 if f.entity_type == "ORGANIZATION" and any(e.rule_id == "ner.organization.v1" for e in f.evidence)]
        assert found == ([expected] if expected else []), (text, found)


def test_kazakh_organization_findings_reach_the_whole_compound_name(monkeypatch):
    """detection.v34: a model ORGANIZATION stopped at a quoted name, at the first organization of a
    chain or after the country runs to the organization's type word; a lone place, a sentence end, a
    person's position or a non-organization word stops the extension."""
    from presidio_analyzer.nlp_engine import NlpArtifacts
    from privacyguard.detection_ner import _Entity, packaged_model

    person, organization = packaged_model()
    kazakh, multi = organization._models
    cases = [
        ("Жиынды «ӘДІЛЕТ» партиясының өкілдері өткізді.", "«ӘДІЛЕТ»", "«ӘДІЛЕТ» партиясының"),
        ("Жиынды «ӘДІЛЕТ» партиясының өкілдері өткізді.", "ӘДІЛЕТ", "«ӘДІЛЕТ» партиясының"),
        ('Ауданның "Жер қатынастары бөлімі" мемлекеттік мекемесі өзгеріс енгізсін.', '"Жер қатынастары бөлімі"',
         '"Жер қатынастары бөлімі" мемлекеттік мекемесі'),
        ("Холдингке «BI-Жұлдызай» қайырымдылық қоры кіреді.", "«BI-Жұлдызай»", "«BI-Жұлдызай» қайырымдылық қоры"),
        ("Бұйрықты Қазақстан Республикасының Бәсекелестікті қорғау және дамыту агенттігі бекітті.",
         "Бәсекелестікті қорғау және дамыту агенттігі",
         "Қазақстан Республикасының Бәсекелестікті қорғау және дамыту агенттігі"),
        ("мәліметті Қаржы министрлігінің Заң департаментіне ұсынсын.", "Қаржы министрлігінің",
         "Қаржы министрлігінің Заң департаментіне"),
        ("Біржан сал ауданы әкімдігі жанындағы жер учаскелерін беру жөніндегі комиссияның шешімі.",
         "Біржан сал ауданы әкімдігі",
         "Біржан сал ауданы әкімдігі жанындағы жер учаскелерін беру жөніндегі комиссияның"),
        # stops: a project, a lower-case sentence, a person's position, a sentence end, no type word
        ("«Қарызсыз қоғам» жобасын іске асырды.", "«Қарызсыз қоғам»", "«Қарызсыз қоғам»"),
        ("«Береке» ЖШС. Мекемесі жабылды.", "«Береке» ЖШС", "«Береке» ЖШС"),
        ("Ақтау қалалық мәслихатының төрағасы қол қойды.", "Ақтау қалалық мәслихатының", "Ақтау қалалық мәслихатының"),
        ("Бұл туралы Хабар арнасы хабарлады.", "Хабар", "Хабар"),
        ("«Самұрық» бүгін жиналды және банк туралы айтты.", "«Самұрық»", "«Самұрық»"),
        ("The «ALFA» party met.", "«ALFA»", "«ALFA»"),  # Kazakh boundaries never touch other text
        # a state named alone is a country, not an organization; a heading line holding only the
        # state opens a multi-line institution name and stays
        ("Бұл Қазақстан Республикасының заңнамасына сәйкес жүзеге асырылады.", "Қазақстан Республикасының", None),
        ("Тауарлар Қазақстанға жеткізілді және тіркелді.", "Қазақстанға", None),
        ("Қазақстан Республикасының", "Қазақстан Республикасының", "Қазақстан Республикасының"),
        ("Қазақстан Республикасының Ұлттық Банкі хабарлады.", "Қазақстан Республикасының Ұлттық Банкі",
         "Қазақстан Республикасының Ұлттық Банкі"),
        # the first words of a minister's title, an information system and a database are not organizations
        ("Бұйрық Қазақстан Республикасы Экология, геология және табиғи ресурстар министрінің бұйрығы.",
         "Қазақстан Республикасы Экология", None),
        ("Бақылау Ақпарат және қоғамдық даму вице-министріне жүктелсін.", "Ақпарат және қоғамдық даму", None),
        ('Шешім "Әділет" ақпараттық-құқықтық жүйесінде жарияланды.', '"Әділет"', None),
        ("Актілердің Эталондық бақылау банкінде жарияланды.", "Эталондық бақылау банкінде", None),
        ("кеңесте Қаржы министрлігі мен Ұлттық Банк министрінің өкілі болды.", "Қаржы министрлігі", "Қаржы министрлігі"),
        ('«Әділет» газетінде жарияланды.', "«Әділет»", "«Әділет» газетінде"),
    ]
    for text, predicted, expected in cases:
        start = text.index(predicted)
        monkeypatch.setattr(kazakh, "artifacts", lambda value, s=start, e=start + len(predicted): NlpArtifacts(
            entities=[_Entity("ORGANIZATION", s, e)], tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None,
            language="xx"))
        monkeypatch.setattr(multi, "applies_to", lambda value: False)
        monkeypatch.setattr(kazakh, "applies_to", lambda value: True)
        detector = Detector(ner_model=(person, organization))
        found = [text[f.start:f.end] for f in detector.detect(Segment("opaque-org", text))
                 if f.entity_type == "ORGANIZATION" and any(e.rule_id == "ner.organization.v1" for e in f.evidence)]
        assert found == ([expected] if expected else []), (text, found)


def test_kazakh_boundary_survives_adverse_text():
    from privacyguard.detection import _kk_org_boundary

    for text in ("«" * 500, "»" + " партия" * 300, "Қазақстан " * 50, "", "қор", "«А» " + "мемлекеттік " * 200 + "қоры"):
        for start, end in ((0, min(1, len(text))), (0, len(text))):
            s, e = _kk_org_boundary(text, start, end)
            assert 0 <= s <= start <= end <= e <= len(text)


def test_ambiguous_neural_organizations_keep_source_offsets(monkeypatch):
    """E2 only. A name resembling a role, noun or market code must survive resolution."""
    from presidio_analyzer.nlp_engine import NlpArtifacts
    from privacyguard.detection_ner import _Entity, packaged_model

    _, org = packaged_model()
    _, multi = org._models
    detector = Detector(ner_model=org)
    for name in ("Bank", "Seller", "Company", "Судак", "Банкир", "Фонд", "Партия", "IPO",
                 "ACME_CORP", "MFRFb28", "PROJEKT20261", "US0378331005", "CNYKZT_TOD"):
        text = f'Partners include «{name}» and others.'
        start = text.index(name)
        end = start + len(name)
        monkeypatch.setattr(multi, "artifacts", lambda value, s=start, e=end: NlpArtifacts(
            entities=[_Entity("ORGANIZATION", s, e)], tokens=None, tokens_indices=[], lemmas=[],
            nlp_engine=None, language="xx"))
        assert (name, "ORGANIZATION") in _ner(detector, text)
