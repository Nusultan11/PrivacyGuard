"""AI-assisted annotation workflow and AI-verified corpus admission (QUALITY.md QR-15).

Fixtures are synthetic sentences (E2); they test offsets, voting, adjudication, admission and
evaluation gates, never recognition quality.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

import ai_annotation as ai
import annotate_run
import annotation
import provenance
import real_data
import teacher_ft

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("stage,profile", [("en-legal", "kazakh-gpu"), ("legal-person-v2", "english-gpu")])
def test_legal_job_rejects_wrong_profile_before_inventory(monkeypatch, tmp_path, capsys, stage, profile):
    import person_kk_annotate_job

    target = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["driver", "--stage", stage, "--profile", profile,
                                     "--out", str(target), "--inventory-only"])
    with pytest.raises(SystemExit) as error:
        person_kk_annotate_job.main()
    assert error.value.code == 2
    assert "requires --profile" in capsys.readouterr().err
    assert not target.exists()

LINE = "Назначить Петрова Олега Ивановича директором ООО «Звезда» (далее - Общество)."
DOCUMENT = {"segments": [LINE, "Подписал: О.И. Петров", "Петрова О.И. уведомить; ООО «Звезда» уведомить."]}


def test_entities_map_to_exact_word_bounded_offsets_and_wrong_lines_are_corrected():
    counts = Counter()
    found = ai.map_entities(DOCUMENT, [0, 1, 2], [
        (0, "Петрова Олега Ивановича", "PERSON"), (0, 'ООО "Звезда"', "ORGANIZATION"),
        (2, "О.И. Петров", "PERSON"), (0, "Нет такого", "PERSON"), (0, "етров", "PERSON")], counts)
    surfaces = {(DOCUMENT["segments"][i][s:e], label) for i, s, e, label in found}
    assert surfaces == {("Петрова Олега Ивановича", "PERSON"), ("ООО «Звезда»", "ORGANIZATION"),
                        ("О.И. Петров", "PERSON")}
    assert counts == {"line_corrected": 1, "unmapped": 2}


def test_boundaries_are_trimmed_and_quotes_balanced():
    assert ai.trim("ООО «Звезда» и", 0, 11) == (0, 12)
    assert ai.trim("Петров О.И., ", 0, 13) == (0, 11)
    assert ai.trim("«Звезда», ", 1, 8) == (1, 7)
    assert ai.trim(" , ", 0, 3) == (3, 3) or ai.trim(" , ", 0, 3)[0] == ai.trim(" , ", 0, 3)[1]


def test_majority_accepts_two_of_three_and_leaves_flat_clusters_for_adjudication():
    person, short, org = (0, 10, 33, "PERSON"), (0, 10, 17, "PERSON"), (0, 45, 57, "ORGANIZATION")
    accepted, clusters = ai.vote({"a": {person, org}, "b": {short, org}, "c": {person}})
    assert accepted == {person, org} and clusters == []
    accepted, clusters = ai.vote({"a": {short}, "b": {(0, 10, 33, "ORGANIZATION")}, "c": set()})
    assert accepted == set() and clusters == [[short, (0, 10, 33, "ORGANIZATION")]]
    assert ai.cluster_region(clusters[0]) == (0, 10, 33)


def test_adjudication_keeps_only_entities_in_the_region_and_away_from_accepted_spans():
    taken = {(0, 45, 57, "ORGANIZATION")}
    result = ai.resolve(DOCUMENT, (0, 10, 33), [(None, "Петрова Олега Ивановича", "PERSON"),
                                               (None, "ООО «Звезда»", "ORGANIZATION"),
                                               (None, "Общество", "ORGANIZATION")], taken)
    assert result == {(0, 10, 33, "PERSON")}


def test_unlabeled_repetitions_become_candidates():
    accepted = {(0, 45, 57, "ORGANIZATION")}
    repeats = ai.unlabeled_repeats(DOCUMENT, accepted)
    assert [(DOCUMENT["segments"][c[0][0]][c[0][1]:c[0][2]], c[0][3]) for c in repeats] == [
        ("ООО «Звезда»", "ORGANIZATION")]


def test_responses_are_parsed_after_reasoning_and_validated():
    text = 'analysis {"entities": "no"} assistantfinal{"entities": [{"line": 1, "text": "X", "type": "PERSON"}, ' \
           '{"line": 2, "text": "Y", "type": "LOCATION"}]}'
    assert ai.entities(ai.response_json(text, "entities"), True) is None
    valid = 'analysis {"entities": "no"} assistantfinal{"entities": [{"line": 1, "text": "X", "type": "PERSON"}]}'
    assert ai.entities(ai.response_json(valid, "entities"), True) == [(1, "X", "PERSON")]
    assert ai.response_json("no json", "entities") is None
    assert ai.entities({"entities": [{"text": "X", "type": "PERSON"}]}, True) is None
    assert ai.groups({"groups": [[1, 3], [2]]}, 3) == [[1, 3], [2]]
    for broken in ({"groups": [[1]]}, {"groups": [[1, 1], [2]]}, {"groups": [[0, 1]]}, {"groups": [[1], [1, 2]]}):
        assert ai.groups(broken, 2) is None


def test_scores_and_agreement_count_exact_and_overlap_matches():
    gold = {(0, 0, 5, "PERSON"), (0, 10, 20, "ORGANIZATION")}
    predicted = {(0, 0, 5, "PERSON"), (0, 12, 20, "ORGANIZATION"), (1, 0, 3, "PERSON")}
    result = ai.score(gold, predicted)
    assert result["PERSON"]["exact"]["precision"] == 0.5 and result["PERSON"]["exact"]["recall"] == 1.0
    assert result["ORGANIZATION"]["exact"]["recall"] == 0.0 and result["ORGANIZATION"]["overlap"]["recall"] == 1.0
    assert ai.agreement(gold, predicted)["ORGANIZATION"] == {
        "first": 1, "second": 1, "exact_agreement": 0, "exact_f1": 0.0, "overlap_f1": 1.0}


def test_gold_samples_become_segment_documents_and_crossing_mentions_are_counted():
    samples = [("Анна Ли\nООО «А»", [(0, 7, "PER"), (8, 15, "ORG"), (5, 10, "PER")]), ("x", None)]
    documents, crossing = ai.gold_documents("fixture", samples, {"PER": "PERSON", "ORG": "ORGANIZATION"})
    assert crossing == 1 and len(documents) == 1
    assert documents[0]["gold"] == [(0, 0, 7, "PERSON"), (1, 0, 7, "ORGANIZATION")]


def test_chunks_cover_every_non_empty_segment_once():
    document = {"segments": ["a" * 2000, "", "b" * 2000, "c" * 10, "d" * 4000]}
    parts = list(ai.chunks(document))
    assert parts == [[0], [2, 3], [4]]
    assert sorted(i for part in parts for i in part) == [0, 2, 3, 4]


def _row():
    return {"document_id": "fixture-1", "source_group": "series-1", "source_record": "original-1",
            "source_sha256": annotation.digest(b"fixture"), "domain": "fixture", "language": "ru",
            "segments": list(DOCUMENT["segments"])}


def test_ai_release_requires_person_links_and_validates_offsets():
    mentions = {(0, 10, 33, "PERSON"), (1, 10, 21, "PERSON"), (0, 45, 57, "ORGANIZATION")}
    line = ai.release_line(_row(), mentions, {(0, 10, 33): 1, (1, 10, 21): 1}, annotation.AI_FORMAT)
    [doc] = annotation.release_rows(annotation.encode(line), annotation.AI_FORMAT)
    assert [m[3:] for m in doc.mentions] == [("PERSON", 1), ("ORGANIZATION", None), ("PERSON", 1)]
    unlinked = ai.release_line(_row(), mentions, {}, annotation.AI_FORMAT)
    with pytest.raises(annotation.AnnotationError, match="INVALID_ENTITY_LINK"):
        list(annotation.release_rows(annotation.encode(unlinked), annotation.AI_FORMAT))
    shifted = {**line, "mentions": [[0, 9, 33, "PERSON", 1]]}
    with pytest.raises(annotation.AnnotationError, match="INVALID_BOUNDARY"):
        list(annotation.release_rows(annotation.encode(shifted), annotation.AI_FORMAT))


def test_ai_release_supports_location_contrast_category_and_admission():
    doc_row = {**_row(), "segments": ["Директор ООО «Звезда» Петров прибыл в Москву."]}
    mentions = {(0, 9, 21, "ORGANIZATION"), (0, 22, 28, "PERSON"), (0, 38, 44, "LOCATION")}
    line = ai.release_line(doc_row, mentions, {(0, 22, 28): 1}, annotation.AI_FORMAT)
    assert line["categories"] == ["LOCATION", "ORGANIZATION", "PERSON"]
    [doc] = annotation.release_rows(annotation.encode(line), annotation.AI_FORMAT)
    assert [m[3:] for m in doc.mentions] == [("ORGANIZATION", None), ("PERSON", 1), ("LOCATION", None)]
    # LOCATION must not carry an entity link and cannot be the sole declared category.
    bad_link = {**line, "mentions": [[0, 38, 44, "LOCATION", 1]]}
    with pytest.raises(annotation.AnnotationError, match="INVALID_ENTITY_LINK"):
        list(annotation.release_rows(annotation.encode(bad_link), annotation.AI_FORMAT))
    loc_only = {**line, "categories": ["LOCATION"], "mentions": [[0, 38, 44, "LOCATION", None]]}
    with pytest.raises(annotation.AnnotationError, match="INVALID_CATEGORIES"):
        list(annotation.release_rows(annotation.encode(loc_only), annotation.AI_FORMAT))
    # Admission accepts auxiliary_labels={"LOCATION": "LOCATION"} on ai_documents_v1 and rejects others.
    real_data.check_admission(_ai_item(role="training", deployable_training=True,
                                       auxiliary_labels={"LOCATION": "LOCATION"}))
    with pytest.raises(SystemExit, match="incomplete"):
        real_data.check_admission(_ai_item(role="training", deployable_training=True,
                                           auxiliary_labels={"MISC": "MISC"}))


def _ai_item(**overrides):
    return {"id": "fixture-ai", "format": annotation.AI_FORMAT,
            "labels": {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
            "role": "reference", "language": "ru", "domain": "fixture", "sha256": "0" * 64, "real": True,
            "licence": "fixture", "provenance": "fixture", "licence_url": "https://example.org/terms",
            "content_licence_url": "https://example.org/text", "rights_review_url": "https://example.org/review",
            "public_redistribution": True, "teacher_models": ["qwen3-32b"],
            "private_release": {"storage": "datasets/processed/fixture/release.jsonl"},
            "annotation": {"method": "QR-15 workflow", "coverage": "complete", "human_verified": False,
                           "ai_verified": True, "quality_report": "docs/quality/fixture.json"}, **overrides}


def test_ai_verified_releases_are_admitted_for_training_development_evaluation_and_reference():
    real_data.check_admission(_ai_item())
    real_data.check_admission(_ai_item(role="training", deployable_training=False))
    for role in ("development", "held_out", "reported_before"):
        real_data.check_admission(_ai_item(role=role))
    labels = _ai_item()["annotation"]
    for change in ({"teacher_models": []}, {"format": annotation.FORMAT},
                   {"annotation": {**labels, "quality_report": None}},
                   {"annotation": {**labels, "coverage": "partial"}},
                   {"annotation": {**labels, "ai_verified": False}},
                   {"annotation": {**labels, "ai_verified": "yes"}}):
        with pytest.raises(SystemExit, match="unsuitable"):
            real_data.check_admission(_ai_item(**change))
    for location in ({"storage": "../escape"}, {"storage": "/abs/path"}, {"storage": "a/b", "extra": "c/d"}, None):
        with pytest.raises(SystemExit, match="incomplete"):
            real_data.check_admission(_ai_item(private_release=location))
    with pytest.raises(SystemExit, match="incomplete"):  # a public URL and a private location are exclusive
        real_data.check_admission(_ai_item(url="https://example.org/release.jsonl"))


def test_ai_verified_scoring_is_e1_ai_and_supports_local_evaluation(monkeypatch, tmp_path):
    item = _ai_item()
    data = annotation.encode(ai.release_line(_row(), {(0, 10, 33, "PERSON")}, {(0, 10, 33): 1}, annotation.AI_FORMAT))
    monkeypatch.setattr(real_data, "fetch", lambda *args, **kwargs: data)
    detector = real_data.Detector(ner_model=None)
    result = real_data.evaluate({**item, "sha256": annotation.digest(data)}, data, detector, set())
    assert result["evidence"].startswith("E1-AI") and result["part"] == "reference"
    assert result["unit"] == "document" and result["metrics"]["PERSON"]["gold"] == 1
    held = real_data.evaluate({**item, "role": "held_out", "sha256": annotation.digest(data)}, data, detector, set())
    assert held["evidence"].startswith("E1-AI") and held["part"] == "held_out"
    assert real_data.test_parts(item) == [] and "reference" in real_data.PROTECTED_ROLES


def test_private_release_is_read_from_the_runtime_folder_and_pinned(monkeypatch, tmp_path):
    data = b'{"x": 1}\n'
    item = _ai_item(sha256=annotation.digest(data))
    folder = tmp_path / "datasets" / "processed" / "fixture"
    folder.mkdir(parents=True)
    (folder / "release.jsonl").write_bytes(data)
    monkeypatch.setenv("PRIVACYGUARD_PRIVATE_RELEASES", str(tmp_path))
    assert real_data.fetch(item, None) == data
    (folder / "release.jsonl").write_bytes(b"changed\n")
    with pytest.raises(SystemExit, match="checksum"):
        real_data.fetch(item, None)
    monkeypatch.delenv("PRIVACYGUARD_PRIVATE_RELEASES")
    with pytest.raises(SystemExit, match="private release"):
        real_data.fetch(item, None)


def test_annotation_models_are_registered_pinned_and_gate_deployable_teaching():
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    entries = models["annotation_models"]
    assert {entry["id"] for entry in entries} >= {"gpt-oss-120b", "qwen3-32b", "qwen3-235b-a22b-instruct-2507-fp8"}
    for entry in entries:
        runtime = entry["runtime"]
        if runtime.get("backend") == "local_teacher":
            # A local fine-tune is pinned by its directory digest and names its pinned public base.
            assert len(entry["revision"]) == 64 and len(entry["base"]["revision"]) == 40
            assert any(artifact["digest"] == entry["revision"] for artifact in entry["artifacts"])
        else:
            assert len(entry["revision"]) == 40
        assert entry["licence_url"].startswith("https://huggingface.co/")
        assert type(entry["deployable_teacher"]) is bool
        assert set(runtime["profiles"]) <= set(annotate_run.ROLES) | {teacher_ft.PROFILE} and all(profile in runtime for profile in runtime["profiles"])
    record = {"schema": provenance.SCHEMA, "stage": "train", "corpus": {
        "purpose": "deployment", "datasets": [{"id": "fixture-ai", "sha256": "0" * 64, "parts": {"training": 1}}]}}
    datasets = {"fixture-ai": _ai_item(role="training", deployable_training=True, obligations=["attribution:x y"])}
    assert provenance.assess(record, datasets=datasets, models=models)["deployable"] is True
    blocked = {**models, "annotation_models": [{**entry, "deployable_teacher": False} for entry in entries]}
    reasons = provenance.assess(record, datasets=datasets, models=blocked)["reasons"]
    assert reasons == ["teacher qwen3-32b output may not teach deployable weights"]


def test_disagreements_are_described_without_content():
    line = "Назначить ООО «Звезда» и Петрова О.И."
    kinds = [ai.disagreement(line, cluster) for cluster in (
        [(0, 10, 22, "ORGANIZATION"), (0, 14, 22, "ORGANIZATION")],
        [(0, 25, 32, "PERSON"), (0, 25, 37, "PERSON")],
        [(0, 25, 32, "PERSON"), (0, 25, 32, "ORGANIZATION")],
        [(0, 25, 32, "PERSON")])]
    assert kinds == ["boundary: legal form included or not", "boundary: initials included or not",
                     "same span, PERSON versus ORGANIZATION", "single proposal: PERSON one-capitalized-word"]
    assert not any(word in kind for kind in kinds for word in ("Звезда", "Петров"))


def _fake_backend(calls):
    """A deterministic stand-in for an annotation model that knows two names (E2 fixture)."""
    import re

    known = [("Петров О.И.", "PERSON"), ("ООО «Звезда»", "ORGANIZATION")]

    def call(conversations, max_tokens, temperature, seed):
        calls.append(len(conversations))
        texts = []
        for conversation in conversations:
            user = conversation[-1]["content"]
            if "TARGET line:" in user:
                target = user.split("TARGET line:", 1)[1].split("\n", 1)[0]
                found = [{"text": t, "type": c} for t, c in known if t in target]
                texts.append(json.dumps({"entities": found}, ensure_ascii=False))
            elif conversation[0]["content"].startswith("These PERSON"):
                count = len(re.findall(r"^\d+\. ", user, re.M))
                texts.append(json.dumps({"groups": [list(range(1, count + 1))]}))
            else:
                lines = re.findall(r"^\[(\d+)\] (.*)$", user.split("Already annotated:")[0], re.M)
                found = [] if "Already annotated:" in user else [
                    {"line": int(n), "text": t, "type": c} for n, line in lines for t, c in known if t in line]
                texts.append("reasoning... " + json.dumps({"entities": found}, ensure_ascii=False))
        return {"device": "fixture", "texts": texts}

    return lambda model: call


def test_workflow_driver_labels_scores_and_reuses_cached_responses(tmp_path, monkeypatch):
    import annotate_run

    text = "Директор ООО «Звезда» Петров О.И.\nПетров О.И. уехал."
    samples = [(text, [(9, 21, "Org"), (22, 33, "Person"), (34, 45, "Person")])]
    monkeypatch.setattr(real_data, "fetch", lambda item, cache: b"")
    monkeypatch.setattr(real_data, "dataset_samples", lambda item, data, part=None: samples)
    specs = {m: {"repo": m, "revision": "0" * 40, "licence": "x"} for m in ("a", "b", "c")}
    roles = {"extractors": ["a", "b", "c"], "adjudicator": "c", "verifier": "a"}
    calls = []
    report = annotate_run.execute("pilot", tmp_path / "one", specs, roles, _fake_backend(calls),
                                  cache=tmp_path / "cache", data_cache=tmp_path / "data")
    quality = report["quality_against_human"]["factrueval-development"]["workflow"]
    assert quality["PERSON"]["gold"] == 2 and quality["PERSON"]["exact"]["recall"] == 1.0
    assert quality["ORGANIZATION"]["exact"]["precision"] == 1.0
    assert report["counts"]["majority"] == {"ORGANIZATION:3_of_3": 2, "PERSON:3_of_3": 4}
    assert report["counts"]["linking"] == {"documents": 0, "unresolved": 0}
    assert (tmp_path / "one" / "private" / "annotations.records").is_file()
    assert "Петров" not in (tmp_path / "one" / "report.json").read_text(encoding="utf-8")
    first = sum(calls)
    annotate_run.execute("pilot", tmp_path / "two", specs, roles, _fake_backend(calls),
                         cache=tmp_path / "cache", data_cache=tmp_path / "data")
    assert sum(calls) == first  # every response came from the private cache


def test_roles_follow_the_fixed_pilot_rule():
    import annotate_run

    specs = {"q-large": {"repo": "Qwen/large"}, "q-small": {"repo": "Qwen/small"}, "m": {"repo": "mistralai/m"}}

    def scores(value):
        return {category: {"overlap": {"f1": value}} for category in ai.CATEGORIES}

    pilot = {"quality_against_human": {"part": {"single_annotators": {
        "q-large": scores(0.9), "q-small": scores(0.8), "m": scores(0.7)}}}}
    roles = annotate_run.choose_roles(pilot, specs)
    assert roles["extractors"] == ["m", "q-large", "q-small"]
    assert (roles["adjudicator"], roles["verifier"]) == ("q-large", "m")


def test_kazakh_training_gate_checks_each_metric_and_missing_documents():
    benchmark = {category: {"gold": 50, "overlap": {"precision": .85, "recall": .85},
                            "exact": {"precision": .80, "recall": .80}} for category in ai.CATEGORIES}
    report = {"quality_against_human": {"kaznerd-valid": {"workflow": benchmark}},
              "counts": {"incomplete_documents": {"kaznerd-valid": 2}}, "sets": {"kaznerd-valid": {"documents": 100}}}
    assert annotate_run.kk_calibration_passed(report)
    benchmark["ORGANIZATION"]["exact"]["recall"] = .79
    assert not annotate_run.kk_calibration_passed(report)
    benchmark["ORGANIZATION"]["exact"]["recall"] = .80
    report["counts"]["incomplete_documents"]["kaznerd-valid"] = 3
    assert not annotate_run.kk_calibration_passed(report)


def test_strict_mapping_requires_occurrence_to_label_only_the_intended_repeat():
    from collections import Counter

    document = {"segments": ["Алқа аталды. Алқа ұсынды."]}
    counts = Counter()
    assert not ai.map_entities(document, [0], [(0, "Алқа", "ORGANIZATION", None)], counts, strict=True)
    assert counts["unmapped"] == 1
    spans = ai.map_entities(document, [0], [(0, "Алқа", "ORGANIZATION", 2)], counts, strict=True)
    start = document["segments"][0].rindex("Алқа")
    assert spans == {(0, start, start + 4, "ORGANIZATION")}


def test_legal_release_omits_document_if_any_extractor_fails(tmp_path, monkeypatch):
    row = {"document_id": "doc", "source_group": "act", "source_record": "act",
           "source_sha256": "0" * 64, "domain": "adilet", "language": "kk", "segments": ["Қаулы қабылданды."]}
    monkeypatch.setattr(annotate_run, "kk_legal_inventory", lambda cache, limit: [row])
    monkeypatch.setattr(annotate_run, "kk_calibration_passed", lambda report: True)
    specs = {name: {"repo": name, "revision": "0" * 40, "licence": "fixture"} for name in ("a", "b", "c")}
    roles = {"extractors": ["a", "b", "c"], "adjudicator": "b", "verifier": "c"}

    def backend(model):
        def call(conversations, *_):
            text = "" if model == "a" else '{"entities": []}'
            return {"device": "fixture", "texts": [text for _ in conversations]}
        return call

    calibration = {"stage": "calibrate", "models": specs, "protocol": ai.PROTOCOL, "roles": roles,
                   "guidelines_sha256": hashlib.sha256(ai.KK_GUIDELINES.encode()).hexdigest(),
                   "workflow_options": {"input_view": annotate_run.INPUT_VIEW,
                                        "majority_fallback": annotate_run.MAJORITY_FALLBACK,
                                        "attempts": annotate_run.RETRIES}}
    report = annotate_run.execute("legal", tmp_path / "out", specs, roles, backend,
                                  cache=tmp_path / "cache", data_cache=tmp_path, profile="kazakh",
                                  legal_acts=1, calibration=calibration)
    assert report["counts"]["incomplete_documents"] == {"kk-legalrag-distant-v2": 1}
    assert report["release"]["released_acts"] == 0
    assert not (tmp_path / "out" / "private" / "kk-legal-release.jsonl").exists()


@pytest.mark.parametrize("profile,stage", [("english-gpu", "en-legal"), ("russian-cpu", "ru-corpus"),
                                           ("kazakh-gpu", "legal-person-v2")])
def test_release_requires_the_calibrated_workflow(profile, stage, tmp_path):
    roles = annotate_run.ROLES[profile]
    specs = annotate_run.registry_specs(profile)
    with pytest.raises(SystemExit, match="matching .* calibration"):
        annotate_run.execute(stage, tmp_path / "out", specs, roles, None, cache=tmp_path / "cache",
                             data_cache=tmp_path, profile=profile, legal_acts=1,
                             calibration={"stage": "calibrate", "training_gate_passed": True})


def test_en_legal_source_requires_explicit_approval(monkeypatch):
    source = annotate_run.en_legal_source()
    monkeypatch.setattr(real_data, "load_registry", lambda: {"acquisition_candidates": [
        {**source, "status": "pending"}]})
    with pytest.raises(SystemExit, match="not approved"):
        annotate_run.en_legal_source()


def test_english_inventory_uses_one_opening_per_celex(monkeypatch):
    import lzma

    def record(code, prefix, language="en"):
        return json.dumps({"celex": code, "language": language,
                           "text": "\n".join(f"{prefix} {i}" for i in range(20))})

    entries = [record("62019CJ0001", "b"), record("62019CJ0001", "a"),
               record("62020TJ0002", "c"), record("62021CJ0003", "d", "fr")]
    for ordered in (entries, entries[::-1]):
        data = lzma.compress("\n".join(ordered).encode())
        monkeypatch.setattr(real_data, "fetch", lambda *_: data)
        rows = annotate_run.en_legal_inventory(None, 10)
        assert len(rows) == 2
        assert {row["document_id"]: row["segments"][0] for row in rows} == {
            "eurlex-62019cj0001": "a 0", "eurlex-62020tj0002": "c 0"}


def test_full_prompt_limit_preserves_order_and_never_clips():
    def tokenizer(prompts, **options):
        assert options == {"padding": False, "truncation": False}
        return {"input_ids": [range(n) for n in prompts]}

    cap = annotate_run.PROMPT_TOKENS
    assert annotate_run._complete_prompts(tokenizer, [cap, cap + 1, 5], list) == [cap, None, 5]
    assert annotate_run._complete_prompts(tokenizer, [cap + 1], pytest.fail) == [None]


def test_english_overlong_opening_and_unanswerable_prompt_never_released(tmp_path, monkeypatch):
    roles = annotate_run.ROLES["english-gpu"]
    specs = annotate_run.registry_specs("english-gpu")
    rows = [{"document_id": name, "source_group": name, "source_record": name,
             "source_sha256": "0" * 64, "domain": "eurlex-cj", "language": "en", "segments": [line]}
            for name, line in [("too-long", "x" * 1601), ("unanswered", "Example")]]
    monkeypatch.setattr(annotate_run, "en_legal_inventory", lambda *args: rows)
    monkeypatch.setattr(annotate_run, "en_calibration_passed", lambda report: True)
    calls = Counter()

    def backend(model):
        def call(conversations, *_):
            assert len(conversations) == 1 and "x" * 1601 not in str(conversations)
            calls[model] += 1
            return {"device": "fixture", "texts": [None if model == roles["adjudicator"] else '{"entities":[]}']}
        return call

    calibration = {"stage": "calibrate", "roles": roles, "protocol": ai.PROTOCOL,
                   "models": {m: {k: v[k] for k in ("repo", "revision", "licence")}
                              for m, v in specs.items() if m in {*roles["extractors"], roles["adjudicator"],
                                                                 roles["verifier"]}},
                   "guidelines_sha256": hashlib.sha256(ai.EN_GUIDELINES.encode()).hexdigest(),
                   "workflow_options": {"input_view": annotate_run.INPUT_VIEW,
                                        "majority_fallback": annotate_run.MAJORITY_FALLBACK,
                                        "attempts": annotate_run.RETRIES, "legal_segment_chars": 1600,
                                        "complete_prompt_tokens": 3072}}
    report = annotate_run.execute("en-legal", tmp_path / "out", specs, roles, backend,
                                  cache=tmp_path / "cache", data_cache=tmp_path, profile="english-gpu",
                                  legal_acts=2, calibration=calibration)
    assert calls[roles["adjudicator"]] == 1
    assert report["counts"]["overlong_documents"] == 1
    assert report["counts"]["incomplete_documents"] == {"eurlex-en-caselaw": 2}
    assert report["release"]["released_documents"] == 0
    assert report["release"]["selected_documents"] == 2
    del calibration["workflow_options"]["complete_prompt_tokens"]
    with pytest.raises(SystemExit, match="matching English calibration"):
        annotate_run.execute("en-legal", tmp_path / "old", specs, roles, backend,
                             cache=tmp_path / "cache", data_cache=tmp_path, profile="english-gpu",
                             legal_acts=2, calibration=calibration)


def test_single_annotator_screen_reports_human_scores_without_workflow_metrics(tmp_path, monkeypatch):
    monkeypatch.setattr(real_data, "fetch", lambda item, cache: b"")
    monkeypatch.setattr(real_data, "dataset_samples", lambda item, data, part=None: [("Петров О.И.", [(0, 11, "PERSON")])])
    specs = {"a": {"repo": "a", "revision": "0" * 40, "licence": "fixture"}}
    roles = {"extractors": ["a"], "adjudicator": "a", "verifier": "a"}
    report = annotate_run.execute("screen", tmp_path / "out", specs, roles, _fake_backend([]),
                                  cache=tmp_path / "cache", data_cache=tmp_path, profile="kazakh")
    quality = report["quality_against_human"]["kaznerd-train"]
    assert quality["single_annotators"]["a"]["PERSON"]["exact"]["recall"] == 1.0
    assert "workflow" not in quality


def _agent_item(**overrides):
    return {"id": "fixture-agent", "format": annotation.AGENT_FORMAT,
            "labels": {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
            "role": "reference", "language": "ru", "domain": "fixture", "sha256": "0" * 64, "real": True,
            "licence": "fixture", "provenance": "fixture", "licence_url": "https://example.org/terms",
            "content_licence_url": "https://example.org/text", "rights_review_url": "https://example.org/review",
            "public_redistribution": True,
            "private_release": {"storage": "datasets/processed/fixture/release.agent.jsonl"},
            "annotation": {"method": "direct single-agent two-pass annotation and self-verification",
                           "coverage": "complete", "human_verified": False, "ai_verified": False,
                           "self_verified": True, "annotator": "direct-agent-fixture",
                           "quality_report": "docs/quality/fixture-agent.json"}, **overrides}


def test_agent_r2_release_admission_is_strictly_reference_only_and_never_training_or_e1(tmp_path):
    real_data.check_admission(_agent_item())
    for role in ("training", "development", "held_out", "reported_before"):
        extra = {"deployable_training": False} if role == "training" else {}
        with pytest.raises(SystemExit, match="unsuitable"):
            real_data.check_admission(_agent_item(role=role, **extra))
    labels = _agent_item()["annotation"]
    for change in ({"format": annotation.FORMAT},
                   {"format": annotation.AI_FORMAT},
                   {"annotation": {**labels, "self_verified": False}},
                   {"annotation": {**labels, "human_verified": True}},
                   {"annotation": {**labels, "ai_verified": True}},
                   {"annotation": {**labels, "coverage": "partial"}},
                   {"annotation": {**labels, "annotator": ""}},
                   {"annotation": {**labels, "quality_report": ""}}):
        with pytest.raises(SystemExit, match="unsuitable"):
            real_data.check_admission(_agent_item(**change))
    # Assemble-agent validates raw source hashes, surfaces, offsets, and PERSON links
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    raw_bytes = b"fixture"
    (raw_dir / "original-1").write_bytes(raw_bytes)
    inv_path = tmp_path / "inventory.json"
    inv_bytes = annotation.encode({"format": annotation.FORMAT, "categories": ["PERSON", "ORGANIZATION"],
                                   "documents": [_row()]})
    inv_path.write_bytes(inv_bytes)
    review_path = tmp_path / "review.json"
    review_path.write_bytes(annotation.encode({
        "inventory_sha256": annotation.digest(inv_bytes),
        "reviewer": "direct-agent-pass2",
        "documents": {"fixture-1": {"complete": True, "mentions": [
            [0, 10, 33, "PERSON", 1, "Петрова Олега Ивановича"],
            [0, 45, 57, "ORGANIZATION", None, "ООО «Звезда»"],
            [1, 10, 21, "PERSON", 1, "О.И. Петров"],
        ]}},
    }))
    out_path = tmp_path / "release.agent.jsonl"
    monkey = pytest.MonkeyPatch()
    monkey.setattr(sys, "argv", ["annotation.py", str(inv_path), "assemble-agent",
                                 str(review_path), str(out_path), "--raw", str(raw_dir)])
    try:
        assert annotation.main() == 0
    finally:
        monkey.undo()
    data = out_path.read_bytes()
    [doc] = annotation.release_rows(data, annotation.AGENT_FORMAT)
    assert [m[3:] for m in doc.mentions] == [("PERSON", 1), ("ORGANIZATION", None), ("PERSON", 1)]
    detector = real_data.Detector(ner_model=None)
    result = real_data.evaluate({**_agent_item(), "sha256": annotation.digest(data)}, data, detector, set())
    assert result["evidence"].startswith("R2") and "not independent human E1" in result["evidence"]
    assert result["part"] == "reference" and result["unit"] == "document"
    with pytest.raises(SystemExit, match="self-verified: reference only"):
        real_data.evaluate({**_agent_item(), "role": "held_out"}, data, detector, set())
    # Content-free document error analysis supports agent_documents_v1 without leaking text
    import error_analysis
    report = error_analysis.analyze_documents(out_path, detector, release_format=annotation.AGENT_FORMAT)
    assert report["documents"] == 1 and report["overall"]["PERSON"]["gold"] == 2
    assert "Петрова" not in json.dumps(report, ensure_ascii=False)
    assert "Звезда" not in json.dumps(report, ensure_ascii=False)


def test_kazakh_suffix_alignment_recovers_inflected_stem_without_accepting_noise():
    document = {"segments": ["Абайдың өлеңдері мен Қаржы министрлігіне хат."]}
    counts = Counter()
    spans = ai.map_entities(document, [0], [
        (0, "Абай", "PERSON", None),
        (0, "Қаржы министрлігі", "ORGANIZATION", None),
        (0, "бай", "PERSON", None),
    ], counts, strict=True)
    surfaces = {(document["segments"][i][s:e], label) for i, s, e, label in spans}
    assert surfaces == {("Абайдың", "PERSON"), ("Қаржы министрлігіне", "ORGANIZATION")}
    assert counts["suffix_extended"] == 2 and counts["unmapped"] == 1


def test_hf_ner_helpers_decode_iob_and_choose_roles_keeps_generative_adjudicator():
    seg = "Министр А. Сәрсенов Қаржы министрлігіне барды."
    offsets = [(0, 7), (8, 10), (11, 19), (20, 25), (26, 39), (40, 45)]
    id2label = {0: "O", 1: "B-PERSON", 2: "I-PERSON", 3: "B-ORGANISATION", 4: "I-ORGANISATION"}
    spans = annotate_run._decode_iob_spans(seg, offsets, [0, 1, 2, 3, 4, 0], id2label)
    assert [(seg[s:e], c) for s, e, c in spans] == [("А. Сәрсенов", "PERSON"), ("Қаржы министрлігіне", "ORGANIZATION")]
    encoded = json.loads(annotate_run._encode_ner_response([(0, seg, spans)]))
    assert len(encoded["entities"]) == 2
    specs = {
        "enc": {"repo": "org/enc", "runtime": {"backend": "hf_ner"}},
        "llm-a": {"repo": "Qwen/a", "runtime": {}},
        "llm-b": {"repo": "unsloth/b", "runtime": {}},
    }
    pilot = {"quality_against_human": {"part": {"single_annotators": {
        "enc": {c: {"overlap": {"f1": 0.99}} for c in ai.CATEGORIES},
        "llm-a": {c: {"overlap": {"f1": 0.85}} for c in ai.CATEGORIES},
        "llm-b": {c: {"overlap": {"f1": 0.80}} for c in ai.CATEGORIES},
    }}}}
    roles = annotate_run.choose_roles(pilot, specs)
    assert roles["adjudicator"] == "llm-a" and roles["verifier"] == "llm-b"


def test_russian_cpu_profile_is_registered_and_calibration_gate_enforces_thresholds():
    specs = annotate_run.registry_specs("russian-cpu")
    roles = annotate_run.ROLES["russian-cpu"]
    assert set(roles["extractors"]) <= specs.keys()
    assert len(roles["extractors"]) == 3
    assert roles["adjudicator"] in specs and roles["verifier"] in specs
    assert all(specs[m]["deployable_teacher"] for m in (*roles["extractors"], roles["adjudicator"], roles["verifier"]))
    good = {
        "sets": {"factrueval-development": {"documents": 100}},
        "counts": {"incomplete_documents": {"factrueval-development": 1}},
        "quality_against_human": {"factrueval-development": {"workflow": {
            "PERSON": {"gold": 80, "overlap": {"precision": 0.90, "recall": 0.88}, "exact": {"precision": 0.80, "recall": 0.78}},
            "ORGANIZATION": {"gold": 80, "overlap": {"precision": 0.88, "recall": 0.86}, "exact": {"precision": 0.75, "recall": 0.72}},
        }}},
    }
    assert annotate_run.ru_calibration_passed(good)
    bad = json.loads(json.dumps(good))
    bad["quality_against_human"]["factrueval-development"]["workflow"]["ORGANIZATION"]["overlap"]["precision"] = 0.75
    assert not annotate_run.ru_calibration_passed(bad)


def test_teacher_ensemble_accepts_majority_resolves_boundaries_and_masks_single_proposals():
    line = "Банк России и компания Вектор встретились в Москве, сообщил Иван Петров."
    def at(text, label):
        s = line.index(text)
        return (0, s, s + len(text), label)
    passes = {
        "a": {at("Банк России", "ORGANIZATION"), at("Вектор", "ORGANIZATION"), at("Москве", "LOCATION"),
              at("Иван Петров", "PERSON")},
        "b": {at("Банк России", "ORGANIZATION"), at("компания Вектор", "ORGANIZATION"), at("Москве", "ORGANIZATION"),
              at("Петров", "PERSON")},
        "c": {at("Банк", "ORGANIZATION"), at("Москве", "LOCATION"), at("Иван Петров", "PERSON")},
    }
    accepted, uncertain = ai.ensemble(passes, need=2)
    surfaces = {(line[s:e], label) for _, s, e, label in accepted}
    # Majority span wins; the competing majority LOCATION is a confirmed non-target, not uncertain.
    assert ("Банк России", "ORGANIZATION") in surfaces and ("Иван Петров", "PERSON") in surfaces
    assert not any(label == "LOCATION" for _, label in surfaces)
    assert not any(line[s:e] == "Москве" for _, s, e in uncertain)
    # "Вектор" vs "компания Вектор": two annotators of one category agree on an overlapping name.
    assert ("Вектор", "ORGANIZATION") in surfaces or ("компания Вектор", "ORGANIZATION") in surfaces
    alone = {"a": {at("Вектор", "ORGANIZATION")}, "b": set(), "c": set()}
    accepted, uncertain = ai.ensemble(alone, need=2)
    assert not accepted and {line[s:e] for _, s, e in uncertain} == {"Вектор"}


def _ai_release(mentions, uncertain):
    row = {"document_id": "d-1", "source_group": "g-1", "source_record": "r-1", "source_sha256": "0" * 64,
           "domain": "news", "language": "ru", "segments": ["Банк России и Вектор подписали договор."]}
    return annotation.encode(ai.release_line(row, mentions, {}, annotation.AI_FORMAT, uncertain=uncertain))


def test_ai_release_uncertain_regions_are_validated_and_yielded_as_unknown_spans():
    release = _ai_release({(0, 0, 11, "ORGANIZATION")}, {(0, 14, 20)})
    (doc,) = annotation.release_rows(release, annotation.AI_FORMAT)
    assert doc.uncertain == ((0, 14, 20),)
    text, spans = doc
    assert (14, 20, annotation.UNKNOWN) in spans and (0, 11, "ORGANIZATION") in spans
    with pytest.raises(annotation.AnnotationError, match="UNCERTAIN_OVERLAPS_MENTION"):
        list(annotation.release_rows(_ai_release({(0, 0, 11, "ORGANIZATION")}, {(0, 5, 13)}), annotation.AI_FORMAT))
    with pytest.raises(annotation.AnnotationError, match="INVALID_BOUNDARY"):
        list(annotation.release_rows(_ai_release(set(), {(0, 13, 20)}), annotation.AI_FORMAT))
    # Releases without the field keep the previous byte format.
    plain = annotation.encode(ai.release_line(json.loads(release)["document"], set(), {}, annotation.AI_FORMAT))
    assert b"uncertain" not in plain and list(annotation.release_rows(plain, annotation.AI_FORMAT))[0].uncertain == ()


class _OrgDetector:
    def detect(self, segment, *, language):
        from privacyguard.detection import Evidence, Finding

        # "Банк России" (gold), "Вектор" (uncertain region), "договор" (outside every annotation).
        return tuple(Finding(segment.segment_id, s, e, (Evidence("ORGANIZATION", s, e, "fixture.rule", 1.0, None, 1),),
                             False) for s, e in ((0, 11), (14, 20), (31, 38)))


def test_findings_inside_uncertain_regions_are_neither_correct_nor_false_positives():
    data = _ai_release({(0, 0, 11, "ORGANIZATION")}, {(0, 14, 20)})
    item = _ai_item(role="held_out", domain="news", sha256=annotation.digest(data))
    result = real_data.evaluate(item, data, _OrgDetector(), set())
    org = result["metrics"]["ORGANIZATION"]
    assert org["gold"] == 1 and org["predicted"] == 2 and org["exact"]["precision"] == 0.5
    assert result["document_privacy"]["findings_inside_uncertain_regions_unscored"] == 1
    plain = _ai_release({(0, 0, 11, "ORGANIZATION")}, set())
    unmasked = real_data.evaluate({**item, "sha256": annotation.digest(plain)}, plain, _OrgDetector(), set())
    assert unmasked["metrics"]["ORGANIZATION"]["predicted"] == 3
    assert unmasked["document_privacy"]["findings_inside_uncertain_regions_unscored"] == 0


def test_teacher_annotation_requires_passing_calibration_and_releases_uncertain_regions(monkeypatch, tmp_path):
    import teacher_ft

    line = "Совет директоров ПАО «Ромашка» и Вектор одобрили сделку."
    rows = [{"document_id": "ru-ai-x-00000", "source_group": "ru-ai-x-00000", "source_record": "x-0-1",
             "source_sha256": "0" * 64, "domain": "general-news", "language": "ru", "segments": [line]}]
    teachers = {name: ({"repo": f"local/{name}", "revision": name * 8, "licence": "MIT"}, tmp_path)
                for name in ("t1", "t2", "t3")}
    company, other = line.index("ПАО «Ромашка»"), line.index("Вектор")
    votes = {"t1": [(company, company + 13, "ORGANIZATION"), (other, other + 6, "ORGANIZATION")],
             "t2": [(company, company + 13, "ORGANIZATION")], "t3": [(company + 4, company + 13, "ORGANIZATION")]}
    monkeypatch.setattr(teacher_ft, "registered_teachers", lambda ids, root: {i: teachers[i] for i in ids})
    monkeypatch.setattr(teacher_ft, "teacher_passes", lambda found, segments, device: {
        name: [votes[name] for _ in segments] for name in found})
    monkeypatch.setattr(annotate_run, "ru_corpus_inventory", lambda cache, sources, limit, offset=0: rows)
    calibration = {"stage": "calibrate", "training_gate_passed": False, "rule": "ensemble vote>=2 of 3",
                   "teachers": {name: {"revision": spec["revision"]} for name, (spec, _) in teachers.items()}}
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(calibration), encoding="utf-8")
    args = type("Args", (), dict(calibration=path, teachers=["t1", "t2", "t3"], need=2, teacher_root=tmp_path,
                                 cache=tmp_path, sources=["x"], limit=10, offset=0, out=tmp_path / "out",
                                 match_release=None, subset_sentences=0))
    with pytest.raises(SystemExit, match="did not pass"):
        teacher_ft.run_annotate(args)
    calibration["training_gate_passed"] = True
    path.write_text(json.dumps(calibration), encoding="utf-8")
    with pytest.raises(SystemExit, match="did not pass"):
        teacher_ft.run_annotate(args)
    benchmark = "factrueval-development"
    source = next(d for d in real_data.load_registry()["datasets"] if d["id"] == "factrueval-2016")
    metrics = {c: {"gold": 50, "overlap": {"precision": 1, "recall": 1}, "exact": {"f1": 1}}
               for c in teacher_ft.RU_GATE}
    calibration.update(profile=teacher_ft.PROFILE, protocol="ai-annotation-v3", gate=teacher_ft.RU_GATE,
                       mask_disputed_extensions=True, counts={"incomplete_documents": {benchmark: 0}},
                       sets={benchmark: {"dataset": source["id"], "part": "development", "sha256": source["sha256"]}},
                       quality_against_human={benchmark: {"workflow": metrics}})
    metrics["PERSON"]["overlap"]["precision"] = 0.89
    path.write_text(json.dumps(calibration), encoding="utf-8")
    with pytest.raises(SystemExit, match="did not pass"):
        teacher_ft.run_annotate(args)
    metrics["PERSON"]["overlap"]["precision"] = 1
    path.write_text(json.dumps(calibration), encoding="utf-8")
    teacher_ft.run_annotate(args)
    (doc,) = annotation.release_rows((tmp_path / "out" / "private" / "release.jsonl").read_bytes(), annotation.AI_FORMAT)
    assert [line[s:e] for _, s, e, _, _ in doc.mentions] == ["ПАО «Ромашка»"]
    assert [line[s:e] for _, s, e in doc.uncertain] == ["Вектор"]
    report = json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))
    assert report["release"]["uncertain_regions"] == 1 and "Ромашка" not in json.dumps(report, ensure_ascii=False)

def test_disputed_extensions_are_missing_even_across_two_winners():
    names = {(0, 4, 7, "PERSON"), (0, 12, 15, "ORGANIZATION")}
    votes = {"a": names, "b": names, "c": {(0, 0, 19, "PERSON")}}
    accepted, unknown = teacher_ft.masked_vote(votes, 2, ["AAA Bob and Org BBB"])
    assert accepted == names
    assert unknown == {(0, 0, 3), (0, 8, 11), (0, 16, 19)}


def test_court_proposals_veto_disputed_boundaries_and_types():
    import court_recovery

    mention = (0, 1, 5, "PERSON")
    votes = {"a": [mention, mention], "b": [], "c": []}
    assert not court_recovery.consensus(votes)
    votes["b"] = [mention]
    assert court_recovery.consensus(votes) == {mention}
    for rival in [(0, 1, 7, "PERSON"), (0, 1, 5, "ORGANIZATION")]:
        votes["c"] = [rival]
        assert not court_recovery.consensus(votes)
    with pytest.raises(ValueError):
        court_recovery.consensus({"a": [mention]})


def test_cap_cohort_keeps_caption_and_whole_paragraphs_and_skips_sensitive_cases():
    import cap_cohort

    opinion = "\n".join(["First paragraph names Acme Holdings, Inc. " * 20, "Second paragraph. " * 40, "x" * 900])
    case = {"id": 7, "name": "Acme v. Beta", "file_name": "0001-01", "casebody": {
        "parties": ["ACME, Plaintiff, v. BETA, Defendant."], "attorneys": ["Jane Roe, Roe LLP, for Plaintiff."],
        "judges": [], "opinions": [{"text": opinion}]}}
    row = cap_cohort.document(case, "br", 300, "us-bankruptcy")
    assert row["segments"][:2] == case["casebody"]["parties"] + case["casebody"]["attorneys"]
    assert all(segment in [p.strip() for p in opinion.split("\n")] for segment in row["segments"][2:])
    assert sum(len(s) + 1 for s in row["segments"]) <= cap_cohort.DOCUMENT_CHARS
    assert cap_cohort.document({**case, "name": "In re Marriage of Roe"}, "br", 300, "d") is None
    minor = {**case, "casebody": {**case["casebody"], "opinions": [{"text": "A minor testified. " * 80}]}}
    assert cap_cohort.document(minor, "br", 300, "d") is None


def test_cap_review_converts_exact_surfaces_and_rejects_overlaps(tmp_path):
    import cap_cohort

    inventory = tmp_path / "inventory.json"
    inventory.write_bytes(annotation.encode({"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                             "documents": [{"document_id": "cap-br-1", "source_group": "cap-br",
                                                            "source_record": "br-1.json", "source_sha256": "0" * 64,
                                                            "domain": "us-bankruptcy", "language": "en",
                                                            "segments": ["Horizon Air (Horizon) paid Horizon.",
                                                                         "Ann Lee met Lee."]}]}))
    tsv = tmp_path / "a.tsv"
    tsv.write_text("cap-br-1\t1\tORGANIZATION\tHorizon Air\t1\ncap-br-1\t1\tORGANIZATION\tHorizon\t2\n"
                   "cap-br-1\t1\tORGANIZATION\tHorizon\t3\ncap-br-1\t2\tPERSON\tAnn Lee\t1\tlee\n"
                   "cap-br-1\t2\tPERSON\tLee\t2\tlee\n", encoding="utf-8")
    review = cap_cohort.review(inventory, tsv, "agent")
    mentions = review["documents"]["cap-br-1"]["mentions"]
    assert [m[5] for m in mentions] == ["Horizon Air", "Horizon", "Horizon", "Ann Lee", "Lee"]
    assert {m[4] for m in mentions if m[3] == "PERSON"} == {1}
    tsv.write_text("cap-br-1\t1\tORGANIZATION\tHorizon Air\t1\ncap-br-1\t1\tORGANIZATION\tHorizon\t*\n",
                   encoding="utf-8")
    with pytest.raises(SystemExit, match="overlapping"):
        cap_cohort.review(inventory, tsv, "agent")


def test_organization_identity_marks_are_optional_and_numbered_per_category():
    row = {"document_id": "kk-org-1", "source_group": "g1", "source_record": "r1",
           "source_sha256": annotation.digest(b"fixture"), "domain": "fixture", "language": "kk",
           "segments": ["«Береке Агро» ЖШС мен Талғар ауданы әкімдігі келісті.", "Береке Агро хат жолдады."]}
    doc = annotation.document(row, annotation.categories(["ORGANIZATION", "PERSON"]))
    sheet = ("# Статус: ГОТОВО\n"
             "0001| [[ОРГ-7:«Береке Агро» ЖШС]] мен [[ОРГ:Талғар ауданы әкімдігі]] келісті.\n"
             "0002| [[ОРГ-7:Береке Агро]] хат жолдады.\n").encode()
    complete, values = annotation.parse_sheet(doc, sheet)
    assert complete and [tuple(v[3:5]) for v in values] == [("ORGANIZATION", 7), ("ORGANIZATION", None), ("ORGANIZATION", 7)]
    found = annotation.mentions(doc, values, with_surface=True)
    assert [m[3:] for m in found] == [("ORGANIZATION", 1), ("ORGANIZATION", None), ("ORGANIZATION", 1)]
    # Each category numbers its own entities: a person 1 and an organization 1 are different entities.
    values.append([1, 0, 11, "PERSON", 7, "Береке Агро"])
    values.pop(2)
    found = annotation.mentions(doc, values, with_surface=True)
    assert ("PERSON", 1) in [m[3:] for m in found] and ("ORGANIZATION", 1) in [m[3:] for m in found]
    with pytest.raises(annotation.AnnotationError, match="INVALID_ENTITY_LINK"):
        annotation.mentions(doc, [[0, 0, len("«Береке Агро» ЖШС"), "ORGANIZATION", 0, "«Береке Агро» ЖШС"]], with_surface=True)
    assert annotation.marked(doc.segments[1], [(0, 11, "ORGANIZATION", 3)]) == "[[ОРГ-3:Береке Агро]] хат жолдады."


def test_kazakh_consensus_rules_mask_disagreements_and_never_teach_them_as_negatives():
    import kk_org_teacher as teacher

    ensemble = {"mentions": [[0, 0, 5, "ORGANIZATION"], [0, 20, 25, "ORGANIZATION"], [1, 0, 4, "PERSON"]],
                "uncertain": [[0, 40, 45]]}
    pipeline = [(0, 0, 12, "ORGANIZATION"), (0, 30, 35, "ORGANIZATION"), (1, 0, 4, "PERSON")]
    accepted, uncertain = teacher.combine("pipeline", ensemble, pipeline)
    assert {m for m in accepted if m[3] == "ORGANIZATION"} == {(0, 0, 12, "ORGANIZATION"), (0, 30, 35, "ORGANIZATION")}
    assert (1, 0, 4, "PERSON") in accepted  # PERSON follows the calibrated ensemble
    assert uncertain == {(0, 20, 25), (0, 40, 45)}  # the ensemble-only span and region are masked
    accepted, uncertain = teacher.combine("agree", ensemble, pipeline)
    assert {m for m in accepted if m[3] == "ORGANIZATION"} == {(0, 0, 12, "ORGANIZATION")}
    assert uncertain == {(0, 20, 25), (0, 30, 35), (0, 40, 45)}
    accepted, uncertain = teacher.combine("union", ensemble, pipeline)
    assert (0, 20, 25, "ORGANIZATION") in accepted and uncertain == {(0, 40, 45)}
    accepted, _ = teacher.combine("ensemble", ensemble, pipeline)
    assert (0, 0, 5, "ORGANIZATION") in accepted
    with pytest.raises(ValueError):
        teacher.combine("llm", ensemble, pipeline)
    gold = {"d": {(0, 0, 12, "ORGANIZATION"), (0, 20, 25, "ORGANIZATION"), (0, 50, 55, "ORGANIZATION")}}
    accepted, uncertain = teacher.combine("pipeline", ensemble, pipeline)
    quality = teacher.supervision_quality(gold, {"d": accepted}, {"d": uncertain})["ORGANIZATION"]
    assert (quality["missed_masked"], quality["false_negative_supervision"]) == (1, 1)
    assert quality["exact"]["recall"] == round(1 / 3, 4)


def test_consensus_wrong_type_is_a_miss_and_zero_misses_pass():
    import kk_org_teacher as teacher

    gold = {"d": {(0, 0, 4, "ORGANIZATION"), (0, 8, 12, "ORGANIZATION")}}
    results = teacher.supervision_quality(gold, {"d": {(0, 0, 4, "PERSON")}}, {"d": {(0, 8, 10)}})
    org = results["ORGANIZATION"]
    assert org["false_negative_supervision"] == org["uncertain_with_gold_overlap"] == 1
    rules = {r: results for r in teacher.RULES}
    assert teacher.select_rule(rules) is None
    rules["agree"] = teacher.supervision_quality(gold, gold, {"d": set()})
    assert teacher.select_rule(rules) == "agree"


def test_consensus_preserves_training_partition(monkeypatch):
    import kk_org_teacher as teacher

    item = {"role": "training", "format": annotation.AI_FORMAT, "language": "kk",
            "sha256": annotation.digest(b"data")}
    doc = {"document_id": "d", "source_group": "g", "segments": ["text"]}
    monkeypatch.setattr(teacher, "_rows", lambda *_: [dict(doc, mentions=[], uncertain=[])])
    teacher.verify_training_source([{"document": doc}], item, b"data")
    with pytest.raises(SystemExit, match="partition mismatch"):
        teacher.verify_training_source([{"document": dict(doc, source_group="other")}], item, b"data")
    with pytest.raises(SystemExit, match="size mismatch"):
        teacher.verify_training_source([], item, b"data")
    with pytest.raises(SystemExit, match="pinned"):
        teacher.verify_training_source([{"document": doc}], dict(item, role="reference"), b"data")


def test_kazakh_consensus_annotation_requires_its_passed_calibration(tmp_path):
    import kk_org_teacher as teacher

    passes = tmp_path / "passes.jsonl"
    passes.write_text("", encoding="utf-8")
    calibration = tmp_path / "calibration.json"
    for record in ({"protocol": "other"}, {"protocol": teacher.PROTOCOL, "stage": "calibrate",
                                          "training_gate_passed": False, "gate": teacher.GATE}):
        calibration.write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(SystemExit, match="calibration gate"):
            teacher.main(["annotate", "--passes", str(passes), "--calibration", str(calibration),
                          "--out", str(tmp_path / "r.jsonl"), "--receipt", str(tmp_path / "a.json")])
    with pytest.raises(SystemExit, match="outside the repository"):
        teacher.main(["annotate", "--passes", str(passes), "--calibration", str(calibration),
                      "--out", str(teacher.ROOT / "r.jsonl"), "--receipt", str(tmp_path / "a.json")])
