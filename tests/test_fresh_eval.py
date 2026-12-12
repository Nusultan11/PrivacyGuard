"""Fresh evaluation cohorts: MAPA parser, mention exposure, Kazakh selection, blind annotator check (E2 only).

Fixtures are synthetic and test behaviour, never recognition quality (QR-02).
"""

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))

import agent_validation  # noqa: E402
import annotation  # noqa: E402
import heldout_cohort  # noqa: E402
import provenance  # noqa: E402
import real_data  # noqa: E402


def _mapa_row(tokens, coarse, fine, language="en"):
    return json.dumps({"language": language, "type": "EUR-LEX", "file_name": "f", "sentence_number": 1,
                       "tokens": tokens, "coarse_grained": coarse, "fine_grained": fine})


def test_mapa_parser_rebuilds_person_names_without_titles_and_keeps_one_language():
    rows = [
        _mapa_row(["Judge", "K.", "Qorvenstal", "of", "Acme", "Holding", "in", "Paris", "."],
                  ["B-PERSON", "I-PERSON", "I-PERSON", "O", "B-ORGANISATION", "I-ORGANISATION", "O", "B-ADDRESS", "O"],
                  ["B-TITLE", "B-INITIAL NAME", "B-FAMILY NAME", "O", "O", "O", "O", "B-CITY", "O"]),
        _mapa_row(["Le", "juge"], ["O", "O"], ["O", "O"], language="fr"),
        _mapa_row(["Advocate", "General", "Bot"], ["B-PERSON", "I-PERSON", "I-PERSON"],
                  ["B-ROLE", "I-ROLE", "B-FAMILY NAME"]),
        _mapa_row(["X", "Y"], ["B-PERSON", "I-PERSON"], ["B-FAMILY NAME", "O"]) .replace('"Y"]', '"Y", "Z"]'),
    ]
    real_data.PARSE_COUNTS.pop("mapa", None)
    samples = list(real_data.parse_mapa("\n".join(rows).encode()))
    assert len(samples) == 2  # the French row is skipped, the misaligned row is counted
    text, spans = samples[0]
    assert {(text[s:e], label) for s, e, label in spans} == {
        ("K. Qorvenstal", "PERSON_NAME"), ("Acme Holding", "ORGANISATION"), ("Paris", "ADDRESS")}
    text, spans = samples[1]
    assert [(text[s:e], label) for s, e, label in spans] == [("Bot", "PERSON_NAME")]
    assert real_data.PARSE_COUNTS["mapa"]["invalid_json"] == 1
    assert real_data._source_issues(real_data.PARSE_COUNTS["mapa"], 2, 10) == ["invalid_json=1"]


def test_mapa_entries_are_registered_with_official_splits_and_a_fresh_held_out_test():
    registry = real_data.load_registry()
    mapa = {item["id"]: item for item in registry["datasets"] if item["format"] == "mapa"}
    assert {name: item["role"] for name, item in mapa.items()} == {
        "mapa-en-train": "training", "mapa-en-dev": "development", "mapa-en-test": "held_out"}
    assert all(item["labels"] == {"PERSON_NAME": "PERSON", "ORGANISATION": "ORGANIZATION"} for item in mapa.values())
    assert all(item["auxiliary_labels"] == {"ADDRESS": "LOCATION"} for item in mapa.values())
    assert mapa["mapa-en-train"]["deployable_training"] is True
    assert "parse_mapa" in provenance.LEAKAGE_CODE["real_data.py"] or provenance.leakage_code_digest()


def test_mention_exposure_marks_seen_and_unseen_surfaces_and_keeps_receipts_content_free():
    scan = real_data.ContaminationScan()
    text = "Judge Anna Berg met the Acme Holding board."
    scan.add(text, [(6, 15, "PER"), (24, 36, "ORG")])
    scan.scan("train/training", "Yesterday ANNA  Berg resigned.")
    scan.scan("train/training", "Anna Bergman joined.")  # a longer word is not the surface
    scan.complete()
    assert scan.exposed_surfaces() == {"anna berg": 1, "acme holding": 0}
    receipt = scan.receipt("fingerprint")
    assert receipt["mention_surfaces"] == {"surfaces": 2, "seen_in_learning_text": 1}
    assert set(receipt["surface_exposure"].values()) == {0, 1}
    assert "anna" not in json.dumps(receipt).casefold()


def test_incomplete_scan_gives_no_surface_exposure():
    scan = real_data.ContaminationScan()
    scan.add("Anna Berg left.", [(0, 9, "PER")])
    scan.incomplete_sources.append({"owner": "x", "issues": ["truncated_stream=1"]})
    scan.complete()
    with pytest.raises(SystemExit, match="incomplete"):
        scan.exposed_surfaces()


def _release_item(**overrides):
    return {"id": "fixture-docs", "format": annotation.FORMAT, "labels": {"PERSON": "PERSON"},
            "role": "held_out", "language": "mixed", "domain": "fixture", "sha256": "0" * 64, "real": True,
            "licence": "fixture", "deployable_training": True,
            "annotation": {"method": "manual review", "coverage": "complete", "human_verified": True}, **overrides}


def _release():
    doc = {"document_id": "fixture-1", "source_group": "series-1", "source_record": "original-1",
           "source_sha256": annotation.digest(b"fixture source"), "domain": "fixture", "language": "mixed",
           "segments": ["Qora called Vesk", "Qora left"]}
    return annotation.encode({"format": annotation.FORMAT, "categories": ["PERSON"], "document": doc,
                              "mentions": [[0, 0, 4, "PERSON", 1], [0, 12, 16, "PERSON", 2], [1, 0, 4, "PERSON", 1]]})


class _Detector:
    def detect(self, segment, *, language):
        from privacyguard.detection import Evidence, Finding

        if segment.text.startswith("Qora"):
            return (Finding(segment.segment_id, 0, 4, (Evidence("PERSON", 0, 4, "fixture.rule", 1.0, None, 1),),
                            False),)
        return ()


def test_mention_level_scoring_keeps_context_excluded_documents_and_splits_seen_from_unseen():
    item, data = _release_item(), _release()
    doc, = real_data.registered_samples(item, data)
    exposure = {real_data.surface_key("qora"): 3, real_data.surface_key("vesk"): 0}
    contamination = {real_data.ContaminationScan.key(next(iter(doc))): ("entity_context", ["train/training"])}
    strict = real_data.evaluate(item, data, _Detector(), set(), contamination=contamination,
                                surface_exposure=exposure)
    assert strict["samples"] == 0 and strict["excluded_entity_context_overlap"] == 1
    assert "independence" not in strict
    mention = real_data.evaluate(item, data, _Detector(), set(), contamination=contamination,
                                 surface_exposure=exposure, mention_level=True)
    assert mention["samples"] == 1 and mention["independence"] == "mention_level"
    person = mention["mention_exposure"]["by_category"]["PERSON"]
    assert person["seen"]["gold"] == 2 and person["seen"]["overlap_recall"] == 1.0
    assert person["unseen"]["gold"] == 1 and person["unseen"]["overlap_recall"] == 0.0
    assert mention["mention_exposure"]["kept_for_mention_level"] == {"entity_context": 1}
    assert "Vesk" not in json.dumps(mention) and "Qora" not in json.dumps(mention)
    with pytest.raises(SystemExit, match="surface exposure"):
        real_data.evaluate(item, data, _Detector(), set(), mention_level=True)


def test_mention_level_keeps_cross_release_document_leakage_but_never_duplicates():
    item, data = _release_item(), _release()
    doc, = real_data.registered_samples(item, data)
    exposure = {real_data.surface_key("qora"): 0, real_data.surface_key("vesk"): 0}
    blocked = {(item["id"], "held_out", "fixture-1")}
    kept = real_data.evaluate(item, data, _Detector(), set(), blocked=blocked, surface_exposure=exposure,
                              mention_level=True)
    assert kept["samples"] == 1 and kept["mention_exposure"]["kept_for_mention_level"]["document_leakage"] == 1
    duplicate = {real_data.ContaminationScan.key(next(iter(doc))): ("normalized", ["train/training"])}
    dropped = real_data.evaluate(item, data, _Detector(), set(), contamination=duplicate,
                                 surface_exposure=exposure, mention_level=True)
    assert dropped["samples"] == 0 and dropped["excluded_duplicate_of_learning_data"] == 1


def _kk_chunks(code, title, text, parts=1):
    size = len(text) // parts + 1
    return [{"source": f"https://adilet.zan.kz/kaz/docs/{code}", "doc_id": title, "chunk_id": i,
             "text": text[i * size:(i + 1) * size], "date": "2020", "section_title": "FULL_TEXT"}
            for i in range(parts)]


def _kk_words(seed, count=260):
    return " ".join(f"{seed}сөз{index}" for index in range(count))


def test_kazakh_selection_uses_register_code_heading_integrity_and_learning_text_only():
    rows = (_kk_chunks("V20KC0001", "Мәслихат шешімі", _kk_words("a"), parts=2)
            + _kk_chunks("V20KD0002", "Әкімдік қаулысы", _kk_words("b"))
            + _kk_chunks("V2000012345", "Министрдің бұйрығы", _kk_words("c"))
            + _kk_chunks("Z1900000001", "Заң", _kk_words("d"))
            + _kk_chunks("V20KC0003", "Хабарлама", _kk_words("e"))
            + _kk_chunks("V20KC0004", "Мәслихат шешімі марапаттау туралы", _kk_words("f"))
            + _kk_chunks("V20KC0005", "Мәслихат шешімі", _kk_words("g")[:300])
            + _kk_chunks("V20KE0006", "Мәслихат шешімі", _kk_words("h"))
            + _kk_chunks("V20KF0007", "Мәслихат шешімі", _kk_words("i")))
    broken = _kk_chunks("V20KG0008", "Мәслихат шешімі", _kk_words("j"), parts=2)
    broken[1]["chunk_id"] = 5
    data = json.dumps(rows + broken, ensure_ascii=False).encode()
    counts = Counter()
    # "h" shares rare (substantive) learning text; "i" shares only a formula found in 60 learning texts.
    learning_df = Counter({key: 1 for key in heldout_cohort.shingles(_kk_words("h"))})
    learning_df.update({key: 60 for key in heldout_cohort.shingles(" ".join(_kk_words("i").split()[:20]))})
    by_family, population = heldout_cohort.kk_select(heldout_cohort.kk_documents(data, counts),
                                                      {" ".join(heldout_cohort.words("unrelated"))}, learning_df, counts)
    chosen = {row["id"] for bucket in by_family.values() for row in bucket}
    assert chosen == {"V20KC0001", "V20KD0002", "V2000012345", "V20KF0007"}
    assert counts["excluded_not_local_normative_act"] == 1 and counts["excluded_chunk_integrity"] == 1
    assert counts["excluded_other_family"] == 1 and counts["excluded_private_subject"] == 1
    assert counts["excluded_length_short"] == 1 and counts["excluded_substantive_learning_shingle"] == 1
    assert counts["eligible_with_boilerplate_learning_shingle"] == 1  # only formulaic (df > 50) overlap
    assert population == {"kk-maslikhat-decision": 2, "kk-akimat-resolution": 1, "kk-departmental-order": 1}
    # Input order never changes the selection.
    reversed_data = json.dumps(list(reversed(rows + broken)), ensure_ascii=False).encode()
    again, _ = heldout_cohort.kk_select(heldout_cohort.kk_documents(reversed_data, Counter()),
                                        set(), learning_df, Counter())
    assert {row["id"] for bucket in again.values() for row in bucket} == chosen


def test_kazakh_selection_keeps_one_act_per_family_and_region():
    rows = (_kk_chunks("V20KC0001", "Мәслихат шешімі", _kk_words("a"))
            + _kk_chunks("V21KC0002", "Мәслихат шешімі", _kk_words("b")))
    counts = Counter()
    by_family, _ = heldout_cohort.kk_select(
        heldout_cohort.kk_documents(json.dumps(rows, ensure_ascii=False).encode(), counts), set(), Counter(), counts)
    assert sum(len(bucket) for bucket in by_family.values()) == 1
    assert counts["skipped_same_family_and_region"] == 1


def test_blind_annotator_marks_resolve_every_or_the_nth_occurrence(tmp_path):
    sheet = tmp_path / "marks.tsv"
    sheet.write_text("0000\tORGANIZATION\tKlass\t1\n0001\tPERSON\tAnna\n", encoding="utf-8")
    texts = ["Klass builds Klass machines", "Anna met Anna"]
    assert agent_validation.marks(sheet, texts) == [
        (0, 0, 5, "ORGANIZATION"), (1, 0, 4, "PERSON"), (1, 9, 13, "PERSON")]
    sheet.write_text("0001\tPERSON\tBoris\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="line 1"):
        agent_validation.marks(sheet, texts)
    result = agent_validation.score([(0, 0, 5, "ORGANIZATION")], [(0, 0, 12, "ORGANIZATION")], "ORGANIZATION")
    assert result["exact"]["recall"] == 0.0 and result["overlap"]["recall"] == 1.0
    assert result["boundary"] == {"prediction_wider": 1, "prediction_narrower": 0}


def test_kazakh_tier_b_allows_only_non_rare_minor_overlap_with_the_quarantined_corpus():
    acts = {"V20KA0001": "a", "V20KB0002": "b", "V20KC0003": "c", "V20KD0004": "d"}
    rows = [chunk for code, seed in acts.items() for chunk in _kk_chunks(code, "Мәслихат шешімі", _kk_words(seed))]
    formula = lambda seed, n: set(heldout_cohort.shingles(" ".join(_kk_words(seed).split()[:n])))  # noqa: E731
    learning_df, quarantined = Counter(), Counter()
    for key in formula("b", 20):      # minor, non-rare quarantined overlap: tier b
        learning_df[key] = quarantined[key] = 5
    for key in formula("c", 20):      # rare overlap with the quarantined corpus: a related document
        learning_df[key] = quarantined[key] = 1
    for key in formula("d", 120):     # more than 20 % of the act shared with the quarantined corpus
        learning_df[key] = quarantined[key] = 5
    counts = Counter()
    by_family, _ = heldout_cohort.kk_select(
        heldout_cohort.kk_documents(json.dumps(rows, ensure_ascii=False).encode(), counts), set(), learning_df,
        counts, quarantined)
    tiers = {row["id"]: row["tier"] for bucket in by_family.values() for row in bucket}
    assert tiers == {"V20KA0001": "a", "V20KB0002": "b"}
    assert counts["excluded_rare_text_shared_with_quarantined_corpus"] == 1
    assert counts["excluded_substantive_share_with_quarantined_corpus"] == 1
    assert [row["tier"] for row in by_family["kk-maslikhat-decision"]] == ["a", "b"]


def test_scan_never_matches_a_document_against_the_dataset_it_was_cut_from():
    doc = ("Совет утвердил новый порядок выдачи разрешений на строительство жилых домов.\n"
           "Комиссия рассмотрит заявления граждан в течение тридцати рабочих дней.")
    own = real_data.ContaminationScan()
    own.add(doc, None, frozenset({"origin"}))
    for line in doc.splitlines():
        own.scan("origin/training", line)
    own.complete()
    assert real_data.ContaminationScan.key(doc) not in own.decisions()
    other = real_data.ContaminationScan()
    other.add(doc, None, frozenset({"origin"}))
    for line in doc.splitlines():
        other.scan("origin/training", line)
    other.scan("other/training", doc.splitlines()[0])
    other.complete()
    kind, owners = other.decisions()[real_data.ContaminationScan.key(doc)]
    assert real_data.excludes(kind) and owners == ["other/training"]
    # The same text without an origin keeps every match: copies share only common origins.
    twice = real_data.ContaminationScan()
    twice.add(doc, None, frozenset({"origin"}))
    twice.add(doc, None)
    twice.scan("origin/training", doc.splitlines()[0])
    twice.complete()
    assert twice.decisions()[real_data.ContaminationScan.key(doc)][1] == ["origin/training"]
    assert real_data.sample_key(doc, None, frozenset({"origin"})) != real_data.sample_key(doc)


def test_document_leakage_ignores_the_origin_dataset_and_exposure_follows_the_origin():
    item, data = _release_item(), _release()
    docs = real_data.registered_samples(item, data)
    origin_digest = docs[0].source_sha256
    legacy = [("Qora called Vesk", [])]

    def blocked(legacy_digest):
        source = {"id": "legacy-source", "format": "conll", "role": "training", "sha256": legacy_digest}
        return real_data.document_leakage([(source, legacy, None), (item, docs, real_data.partition(item, docs))])

    assert blocked(origin_digest) == set()
    assert blocked("1" * 64) == {("fixture-docs", "held_out", "fixture-1")}
    registry = {"datasets": [item, {"id": "legacy-source", "sha256": origin_digest}]}
    origins = real_data.registered_origins(registry)
    assert real_data.document_origins(item, docs[0], origins) == {"legacy-source"}
    assert real_data.document_origins(item, ("plain text", []), origins) == frozenset()


def test_only_documents_cut_from_a_learned_source_are_excluded():
    item, data = _release_item(), _release()
    docs = real_data.registered_samples(item, data)
    origin_digest = docs[0].source_sha256
    registry = {"datasets": [item, {"id": "legacy-source", "sha256": origin_digest}]}
    origins = real_data.registered_origins(registry)
    from_origin = [doc for doc in docs if doc.source_sha256 == origin_digest]
    exposed = real_data.origin_exposed_documents(item, "held_out", docs, origins, {"legacy-source/training"})
    assert exposed == {("fixture-docs", "held_out", doc.document_id) for doc in from_origin}
    assert real_data.origin_exposed_documents(item, "held_out", docs, origins, {"other/training"}) == set()
    assert real_data.origin_exposed_documents(item, "held_out", docs, origins, set()) == set()


def test_organization_candidate_replaces_only_the_shipped_multilingual_organization_model(monkeypatch):
    from privacyguard import detection_ner

    def stub(entities, scope, sha):
        model = object.__new__(detection_ner.NerModel)
        model.entities, model.scope, model.sha256 = frozenset(entities), scope, sha
        return model

    person = detection_ner.RoutedNerModel("PERSON", (stub({"PERSON"}, "all", "p"),))
    kk = stub({"ORGANIZATION"}, "kazakh", "kk")
    shipped = stub({"ORGANIZATION"}, "non_kazakh", real_data.ORG_MODEL_SHA256)
    organization = detection_ner.RoutedNerModel("ORGANIZATION", (kk, shipped))
    monkeypatch.setattr(detection_ner, "packaged_model", lambda: (person, organization))
    candidate = stub({"ORGANIZATION"}, "non_kazakh", "candidate")
    kept_person, routed = real_data.replace_organization(candidate)
    assert kept_person is person
    assert routed._models == (kk, candidate) and routed.sha256 == "kk+candidate"
    for wrong in (stub({"ORGANIZATION", "PERSON"}, "non_kazakh", "c"), stub({"ORGANIZATION"}, "all", "c")):
        with pytest.raises(SystemExit):
            real_data.replace_organization(wrong)
