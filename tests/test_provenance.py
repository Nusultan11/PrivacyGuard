"""Model provenance and deployment eligibility (QR-01, QR-07, QR-14) and Russian distant labels (E2 only).

Fixtures are synthetic and test behaviour, never recognition quality (QR-02).
"""

import copy
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import real_data  # noqa: E402
import train_ner  # noqa: E402
import train_transformer  # noqa: E402
from privacyguard.detection_ner import MODEL_DIR, model_digest  # noqa: E402

DATASETS = {item["id"]: item for item in real_data.load_registry()["datasets"]}
MODELS = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))


def _corpus(purpose="deployment", datasets=("kaznerd-train",), partial=(), *, leakage_audit="fresh"):
    entries = [{"id": name, "sha256": DATASETS[name]["sha256"], "deployable_training": True,
                "parts": {"training": 5, "development": 0, "auxiliary": 0}} for name in datasets]
    entries += [{"id": name, "sha256": DATASETS[name]["sha256"], "deployable_training": True,
                 "parts": {"training": 0, "development": 0, "auxiliary": 5}} for name in partial]
    record = {"schema": provenance.SCHEMA, "stage": "corpus", "purpose": purpose, "files": {}, "datasets": entries}
    if leakage_audit == "fresh":
        record["leakage_audit"] = {"protected_fingerprint": provenance.protected_partitions_fingerprint()}
    elif leakage_audit is not None:
        record["leakage_audit"] = leakage_audit
    return record


def _trained(**corpus):
    return provenance.derive("train", source=None, corpus=_corpus(**corpus))


def _artifact(directory: Path, content=b"weights") -> Path:
    directory.mkdir(parents=True)
    (directory / "model.bin").write_bytes(content)
    (directory / "nested").mkdir()
    (directory / "nested" / "config.json").write_text("{}", encoding="utf-8")
    return directory


def test_record_travels_with_a_moved_or_renamed_artifact_and_breaks_on_any_change(tmp_path):
    source = _artifact(tmp_path / "output" / "model-best")
    provenance.stamp(source, _trained())
    moved = tmp_path / "elsewhere" / "renamed"
    moved.parent.mkdir()
    shutil.move(str(source), moved)
    assert provenance.load(moved)["stage"] == "train"
    assert provenance.assess(provenance.load(moved))["deployable"]
    (moved / "nested" / "config.json").write_text('{"changed": 1}', encoding="utf-8")
    with pytest.raises(provenance.ProvenanceError, match="do not match"):
        provenance.load(moved)
    (moved / "nested" / "config.json").write_text("{}", encoding="utf-8")
    (moved / "extra.bin").write_bytes(b"\0")
    with pytest.raises(provenance.ProvenanceError):
        provenance.load(moved)
    (moved / "extra.bin").unlink()
    (moved / provenance.FILE).unlink()
    assert provenance.load(moved) is None


def test_record_copied_onto_other_weights_is_refused(tmp_path):
    eligible = _artifact(tmp_path / "eligible")
    provenance.stamp(eligible, _trained())
    research = _artifact(tmp_path / "research", b"other weights")
    shutil.copyfile(eligible / provenance.FILE, research / provenance.FILE)
    with pytest.raises(provenance.ProvenanceError):
        provenance.load(research)


@pytest.mark.parametrize("record, reason", [
    (None, "provenance missing"),
    (provenance.derive("train", source=None, corpus=None), "corpus provenance missing"),
    (_trained(purpose="research"), "research-only corpus"),
    (provenance.derive("train", source=None, corpus={**_corpus(), "datasets": [
        {"id": "unknown-set", "sha256": "0" * 64, "parts": {"training": 1}}]}), "unregistered dataset"),
    (provenance.derive("train", source=None, corpus={**_corpus(), "datasets": [
        {"id": "kaznerd-train", "sha256": "0" * 64, "parts": {"training": 1}}]}), "version differs"),
    (provenance.derive("train", source=None, corpus=_corpus(), base_model="unknown/encoder"),
     "unregistered base model"),
    (provenance.derive("train", source=None, corpus=_corpus(), unverified=["corpus file x changed"]), "unverified"),
    (provenance.derive("export", source=_trained(purpose="research")), "source: research-only corpus"),
    (provenance.derive("package", source=provenance.derive("quantize", source=provenance.derive(
        "continue", source=_trained(purpose="research"), corpus=_corpus()))), "parent: research-only corpus"),
    (provenance.derive("package", source=None, unverified=["source provenance missing"]), "provenance missing"),
    ({"schema": "other", "stage": "train"}, "unknown provenance schema"),
])
def test_missing_inconsistent_unknown_or_research_lineage_is_never_deployable(record, reason):
    result = provenance.assess(record)
    assert not result["deployable"]
    assert any(reason in item for item in result["reasons"]), result["reasons"]


def test_eligibility_is_recomputed_from_the_register_not_read_from_the_record(tmp_path):
    record = _trained(datasets=("kaznerd-train",))
    record["deployable"] = True  # a stored claim has no effect
    datasets = copy.deepcopy(DATASETS)
    datasets["kaznerd-train"]["deployable_training"] = False
    assert not provenance.assess(record, datasets=datasets)["deployable"]
    assert provenance.assess(record)["deployable"]


def test_partial_labels_count_only_when_the_model_learned_from_them():
    datasets = copy.deepcopy(DATASETS)
    datasets["wikiner-ru-wp3"]["deployable_training"] = False
    corpus = _corpus(partial=("wikiner-ru-wp3",))
    without = provenance.derive("train", source=None, corpus=corpus)
    with_partial = provenance.derive("train", source=None, corpus=corpus, include_partial=True)
    assert provenance.assess(without, datasets=datasets)["deployable"]
    assert not provenance.assess(with_partial, datasets=datasets)["deployable"]
    result = provenance.assess(with_partial)
    assert result["deployable"] and "licence:CC BY-SA 4.0" in result["obligations"]
    assert "wikiner-ru-wp3/training" in result["exposure"]["training"]


def test_pseudo_labels_inherit_the_teacher_lineage():
    datasets = copy.deepcopy(DATASETS)
    record = _trained(datasets=("ruslawod-11",))
    datasets["ruslawod-11"]["teacher_models"] = ["spacy-k10"]  # a rejected model without a production record
    result = provenance.assess(record, datasets=datasets)
    assert any(reason.startswith("teacher spacy-k10") for reason in result["reasons"])
    datasets["ruslawod-11"]["teacher_models"] = ["spacy-k50"]
    result = provenance.assess(record, datasets=datasets)
    assert result["deployable"] and "kaznerd-train/training" in result["exposure"]["training"]
    datasets["kaznerd-train"]["teacher_models"] = ["spacy-k50"]  # a cycle fails closed
    assert not provenance.assess(_trained(), datasets=datasets)["deployable"]


def test_registered_production_models_pass_and_tampering_is_detected():
    assert provenance.check_production() == []
    models = copy.deepcopy(MODELS)
    production = next(model for model in models["models"] if model["id"] == "e5-small-person-v8-prec-20261216")
    production["provenance"]["source"]["corpus"]["purpose"] = "research"
    assert any("research-only" in problem for problem in provenance.check_production(models))
    models = copy.deepcopy(MODELS)
    production = next(model for model in models["models"] if model["id"] == "e5-small-person-v8-prec-20261216")
    production["provenance"]["artifact"]["sha256"] = "0" * 64
    assert any("not bound" in problem for problem in provenance.check_production(models))
    models = copy.deepcopy(MODELS)
    del next(model for model in models["models"] if model["id"] == "e5-small-kk-org-v6f-unglue-20261217")["provenance"]
    assert any("provenance missing" in problem for problem in provenance.check_production(models))


def test_production_gate_rejects_missing_or_duplicate_runtime_bindings():
    models = copy.deepcopy(MODELS)
    production = next(m for m in models["models"] if m["status"] == "production")
    production["artifacts"] = []
    problems = provenance.check_production(models)
    assert any("missing production registration" in p for p in problems)
    assert any("missing repository artifact" in p for p in problems)
    assert len(provenance.check_production({"models": []})) == 4
    models = copy.deepcopy(MODELS)
    production = next(m for m in models["models"] if m["status"] == "production")
    production["artifacts"] *= 2
    assert any("duplicate or unpinned" in p for p in provenance.check_production(models))


def test_share_alike_lineage_requires_licence_and_notices_on_the_production_model():
    models = copy.deepcopy(MODELS)
    production = next(model for model in models["models"] if model["id"] == "e5-small-person-v8-prec-20261216")
    production["artifact_licence"] = "MIT"
    problems = provenance.check_production(models)
    assert any("CC BY-SA 4.0" in problem for problem in problems)
    production["artifact_licence"] = "CC BY-SA 4.0"
    production["notices"] = []
    problems2 = provenance.check_production(models)
    assert any("missing notice" in problem for problem in problems2)


def test_historical_factrueval_exposure_reaches_descendants_and_blocks_qualification():
    assert "factrueval-2016/reported_before" in provenance.lineage_exposure("spacy-k50-init")
    # Every model trained or selected on the mixed FactRuEval split before commit ca8eda3.
    historical = {"spacy-ner-v2", "spacy-k10", "spacy-k30", "spacy-k50", "spacy-k50-init", "minilm-l12-ft",
                  "minilm-l12-k3-ft", "minilm-l12-k2-ft", "screened-only"}
    assert {model["id"] for model in MODELS["models"]
            if "factrueval-2016/reported_before" in model.get("historical_exposure", ())} == historical
    exposure = provenance.lineage_exposure("spacy-ner-v2")
    assert provenance.exposed("reported_before", "factrueval-2016", exposure)
    assert provenance.exposed("held_out", "kaznerd-train", exposure)  # whole-dataset training exposure
    assert not provenance.exposed("held_out", "uner-ru-pud-test", exposure)
    shipped = real_data.lineage("packaged")
    assert shipped["known"] and shipped["deployable"]
    assert "kaznerd-train/training" in shipped["exposure"]


def test_candidate_without_provenance_is_never_an_independent_qualification(tmp_path):
    candidate = _artifact(tmp_path / "candidate")
    origin = real_data.lineage("candidate", candidate)
    assert not origin["known"] and not origin["deployable"] and origin["reasons"] == ["provenance missing"]
    provenance.stamp(candidate, _trained(purpose="research"))
    origin = real_data.lineage("candidate", candidate)
    assert origin["known"] and not origin["deployable"] and "kaznerd-train/training" in origin["exposure"]


def _spacy_source(tmp_path: Path, record: dict | None) -> tuple[Path, Path]:
    """A minimal blank spaCy pipeline as a training output, with a development corpus for packaging."""
    import spacy
    from spacy.tokens import DocBin

    work = tmp_path / "work"
    source = work / "output" / "model-best"
    source.mkdir(parents=True)
    nlp = spacy.blank("xx")
    nlp.add_pipe("tok2vec")
    nlp.add_pipe("ner")
    nlp.initialize()
    nlp.to_disk(source)
    DocBin(docs=[nlp.make_doc("Нұрлан Әбенов Алматыда тұрады.")]).to_disk(work / "development.spacy")
    if record is not None:
        provenance.stamp(source, record)
    return work, source


def test_spacy_packaging_into_the_product_requires_the_artifact_lineage(tmp_path, monkeypatch):
    monkeypatch.setattr(train_ner, "ROOT", tmp_path / "repository")
    production = tmp_path / "repository" / "src" / "privacyguard" / "models" / "ner-next"
    work, source = _spacy_source(tmp_path, _trained(purpose="research"))
    # A research checkpoint is refused even after moving it and without any preparation receipt.
    renamed = tmp_path / "checkpoint-copy"
    shutil.copytree(source, renamed)
    with pytest.raises(SystemExit, match="research-only corpus"):
        train_ner.package(work, production, renamed)
    assert not production.exists()
    # Research packaging elsewhere still works and records the lineage inside the package.
    research = tmp_path / "research-package"
    digest = train_ner.package(work, research, renamed)
    assert digest == model_digest(research)
    assert provenance.load(research)["source"]["corpus"]["purpose"] == "research"
    # An intermediate package cannot be laundered by packaging it again.
    with pytest.raises(SystemExit, match="research-only corpus"):
        train_ner.package(work, production, research)
    # A checkpoint without a record, or with modified weights, is refused.
    (source / provenance.FILE).unlink()
    with pytest.raises(SystemExit, match="source provenance missing"):
        train_ner.package(work, production, source)
    provenance.stamp(source, _trained())
    (source / "meta.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="do not match"):
        train_ner.package(work, production, source)


def test_spacy_package_of_an_eligible_checkpoint_carries_its_lineage(tmp_path, monkeypatch):
    monkeypatch.setattr(train_ner, "ROOT", tmp_path / "repository")
    production = tmp_path / "repository" / "src" / "privacyguard" / "models" / "ner-next"
    legacy_digest = "1c8d71e582555739499f46c85c9854c453271c42d7bca513b30cbae2c244bb07"
    work, source = _spacy_source(tmp_path, provenance.derive(
        "continue", source=provenance.registered(legacy_digest), corpus=_corpus()))
    train_ner.package(work, production, source)
    record = provenance.load(production)
    assert record["stage"] == "package" and record["source"]["source"]["model"] == "spacy-ner-v2"
    result = provenance.assess(record)
    assert result["deployable"]
    assert "factrueval-2016/reported_before" in result["exposure"]["training"]  # inherited from the parent


def test_continued_training_from_a_packaged_model_resolves_its_registered_parent(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("training.spacy", "development.spacy"):
        (data / name).write_bytes(b"x")
    files = {name: provenance.file_sha256(data / name) for name in ("training.spacy", "development.spacy")}
    (data / provenance.FILE).write_text(json.dumps({**_corpus(), "files": files}), encoding="utf-8")
    calls = []

    def fake_train(command, check):
        calls.append(command)
        _artifact(Path(command[command.index("--output") + 1]) / "model-best")

    monkeypatch.setattr(train_ner.subprocess, "run", fake_train)
    record = train_ner.train(tmp_path / "out", data, 0, [], init=MODEL_DIR)
    assert record["stage"] == "continue" and record["source"]["stage"] == "quantize"
    loaded_rec = provenance.load(tmp_path / "out" / "output" / "model-best")
    assert loaded_rec["source"]["artifact"]["sha256"] == provenance.weights_digest(MODEL_DIR)
    (data / "training.spacy").write_bytes(b"changed")
    with pytest.raises(SystemExit, match="changed after preparation"):
        train_ner.train(tmp_path / "out2", data, 0, [], include_partial=False)


def test_transformer_checkpoint_records_corpus_base_model_and_partial_labels(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    files = {}
    for name in ("training.jsonl", "development.jsonl", "auxiliary.jsonl"):
        (data / name).write_text("", encoding="utf-8")
        files[name] = provenance.file_sha256(data / name)
    (data / provenance.FILE).write_text(
        json.dumps({**_corpus(partial=("wikiner-ru-wp3",)), "files": files}), encoding="utf-8"
    )

    def fake_fit(model_id, train_rows, dev_rows, params, seed, out=None, **kwargs):
        if out is not None:
            _artifact(out)
        return {"objective": 0.0}

    monkeypatch.setattr(train_transformer, "fit", fake_fit)
    args = type("Args", (), {"data": data, "out": tmp_path / "out", "include_partial": True, "params": "{}",
                             "model": "microsoft/Multilingual-MiniLM-L12-H384@3", "seeds": [0, 1]})()
    train_transformer.train(args)
    record = provenance.load(tmp_path / "out" / "checkpoint-seed0")
    assert record["base_model"] == "microsoft/Multilingual-MiniLM-L12-H384" and record["include_partial"]
    result = provenance.assess(provenance.derive("quantize", source=record))
    assert result["deployable"] and "licence:CC BY-SA 4.0" in result["obligations"]
    args.model = "unlisted/encoder"
    args.out = tmp_path / "out2"
    train_transformer.train(args)
    assert not provenance.assess(provenance.load(tmp_path / "out2" / "checkpoint-seed0"))["deployable"]


def test_partial_training_labels_become_missing_spacy_tokens_and_the_corpus_record(monkeypatch, tmp_path):
    from spacy.tokens import DocBin
    import spacy

    partial = {**DATASETS["wikiner-ru-wp3"], "id": "partial-fixture", "parsed_samples": None}
    held = {**DATASETS["uner-ru-pud-test"], "parsed_samples": None}
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (partial, [("Мона Ли пришла домой", [(0, 7, "PER")])], ["training"]),
        (held, [("Совсем другое предложение тут", [])], ["held_out"])])
    receipt = train_ner.prepare(tmp_path / "work")
    nlp = spacy.blank("xx")
    docs = list(DocBin().from_disk(tmp_path / "work" / "auxiliary.spacy").get_docs(nlp.vocab))
    assert [token.ent_iob_ for token in docs[0]] == ["B", "I", "", ""]  # unlabeled tokens are missing
    record = json.loads((tmp_path / "work" / provenance.FILE).read_text(encoding="utf-8"))
    assert record["purpose"] == "deployment" and record["datasets"][0]["parts"]["auxiliary"] == 1
    assert record["files"]["auxiliary.spacy"] == provenance.file_sha256(tmp_path / "work" / "auxiliary.spacy")
    assert receipt["provenance_sha256"] == provenance.file_sha256(tmp_path / "work" / provenance.FILE)


def test_ruslawod_distant_labels_follow_metadata_and_exclude_private_subjects():
    rows = [
        {"textIPS": "Правительство Российской Федерации постановляет: утвердить <ref>правила</ref>.\n"
                    "Поручить Правительству Российской Федерации доклад. Правительственный совет.\n"
                    "Председатель Правительства\nРоссийской Федерации М.Мишустин",
         "headingIPS": "О порядке", "signedIPS": "Мишустин М.В.",
         "doc_author_normal_formIPS": "Правительство Российской Федерации"},
        {"textIPS": "Наградить орденом Иванова Ивана Ивановича.\nВ.Путин", "headingIPS": "О награждении",
         "signedIPS": "Путин В.В.", "doc_author_normal_formIPS": "Президент Российской Федерации"},
        {"textIPS": "Указ вступает в силу.\nВ.Путин", "headingIPS": "О мерах", "signedIPS": "Путин В.В.",
         "doc_author_normal_formIPS": "Президент Российской Федерации"},
        {"textIPS": "Текст без подписи.", "headingIPS": "О мерах", "signedIPS": None,
         "doc_author_normal_formIPS": "Министерство"},
        {"textIPS": None, "headingIPS": "", "signedIPS": "", "doc_author_normal_formIPS": ""},
    ]
    counts = Counter()
    samples = list(real_data.ruslawod_samples(rows, counts))
    assert [[(text[s:e], label) for s, e, label in spans] for text, spans in samples] == [
        [("Правительство Российской Федерации", "ORG"), ("Правительству Российской Федерации", "ORG"),
         ("М.Мишустин", "PER")],
        [("В.Путин", "PER")]]  # the President's office is a post, not an organization
    assert "<ref>" not in samples[0][0]
    assert counts == Counter({"acts": 5, "acts_labeled": 2, "acts_excluded_private_subject": 1,
                              "acts_without_text": 1, "acts_without_projected_mentions": 1,
                              "mentions_PER": 2, "mentions_ORG": 2})


def test_signer_forms_match_whole_names_only():
    rows = [{"textIPS": "А.Б.Сидоровский и А.Б.Сидоров подписали", "headingIPS": "", "signedIPS": "Сидоров А.Б.",
             "doc_author_normal_formIPS": ""}]
    (text, spans), = real_data.ruslawod_samples(rows)
    assert [text[s:e] for s, e, _ in spans] == ["А.Б.Сидоров"]


def test_registered_obligations_and_rights_are_machine_checkable():
    for item in DATASETS.values():
        if item.get("deployable_training") and item["annotation"]["coverage"] != "complete":
            assert isinstance(item.get("obligations"), list) and item.get("rights_review"), item["id"]
    with pytest.raises(SystemExit, match="malformed obligations"):
        real_data.check_admission({**DATASETS["ruslawod-11"], "obligations": ["share it"]})
    assert DATASETS["ruslawod-11"]["role"] == "training"  # distant labels never evaluate (QR-03)
    with pytest.raises(SystemExit, match="unsuitable"):
        real_data.check_admission({**DATASETS["ruslawod-11"], "role": "development"})


def test_show_reports_a_stripped_artifact_as_not_deployable_in_valid_json(tmp_path, capsys, monkeypatch):
    artifact = _artifact(tmp_path / "exported")
    monkeypatch.setattr(sys, "argv", ["provenance.py", "show", str(artifact)])
    assert provenance.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["record"] is None and report["assessment"]["reasons"] == ["provenance missing"]
    assert provenance.assess(None)["exposure"] == {"training": [], "development": [], "test": []}


# Comprehensive data leakage prevention & Blind Test boundary regression tests -------------

def test_near_duplicate_index_separates_contamination_from_boilerplate():
    idx = real_data.NearDuplicateIndex(boilerplate_df=3)
    boilerplate = "В соответствии с федеральным законом российской федерации о порядке рассмотрения обращений граждан"
    for i in range(4):
        idx.add("test/held_out", f"{boilerplate} пункт {i} статьи {10 + i}.")
    idx.add("test/held_out", "Судья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня утром.")
    idx.add("test/held_out", "Short sentence with Elena Ivanova here.")
    idx.finalize()
    assert idx.match("Судья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня утром.") == "exact"
    assert idx.match("судья иван петров рассмотрел заявление компании альфа в городе алматы сегодня утром") == "normalized"
    # Multi-line document containing one test line is caught (prevents whole-doc bypass)
    assert idx.match("Преамбула документа.\nСудья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня утром.\nЗаключение.") == "line_normalized"
    # Substantive 8-word overlap vs high-DF boilerplate 8-word overlap
    assert idx.match("Судья Иван Петров рассмотрел заявление компании Альфа в городе Астана вчера.") == "shingle_8_substantive"
    assert idx.match(f"{boilerplate} дополнительное условие для новой статьи 99.") == "shingle_8_boilerplate"
    # Short 1-character typo near-duplicate
    assert idx.match("Short sentence with Elena Ivanov here.") == "near_duplicate_short"
    # Partial document containment (>= 85% of shorter sample tokens, < 8 contiguous identical words)
    assert idx.match("Судья Иван Петров быстро рассмотрел важное заявление компании Альфа в городе Алматы прямо сегодня утром полностью.") in {
        "near_duplicate_containment", "near_duplicate_jaccard",
    }
    assert idx.match("Совершенно независимый текст о погоде и маршруте автобуса в четверг.") is None


def test_semantic_diagnostics_distinguish_translation_boilerplate_recurring_entities_and_contamination():
    import data_audit

    boiler_phrase = "в соответствии с настоящим договором"
    boiler_grams = real_data.stable_shingles(real_data._words(boiler_phrase), 4)
    assert data_audit._semantic_diagnostics(
        "The Prime Minister met reporters yesterday.", "Премьер-министр вчера встретился с журналистами.",
        "en", "ru", 0.95, set()
    ) == "cross_lingual_translation_or_parallel"
    assert data_audit._semantic_diagnostics(
        "Ivan Petrov visited Astana.", "Ivan Petrov arrived in Astana.",
        "en", "en", 0.95, set()
    ) == "short_sentence_or_recurring_entity"
    assert data_audit._semantic_diagnostics(
        f"Стороны действуют {boiler_phrase} в полном объёме и без оговорок по контракту.",
        f"Участники обязуются действовать {boiler_phrase} в установленные законом сроки.",
        "ru", "ru", 0.94, boiler_grams
    ) == "boilerplate_or_legal_template"
    assert data_audit._semantic_diagnostics(
        "The court found that the applicant experienced unlawful detention for fourteen months in regional custody.",
        "The tribunal concluded the claimant suffered illegal imprisonment lasting fourteen months under local custody.",
        "en", "en", 0.96, set()
    ) == "likely_semantic_contamination"


def test_beside_packaged_propagates_shipped_exposure_and_digests(tmp_path):
    candidate = _artifact(tmp_path / "cand")
    provenance.stamp(candidate, _trained(datasets=("uner-en-ewt-train",)))
    alone = real_data.lineage("cand", candidate, beside_packaged=False)
    beside = real_data.lineage("cand", candidate, beside_packaged=True)
    assert "e5-small-l12-kk-org-v15-20261222" not in alone["models"]
    assert "e5-small-l12-kk-org-v15-20261222" in beside["models"] and "e5-small-person-v8-prec-20261216" in beside["models"]
    assert provenance.exposed("training", "kaznerd-train", set(beside["exposure"]))
    assert not provenance.exposed("training", "kaznerd-train", set(alone["exposure"]))


def test_unauthorized_test_partition_in_corpus_is_confirmed_contaminated_and_blocked(tmp_path):
    # Injecting a held_out/reported_before dataset into training or development must fail closed.
    bad_corpus = {
        "schema": provenance.SCHEMA, "stage": "corpus", "purpose": "deployment", "files": {},
        "leakage_audit": {"protected_fingerprint": provenance.protected_partitions_fingerprint()},
        "datasets": [{"id": "tab-echr-test", "sha256": DATASETS["tab-echr-test"]["sha256"],
                      "deployable_training": False, "parts": {"training": 10, "development": 0, "auxiliary": 0}}],
    }
    res = provenance.assess(provenance.derive("train", source=None, corpus=bad_corpus))
    assert not res["deployable"]
    assert res["ancestry_status"] == "confirmed_contaminated"
    assert any("prohibited non-training dataset tab-echr-test" in r for r in res["reasons"])

    # Direct corpus file check on train_ner.train & train_transformer.screen/tune/train/export/parity
    data = tmp_path / "bad_data"
    data.mkdir()
    for name in ("training.spacy", "development.spacy", "training.jsonl", "development.jsonl"):
        (data / name).write_text("", encoding="utf-8")
    bad_corpus["files"] = {n: provenance.file_sha256(data / n)
                           for n in ("training.spacy", "development.spacy", "training.jsonl", "development.jsonl")}
    (data / provenance.FILE).write_text(json.dumps(bad_corpus), encoding="utf-8")
    with pytest.raises(SystemExit, match="prohibited non-training dataset"):
        train_ner.train(tmp_path / "out_spacy", data, 0, [])
    args = type("Args", (), {"data": data, "out": tmp_path / "out_tr", "include_partial": False,
                             "models": ["intfloat/multilingual-e5-small@6"], "epochs": 1, "revision": None})()
    with pytest.raises(SystemExit, match="prohibited non-training dataset"):
        train_transformer.screen(args)


def test_stale_leakage_verification_invalidates_corpus_and_blocks_training(tmp_path):
    data = tmp_path / "stale_data"
    data.mkdir()
    for name in ("training.spacy", "development.spacy", "training.jsonl", "development.jsonl"):
        (data / name).write_text("", encoding="utf-8")
    stale_corpus = _corpus(leakage_audit={"protected_fingerprint": "0" * 64})
    stale_corpus["files"] = {n: provenance.file_sha256(data / n)
                             for n in ("training.spacy", "development.spacy", "training.jsonl", "development.jsonl")}
    (data / provenance.FILE).write_text(json.dumps(stale_corpus), encoding="utf-8")
    res = provenance.assess(stale_corpus)
    assert not res["deployable"] and res["leakage_verification_status"] == "stale"
    assert any("stale leakage verification" in r for r in res["reasons"])
    with pytest.raises(SystemExit, match="stale leakage verification"):
        train_ner.train(tmp_path / "out", data, 0, [])
    args = type("Args", (), {"data": data, "out": tmp_path / "out_t", "include_partial": False,
                             "params": "{}", "model": "intfloat/multilingual-e5-small@6", "seeds": [0]})()
    with pytest.raises(SystemExit, match="stale leakage verification"):
        train_transformer.train(args)


def test_inherited_test_exposure_and_external_pretraining_ancestry_status():
    # Continuing from a registered PyTorch checkpoint inherits parent test exposures even by artifact SHA-256.
    v4 = next(m for m in MODELS["models"] if m["id"] == "e5-small-l6-v4-20261128")
    res = provenance.assess({**v4["provenance"], "model": v4["id"]})
    assert res["ancestry_status"] == "unverifiable_external_pretraining"
    assert any("undisclosed external pretraining" in c for c in res["pretraining_caveats"])
    assert "crossner-politics-test" in res["exposure"]["test"]
    v5_test_exp = provenance.lineage_test_exposure("e5-small-l6-v5-continued-20261129")
    assert "crossner-politics-test" in v5_test_exp and "tab-echr-test" in v5_test_exp
    # From-scratch spaCy model has verified_independent_from_scratch status (no external pretrained weights).
    spacy_v2 = next(m for m in MODELS["models"] if m["id"] == "spacy-ner-v2")
    spacy_res = provenance.assess({**spacy_v2["provenance"], "model": spacy_v2["id"]})
    assert spacy_res["ancestry_status"] == "verified_independent_from_scratch"
    assert spacy_res["pretraining_caveats"] == []


def test_contaminated_parent_checkpoint_blocks_continued_training_and_export(tmp_path):
    data = tmp_path / "clean_data"
    data.mkdir()
    for name in ("training.jsonl", "development.jsonl"):
        (data / name).write_text("", encoding="utf-8")
    clean_corpus = _corpus()
    clean_corpus["files"] = {n: provenance.file_sha256(data / n) for n in ("training.jsonl", "development.jsonl")}
    (data / provenance.FILE).write_text(json.dumps(clean_corpus), encoding="utf-8")

    bad_parent = _artifact(tmp_path / "bad_parent")
    bad_corpus = {
        "schema": provenance.SCHEMA, "stage": "corpus", "purpose": "deployment", "files": {},
        "leakage_audit": {"protected_fingerprint": provenance.protected_partitions_fingerprint()},
        "datasets": [{"id": "tab-echr-test", "sha256": DATASETS["tab-echr-test"]["sha256"],
                      "deployable_training": False, "parts": {"training": 1, "development": 0, "auxiliary": 0}}],
    }
    provenance.stamp(bad_parent, provenance.derive("train", source=None, corpus=bad_corpus))
    args = type("Args", (), {"data": data, "out": tmp_path / "out", "include_partial": False,
                             "params": "{}", "model": "intfloat/multilingual-e5-small@6",
                             "seeds": [0], "init_checkpoint": bad_parent})()
    with pytest.raises(SystemExit, match="confirmed contamination"):
        train_transformer.train(args)


def test_optuna_resume_rejects_mismatched_corpus_or_configuration(tmp_path, monkeypatch):
    import types

    data = tmp_path / "data"
    data.mkdir()
    for name in ("training.jsonl", "development.jsonl"):
        (data / name).write_text("", encoding="utf-8")
    c = _corpus()
    c["files"] = {n: provenance.file_sha256(data / n) for n in ("training.jsonl", "development.jsonl")}
    (data / provenance.FILE).write_text(json.dumps(c), encoding="utf-8")

    out = tmp_path / "tune_out"
    out.mkdir()

    class FakeStudy:
        def __init__(self, attrs, trials=()):
            self.user_attrs = dict(attrs)
            self.trials = list(trials)

        def set_user_attr(self, key, value):
            self.user_attrs[key] = value

    fake_study = FakeStudy({"study_fingerprint": "f" * 64})
    fake_optuna = types.ModuleType("optuna")
    fake_optuna.samplers = types.SimpleNamespace(TPESampler=lambda seed=0: None)
    fake_optuna.pruners = types.SimpleNamespace(MedianPruner=lambda **k: None)
    fake_optuna.create_study = lambda **k: fake_study

    class DummyTok:
        pad_token_id = 0

        def __call__(self, *a, **k):
            return {"input_ids": [], "offset_mapping": [], "special_tokens_mask": []}

    fake_transformers = types.ModuleType("transformers")
    fake_transformers.AutoTokenizer = types.SimpleNamespace(from_pretrained=lambda *a, **k: DummyTok())
    monkeypatch.setitem(sys.modules, "optuna", fake_optuna)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    args = type("Args", (), {
        "data": data, "out": out, "model": "intfloat/multilingual-e5-small@6", "revision": None,
        "include_partial": False, "complete_ru_repeat": 1, "partial_weight": 1.0,
        "max_partial_per_dataset": None, "objective_dataset": None, "no_label_smoothing": True,
        "max_epochs": 2, "trials": 1, "timeout": None, "journal": False, "trial_chunk": None,
    })()
    with pytest.raises(SystemExit, match="fingerprint does not match"):
        train_transformer.tune(args)
    # Also reject legacy resumed study with existing trials but no bound fingerprint
    fake_study.user_attrs.clear()
    fake_study.trials = [object()]
    with pytest.raises(SystemExit, match="lacks a bound corpus/configuration fingerprint"):
        train_transformer.tune(args)


def test_evaluate_multiline_duplicate_and_near_duplicate_exclusion():
    from privacyguard.detection import Detector

    doc_text = "Преамбула дела номер 1.\nСудья Иван Петров рассмотрел заявление компании Альфа в Алматы."
    item = {
        "id": "fixture", "language": "ru", "role": "held_out", "format": "conll",
        "sha256": "0" * 64, "labels": {"PER": "PERSON"},
        "annotation": {"method": "test", "coverage": "complete", "human_verified": True},
    }
    scan = real_data.ContaminationScan()
    samples = [
        (0, (doc_text, [(24, 35, "PER")])),
        (1, ("Совсем другое короткое предложение для Ивана Сидоров тут.", [(39, 52, "PER")])),
        (2, ("Независимый текст где упомянут Дмитрий Соколов без повторений.", [(31, 46, "PER")])),
    ]
    for _, (text, _) in samples:
        scan.add(text)
    scan.scan("train", "Судья Иван Петров рассмотрел заявление компании Альфа в Алматы.")
    scan.scan("train", "Совсем другое короткое предложение для Ивана Сидорова тут.")
    with pytest.raises(SystemExit, match="did not complete"):
        scan.decisions()  # an unfinished scan never yields decisions
    scan.complete()
    res = real_data.evaluate(
        {**item, "role": "development"}, b"", Detector(ner_model=None), set(), part="development",
        mode="mixed", prepared_development=samples, contamination=scan.decisions(),
    )
    assert res["excluded_duplicate_of_learning_data"] == 1
    assert res["excluded_near_duplicate_of_learning_data"] == 1
    assert res["samples"] == 1


def test_fresh_leakage_verification_supersedes_older_corpus_fingerprint():
    stale_corpus = _corpus(leakage_audit={"protected_fingerprint": "0" * 64})
    record = provenance.derive("train", source=None, corpus=stale_corpus)
    # Without a registered fresh receipt, stale corpus audit blocks deployability.
    res_stale = provenance.assess(record)
    assert not res_stale["deployable"] and res_stale["leakage_verification_status"] == "stale"
    # With a registered fresh leakage_verification receipt, the model is verified and deployable.
    models = copy.deepcopy(MODELS)
    models["models"].append({
        "id": "fixture-fresh-lv",
        "status": "rejected",
        "parent": None,
        "exposure": {"training": [], "development": [], "test": []},
        "artifacts": [],
        "leakage_verification": {"protected_fingerprint": provenance.protected_partitions_fingerprint()},
    })
    identified = {**record, "model": "fixture-fresh-lv"}
    assert not provenance.assess(identified, models=models)["deployable"]
    link = next(m["leakage_verification"] for m in models["models"] if m["status"] == "production")
    models["models"][-1]["leakage_verification"] = {**link, "receipt_sha256": "0" * 64}
    assert not provenance.assess(identified, models=models)["deployable"]
    models["models"][-1]["leakage_verification"] = link
    res_fresh = provenance.assess(identified, models=models)
    assert res_fresh["deployable"] and res_fresh["leakage_verification_status"] == "verified_by_receipt"


def test_share_alike_licence_satisfies_compatible_cc_by_obligations():
    assert provenance._licence_satisfied("CC BY-SA 4.0", "CC BY-SA 4.0")
    assert provenance._licence_satisfied("CC BY-SA 4.0", "CC BY 4.0")
    assert provenance._licence_satisfied("CC BY-SA 4.0", "CC BY 3.0 US")
    assert not provenance._licence_satisfied("CC BY 4.0", "CC BY-SA 4.0")


def _scan_cases():
    boilerplate = "В соответствии с федеральным законом российской федерации о порядке рассмотрения обращений граждан"
    learning = [f"{boilerplate} пункт {i} статьи {10 + i}." for i in range(4)] + [
        "Судья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня утром.",
        "Short sentence with Elena Ivanova here.",
    ]
    evaluated = {
        "Судья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня утром.": "exact",
        "судья иван петров рассмотрел заявление компании альфа в городе алматы сегодня утром": "normalized",
        "Преамбула документа.\nСудья Иван Петров рассмотрел заявление компании Альфа в городе Алматы сегодня "
        "утром.\nЗаключение.": "line_normalized",
        "Судья Иван Петров рассмотрел заявление компании Альфа в городе Астана вчера.": "shingle_8_substantive",
        f"{boilerplate} дополнительное условие для новой статьи 99.": "shingle_8_boilerplate",
        "Short sentence with Elena Ivanov here.": "near_duplicate_short",
        "Совершенно независимый текст о погоде и маршруте автобуса в четверг.": None,
    }
    return learning, evaluated


def test_streamed_contamination_scan_matches_the_learning_index_on_controlled_cases():
    learning, evaluated = _scan_cases()
    index = real_data.NearDuplicateIndex(boilerplate_df=3)
    scan = real_data.ContaminationScan(boilerplate_df=3)
    for text in learning:
        index.add("train/training", text)
    for text in evaluated:
        scan.add(text)
    for text in learning:
        scan.scan("train/training", text)
    decisions = scan.complete()
    for text, expected in evaluated.items():
        assert index.match(text) == expected, text
        kind, owners = decisions.get(real_data.ContaminationScan.key(text), (None, []))
        assert kind == expected, text
        assert owners == (["train/training"] if expected else [])
    containment = ("Судья Иван Петров быстро рассмотрел важное заявление компании Альфа в городе Алматы прямо "
                   "сегодня утром полностью.")
    late = real_data.ContaminationScan()
    with pytest.raises(RuntimeError):  # samples cannot join a scan that already read learning text
        late.scan("x", "text"), late.add(containment)


def test_contamination_scan_finds_a_near_duplicate_behind_boilerplate_and_fails_closed():
    formula = "в соответствии с федеральным законом российской федерации о порядке рассмотрения обращений граждан"
    learning = [f"{formula} пункт {i}." for i in range(5)]
    learning.append(f"{formula} заявитель Иван Петров из Алматы просит пересмотреть решение суда.")
    evaluated = f"{formula} решение суда просит пересмотреть заявитель из Алматы Иван Петров."
    index = real_data.NearDuplicateIndex(boilerplate_df=3)
    for text in learning:
        index.add("train/training", text)
    scan = real_data.ContaminationScan(boilerplate_df=3)
    scan.add(evaluated)
    for text in learning:
        scan.scan("train/training", text)
    # Both NearDuplicateIndex and ContaminationScan must catch the near duplicate behind boilerplate.
    assert index.match(evaluated) == "near_duplicate_jaccard"
    assert scan.complete()[real_data.ContaminationScan.key(evaluated)] == ("near_duplicate_jaccard",
                                                                           ["train/training"])


def test_contamination_decisions_are_cached_by_fingerprint_and_never_reused_when_stale(tmp_path, monkeypatch):
    rows = ["Иван Петров работает в компании Альфа уже много лет подряд.", "Совсем другой текст про погоду."]
    data = "\n\n".join("\n".join(f"{w}\tO" for w in line.split()) for line in rows).encode("utf-8")
    item = {"id": "fixture-train", "format": "conll", "role": "training", "language": "ru", "labels": {},
            "sha256": hashlib.sha256(data).hexdigest()}
    calls = []
    monkeypatch.setattr(real_data, "fetch", lambda item, cache, storage=None: calls.append(item["id"]) or data)
    evaluated = ["Иван Петров работает в компании Альфа уже много лет подряд .", "Независимая строка о другом."]
    first, receipt = real_data.contamination_decisions({"datasets": [item]}, evaluated, None, store=tmp_path)
    assert receipt["reused"] is False and receipt["status"] == "complete" and calls == ["fixture-train"]
    assert receipt["decisions_by_kind"] == {"normalized": 1}
    again, reused = real_data.contamination_decisions({"datasets": [item]}, evaluated, None, store=tmp_path)
    assert reused["reused"] is True and again == first and calls == ["fixture-train"]
    # A different evaluated cohort or learning artifact gives a new fingerprint and a fresh scan.
    _, changed = real_data.contamination_decisions({"datasets": [{**item, "sha256": "0" * 64}]}, evaluated, None,
                                                   store=tmp_path)
    assert changed["reused"] is False and changed["fingerprint"] != receipt["fingerprint"]
    # A truncated or tampered receipt is ignored, never trusted.
    stored = tmp_path / f"contamination-{receipt['fingerprint'][:16]}.json"
    for key, value in (("decisions", {}), ("sources", []), ("surface_exposure", {"abc": 0})):
        changed_cache = json.loads(stored.read_text(encoding="utf-8"))
        changed_cache[key] = value
        stored.write_text(json.dumps(changed_cache), encoding="utf-8")
        actual, recovered = real_data.contamination_decisions({"datasets": [item]}, evaluated, None, store=tmp_path)
        assert not recovered["reused"] and actual == first
    with pytest.raises(SystemExit, match="incomplete"):
        real_data.contamination_decisions({"datasets": [{**item, "parsed_samples": 99}]}, evaluated, None,
                                          store=tmp_path)
    stored.write_text(json.dumps({"status": "partial", "fingerprint": receipt["fingerprint"]}), encoding="utf-8")
    _, rescanned = real_data.contamination_decisions({"datasets": [item]}, evaluated, None, store=tmp_path)
    assert rescanned["reused"] is False

    def broken(item, cache, storage=None):
        raise SystemExit("checksum mismatch for fixture-train")

    monkeypatch.setattr(real_data, "fetch", broken)
    with pytest.raises(SystemExit, match="checksum"):
        real_data.contamination_decisions({"datasets": [item]}, ["new cohort text here"], None, store=tmp_path)
    assert not list(tmp_path.glob("*.partial"))


def test_boilerplate_lines_and_long_document_thresholds_separate_templates_from_contamination():
    from privacyguard.detection import Detector

    header = "ПРАВИТЕЛЬСТВО РОССИЙСКОЙ ФЕДЕРАЦИИ ПОСТАНОВЛЕНИЕ ОТ ДВАДЦАТОГО МАЯ"
    signature = "ПРЕДСЕДАТЕЛЬ ПРАВИТЕЛЬСТВА РОССИЙСКОЙ ФЕДЕРАЦИИ МИХАИЛ МИШУСТИН МОСКВА"
    clause = "в соответствии с федеральным законом российской федерации о порядке рассмотрения обращений граждан"
    # Build 5 learning acts sharing standard header, signature, and clause (DF=5 > boilerplate_df=3)
    learning = [
        f"{header}\n{clause} номер {i} и уникальное содержание акта " + " ".join(f"уч{i}слово{k}" for k in range(110))
        + f"\n{signature}"
        for i in range(5)
    ]
    # Add one learning act with a unique 45-word substantive paragraph
    copied_para = " ".join(f"редкийпараграфслово{k}" for k in range(45))
    learning.append(f"{header}\n{copied_para}\n" + " ".join(f"хвост{k}" for k in range(80)) + f"\n{signature}")

    # Negative control 1: independent long document (>=100 words) sharing boilerplate header/signature/clause
    indep_long = (
        f"{header}\n{clause} дополнительное правило для нового ведомства "
        + " ".join(f"независимоеслово{k}" for k in range(110))
        + f"\n{signature}"
    )
    # Positive control 1: long document hiding a verbatim 45-word rare paragraph (DF=1) behind boilerplate
    hidden_para_doc = (
        f"{header}\n{copied_para}\n"
        + " ".join(f"другойостаток{k}" for k in range(110))
        + f"\n{signature}"
    )
    # Positive control 2: long document sharing >=25% substantive 8-word shingles with learning[0] behind boilerplate
    shared_body = " ".join(f"уч0слово{k}" for k in range(40))
    subst_shingle_doc = (
        f"{header}\n{shared_body}\n"
        + " ".join(f"свежийтекст{k}" for k in range(70))
        + f"\n{signature}"
    )
    # Negative control 2: completely independent document sharing only a recurring entity name
    recurring_entity_doc = "Иван Петров обратился в Правительство Российской Федерации по вопросу расписания автобусов."

    index = real_data.NearDuplicateIndex(boilerplate_df=3)
    scan = real_data.ContaminationScan(boilerplate_df=3)
    for text in learning:
        index.add("ruslawod/training", text)
    for text in (indep_long, hidden_para_doc, subst_shingle_doc, recurring_entity_doc):
        scan.add(text)
    for text in learning:
        scan.scan("ruslawod/training", text)
    decisions = scan.complete()

    # Both NearDuplicateIndex and ContaminationScan must agree on every positive & negative control
    assert index.match(indep_long) in real_data.BOILERPLATE_KINDS
    assert decisions[real_data.ContaminationScan.key(indep_long)][0] in real_data.BOILERPLATE_KINDS
    assert index.match(hidden_para_doc) == "line_normalized"
    assert decisions[real_data.ContaminationScan.key(hidden_para_doc)][0] == "line_normalized"
    assert index.match(subst_shingle_doc) == "shingle_8_substantive"
    assert decisions[real_data.ContaminationScan.key(subst_shingle_doc)][0] == "shingle_8_substantive"
    assert index.match(recurring_entity_doc) is None
    assert real_data.ContaminationScan.key(recurring_entity_doc) not in decisions

    # In evaluate(), boilerplate-only documents are KEPT and counted; substantive/rare-paragraph ones are EXCLUDED
    item = {
        "id": "fixture", "language": "ru", "role": "development", "format": "conll",
        "sha256": "0" * 64, "labels": {"PER": "PERSON"},
        "annotation": {"method": "test", "coverage": "complete", "human_verified": True},
    }
    samples = [(i, (t, [])) for i, t in enumerate((indep_long, hidden_para_doc, subst_shingle_doc, recurring_entity_doc))]
    res = real_data.evaluate(item, b"", Detector(ner_model=None), set(), part="development",
                             mode="mixed", prepared_development=samples, contamination=decisions)
    assert res["samples"] == 2  # indep_long + recurring_entity_doc kept
    assert res["boilerplate_overlap_kept"] == 1
    assert res["excluded_duplicate_of_learning_data"] == 1  # hidden_para_doc
    assert res["excluded_near_duplicate_of_learning_data"] == 1  # subst_shingle_doc


def test_incomplete_truncated_or_empty_source_fails_closed_in_contamination_scan(tmp_path):
    import gzip

    # 1. Truncated gzip stream (kz_legal_ru) MUST fail closed (never report status="complete")
    rec = json.dumps({"ru": 'ТОО «Альфа» заключило официальный договор на поставку оборудования в городе Алматы.' * 2}) + "\n"
    whole = gzip.compress((rec * 3).encode("utf-8"))
    truncated = whole[:-12]
    kz_item = {"id": "kz-trunc", "format": "kz_legal_ru", "role": "training", "language": "ru",
               "sha256": hashlib.sha256(truncated).hexdigest()}
    scan = real_data.ContaminationScan()
    scan.add("Независимый текст для проверки сканирования на утечки.")
    scan.scan_source(kz_item, None, truncated)
    scan.complete()
    assert scan.state == "incomplete"
    assert len(scan.incomplete_sources) == 1
    assert any("truncated_stream=1" in issue for issue in scan.incomplete_sources[0]["issues"])
    with pytest.raises(SystemExit, match="incomplete"):
        scan.decisions()

    # 2. Non-empty source yielding zero samples MUST fail closed
    empty_item = {"id": "empty-conll", "format": "conll", "role": "training", "language": "en", "sha256": "0" * 64}
    scan2 = real_data.ContaminationScan()
    scan2.add("Independent test sentence.")
    scan2.scan_source(empty_item, None, b"\n\n   \n")
    scan2.complete()
    assert scan2.state == "incomplete"
    with pytest.raises(SystemExit, match="zero_samples_from_non_empty_source"):
        scan2.decisions()

    # 3. Cached receipt with truncated_stream or old scan version is rejected and never reused
    bad_cached = {
        "version": real_data.SCAN_VERSION, "fingerprint": "abc", "status": "complete",
        "sources": [{"owner": "kz/training", "complete": True, "issues": [], "parse_counts": {"truncated_stream": 1}}],
        "incomplete_sources": [], "decisions": {},
    }
    assert not real_data._cached_receipt_valid(bad_cached, "abc")
    old_v1 = {
        "version": "contamination-scan.v1", "fingerprint": "abc", "status": "complete",
        "sources": [{"owner": "x/training", "complete": True, "issues": [], "parse_counts": {}}],
        "incomplete_sources": [], "decisions": {},
    }
    assert not real_data._cached_receipt_valid(old_v1, "abc")


def test_exposed_handles_reclassified_held_out_and_reported_before_aliases():
    assert provenance.exposed("reported_before", "btc-twitter", {"btc-twitter/held_out"})
    assert provenance.exposed("held_out", "btc-twitter", {"btc-twitter/reported_before"})
    assert not provenance.exposed("development", "btc-twitter", {"btc-twitter/held_out"})


def test_production_scan_receipts_match_current_protected_parts():
    # An inherited verification can pass assessment while the child's own link is stale.
    fingerprint = provenance.protected_partitions_fingerprint()
    for model in MODELS["models"]:
        if model["status"] != "production" or "leakage_verification" not in model:
            continue
        verification = model["leakage_verification"]
        raw = (ROOT / verification["receipt"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == verification["receipt_sha256"], model["id"]
        report = json.loads(raw)
        assert report["protected_fingerprint"] == verification["protected_fingerprint"] == fingerprint, model["id"]
        assert report["scan"]["status"] == "complete" and not report["scan"]["incomplete_sources"]


def test_check_production_fails_on_stale_or_missing_leakage_verification():
    models = copy.deepcopy(MODELS)
    # The superseded Kazakh encoder relies on its register receipt because its corpus audit is stale.
    prod = next(m for m in models["models"] if m["id"] == "e5-small-kk-screen-c-ai-20261207")
    prod["status"] = "production"
    prod["leakage_verification"]["protected_fingerprint"] = "0" * 64
    problems = provenance.check_production(models)
    assert any("e5-small-kk-screen-c-ai-20261207" in p and "stale leakage verification" in p for p in problems)
    del prod["leakage_verification"]
    problems2 = provenance.check_production(models)
    # Without a register receipt the corpus's own (now stale) audit decides; with neither it is missing.
    assert any("e5-small-kk-screen-c-ai-20261207" in p and "stale leakage verification" in p for p in problems2)
    del prod["provenance"]["source"]["corpus"]["leakage_audit"]
    problems3 = provenance.check_production(models)
    assert any("e5-small-kk-screen-c-ai-20261207" in p and "missing leakage verification" in p for p in problems3)


def test_parity_blocks_unverified_or_contaminated_checkpoint(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "development.jsonl").write_text("", encoding="utf-8")
    c = _corpus()
    c["files"] = {"development.jsonl": provenance.file_sha256(data / "development.jsonl")}
    (data / provenance.FILE).write_text(json.dumps(c), encoding="utf-8")
    unverified_ckpt = _artifact(tmp_path / "unverified_onnx")
    args = type("Args", (), {"data": data, "out": tmp_path / "out", "checkpoint_dirs": [unverified_ckpt], "fuse": False})()
    with pytest.raises(SystemExit, match="parity blocked by checkpoint provenance gate"):
        train_transformer.parity(args)


def test_document_leakage_separates_boilerplate_headers_from_substantive_overlap():
    import annotation

    header = "ПРАВИТЕЛЬСТВО РОССИЙСКОЙ ФЕДЕРАЦИИ ПОСТАНОВЛЕНИЕ ОТ ДВАДЦАТОГО МАЯ"
    # 55 legacy docs sharing the same boilerplate header (> BOILERPLATE_SHINGLE_DF=50)
    legacy_samples = [
        (f"{header}\n" + " ".join(f"уч{i}слово{k}" for k in range(110)), [])
        for i in range(55)
    ]
    # Add one legacy doc with a unique 45-word paragraph
    unique_para = " ".join(f"уникальныйабзац{k}" for k in range(45))
    legacy_samples.append((f"{header}\n{unique_para}\n" + " ".join(f"конец{k}" for k in range(80)), []))

    def _doc(doc_id, segs):
        return annotation.Document(
            document_id=doc_id, source_group=f"grp-{doc_id}", source_record=f"{doc_id}.txt",
            source_sha256="0" * 64, domain="public-administration", language="ru",
            segments=tuple(annotation.Segment(str(i), s) for i, s in enumerate(segs)),
            targets=frozenset({"PERSON", "ORGANIZATION"}), mentions=(),
        )

    indep_doc = _doc("indep-1", [header, " ".join(f"свежееслово{k}" for k in range(110))])
    leaked_doc = _doc("leaked-1", [header, unique_para, " ".join(f"остаток{k}" for k in range(80))])
    doc_item = {"id": "ru-ref", "format": annotation.AGENT_FORMAT, "role": "reference"}
    legacy_item = {"id": "ruslawod-11", "format": "ruslawod", "role": "training"}

    blocked = real_data.document_leakage([
        (doc_item, [indep_doc, leaked_doc], ["reference", "reference"]),
        (legacy_item, legacy_samples, ["training"] * len(legacy_samples)),
    ])
    assert ("ru-ref", "reference", "indep-1") not in blocked
    assert ("ru-ref", "reference", "leaked-1") in blocked


def test_prepare_blocks_corrupt_truncated_source(tmp_path, monkeypatch):
    bad_item = {**DATASETS["kaznerd-train"], "id": "corrupt-train", "role": "training", "split": None}
    held = {**DATASETS["uner-ru-pud-test"]}

    def fake_load(cache):
        real_data.PARSE_COUNTS["corrupt-train"] = Counter({"truncated_stream": 1})
        return [
            (bad_item, [("Иван Петров приехал в город сегодня утром.", [(0, 11, "PERSON")])], ["training"]),
            (held, [("Независимый тестовый текст без совпадений.", [])], ["reported_before"]),
        ]

    monkeypatch.setattr(train_ner, "load", fake_load)
    try:
        with pytest.raises(SystemExit, match="corrupt-train: incomplete or corrupt source"):
            train_ner.prepare(tmp_path / "work", jsonl_only=True)
    finally:
        real_data.PARSE_COUNTS.pop("corrupt-train", None)


# contamination-scan.v3 controls ------------------------------------------------------------------

def _words_doc(prefix: str, count: int) -> str:
    return " ".join(f"{prefix}{k}" for k in range(count))


def _entity_doc():
    """A 300-word evaluated document whose 30-word middle sentence names a person (10 % of its words)."""
    before, after = _words_doc("evbefore", 135), _words_doc("evafter", 135)
    shared = "the applicant Ivor Quellstrom testified " + _words_doc("sharedfact", 25)
    text = f"{before}\n{shared}\n{after}"
    start = text.index("Ivor Quellstrom")
    return text, [(start, start + len("Ivor Quellstrom"), "PERSON")], shared


def test_entity_context_overlap_excludes_a_long_document_below_the_share_threshold():
    """Positive control: a verbatim name-bearing sentence hidden in a long document (<20 % overlap)."""
    text, spans, shared = _entity_doc()
    learning = f"{_words_doc('trainonly', 200)}\n{shared}\n{_words_doc('trainmore', 50)}"
    with_spans = real_data.ContaminationScan()
    with_spans.add(text, spans)
    with_spans.scan("train/training", learning)
    assert with_spans.complete()[real_data.ContaminationScan.key(text)][0] == "entity_context"
    assert real_data.excludes("entity_context")
    # The v2 policy kept it: the same overlap without the mention is reported as boilerplate only.
    without = real_data.ContaminationScan()
    without.add(text)
    without.scan("train/training", learning)
    assert without.complete()[real_data.ContaminationScan.key(text)][0] in real_data.BOILERPLATE_KINDS


def test_standard_language_without_mentions_and_recurring_formulas_stay_eligible():
    """Negative controls: independent documents sharing standard language are kept."""
    text, spans, _ = _entity_doc()
    standard = "the court reiterates that the requirements of article six apply in such proceedings " \
               "and the applicant must exhaust domestic remedies"
    long_text = f"{standard}\n{text}"
    long_spans = [(start + len(standard) + 1, end + len(standard) + 1, label) for start, end, label in spans]
    scan = real_data.ContaminationScan()
    scan.add(long_text, long_spans)
    scan.scan("train/training", f"{_words_doc('otherdoc', 120)}\n{standard}")
    decision = scan.complete()[real_data.ContaminationScan.key(long_text)][0]
    assert decision in real_data.BOILERPLATE_KINDS and not real_data.excludes(decision)
    # A name-bearing formula repeated in more than BOILERPLATE_SHINGLE_DF learning texts is a
    # recurring entity in a template (e.g. a Government agent), not a leaked document.
    _, _, shared = _entity_doc()
    formula = real_data.ContaminationScan()
    formula.add(text, spans)
    for index in range(real_data.BOILERPLATE_SHINGLE_DF + 1):
        formula.scan(f"train{index}/training", f"{_words_doc(f'judgment{index}x', 120)}\n{shared}")
    assert not real_data.excludes(formula.complete()[real_data.ContaminationScan.key(text)][0])
    # A name-bearing sentence shared by three learning texts is a recurring entity, not one related document.
    recurring = real_data.ContaminationScan()
    recurring.add(text, spans)
    for index in range(real_data.ENTITY_CONTEXT_MAX_DF + 1):
        recurring.scan(f"case{index}/training", f"{_words_doc(f'case{index}x', 120)}\n{shared}")
    assert not real_data.excludes(recurring.complete()[real_data.ContaminationScan.key(text)][0])
    # Dates, places and other annotated types are not evaluated categories.
    assert real_data.target_spans({"labels": {"PERSON": "PERSON"}}, [(0, 3, "DATETIME"), (4, 9, "PERSON")]) == [
        (4, 9, "PERSON")]


def test_whole_document_duplicate_is_never_masked_by_boilerplate():
    text, spans, _ = _entity_doc()
    scan = real_data.ContaminationScan()
    scan.add(text, spans)
    for index in range(real_data.BOILERPLATE_SHINGLE_DF + 1):
        scan.scan(f"noise{index}/training", f"{_words_doc(f'n{index}x', 20)}\n{text.splitlines()[0]}")
    scan.scan("copy/training", text.upper())
    assert scan.complete()[real_data.ContaminationScan.key(text)][0] == "normalized"


def test_learning_side_is_strict_while_evaluated_documents_get_the_share_rule():
    """A 30-word protected sentence inside a 300-word learning line leaves the corpus (v3)."""
    protected, _, shared = _entity_doc()
    index = real_data.NearDuplicateIndex()
    index.add("tab-echr-test/reported_before", protected)
    learning_line = f"{_words_doc('learnpre', 150)} {shared} {_words_doc('learnpost', 120)}"
    assert real_data.excludes(index.match(learning_line))
    assert not real_data.excludes(index.match(learning_line, relax_long_documents=True))


def test_unknown_leakage_kinds_fail_closed():
    assert real_data.excludes("a_kind_added_later")
    assert not real_data.excludes(None)
    assert not any(real_data.excludes(kind) for kind in real_data.BOILERPLATE_KINDS)
    assert set(real_data.SCAN_KINDS) == (real_data.DUPLICATE_KINDS | real_data.NEAR_DUPLICATE_KINDS
                                         | real_data.CONTEXT_KINDS | real_data.BOILERPLATE_KINDS | {"exact"})


def test_leakage_policy_has_one_owner_and_any_change_invalidates_verification(monkeypatch):
    policy = provenance.LEAKAGE_POLICY
    assert real_data.SCAN_VERSION == policy["scan_version"]
    assert real_data.BOILERPLATE_SHINGLE_DF == policy["boilerplate_shingle_df"]
    assert real_data.DOCUMENT_LINE_OVERLAP_SHARE == policy["document_line_overlap_share"]
    assert real_data.NEAR_DUPLICATE_JACCARD == policy["near_duplicate_jaccard"]
    current = provenance.protected_partitions_fingerprint()
    monkeypatch.setitem(provenance.LEAKAGE_POLICY, "document_line_overlap_share", 0.30)
    assert provenance.protected_partitions_fingerprint() != current
    monkeypatch.setitem(provenance.LEAKAGE_POLICY, "document_line_overlap_share", 0.20)
    assert provenance.protected_partitions_fingerprint() == current
    # The matching and parsing code is bound too; a listed definition that vanishes fails closed.
    provenance.leakage_code_digest.cache_clear()
    monkeypatch.setitem(provenance.LEAKAGE_CODE, "real_data.py", ("definition_that_does_not_exist",))
    with pytest.raises(provenance.ProvenanceError, match="definition_that_does_not_exist"):
        provenance.leakage_code_digest()
    monkeypatch.undo()
    provenance.leakage_code_digest.cache_clear()
    assert provenance.protected_partitions_fingerprint() == current


def test_leakage_code_digest_follows_the_matching_code(tmp_path, monkeypatch):
    evaluation = tmp_path / "evaluation"
    evaluation.mkdir()
    for name in ("real_data.py", "annotation.py"):
        shutil.copyfile(ROOT / "evaluation" / name, evaluation / name)
    monkeypatch.setattr(provenance, "ROOT", tmp_path)
    provenance.leakage_code_digest.cache_clear()
    before = provenance.leakage_code_digest()
    source = (evaluation / "real_data.py").read_text(encoding="utf-8")
    (evaluation / "real_data.py").write_text(source + "\n\ndef unrelated_helper():\n    return 1\n", encoding="utf-8")
    provenance.leakage_code_digest.cache_clear()
    assert provenance.leakage_code_digest() == before  # unrelated edits do not invalidate
    (evaluation / "real_data.py").write_text(
        source.replace("NEAR_DUPLICATE_CONTAINMENT:", "NEAR_DUPLICATE_CONTAINMENT * 1.0:", 1), encoding="utf-8")
    provenance.leakage_code_digest.cache_clear()
    assert provenance.leakage_code_digest() != before
    monkeypatch.undo()
    provenance.leakage_code_digest.cache_clear()


def test_incomplete_or_partially_parsed_sources_fail_closed():
    protected = {**DATASETS["uner-ru-pud-test"]}
    with pytest.raises(SystemExit, match="truncated_stream=1"):
        real_data.require_complete_source(protected, {"truncated_stream": 1}, 10, 100)
    with pytest.raises(SystemExit, match="zero_samples_from_non_empty_source"):
        real_data.require_complete_source(protected, {}, 0, 100)
    with pytest.raises(SystemExit, match="parsed_samples=999!=1000"):
        real_data.require_complete_source({**protected, "parsed_samples": 1000}, {}, 999, 100)
    quarantined = DATASETS["kz-legal-corpus-kk"]
    assert real_data.require_complete_source(quarantined, {"truncated_stream": 1}, quarantined["parsed_samples"],
                                             100) == ["truncated_stream=1"]
    with pytest.raises(SystemExit, match="cannot hold protected parts"):
        real_data.require_complete_source({**quarantined, "role": "reported_before"}, {}, 5, 100)
    # A parser that silently yields fewer samples than pinned stops every caller of registered_samples.
    item = {**DATASETS["wnut17-test"], "parsed_samples": 3}
    data = "a O\nb O\n\nc O\n\n".encode("utf-8")
    with pytest.raises(SystemExit, match="parsed_samples=2!=3"):
        real_data.registered_samples(item, data)


def test_every_registered_dataset_pins_its_parsed_sample_count():
    for item in DATASETS.values():
        assert isinstance(item.get("parsed_samples"), int) and item["parsed_samples"] > 0, item["id"]


def test_document_leakage_blocks_a_mention_shared_with_legacy_text_below_the_share_threshold():
    import annotation

    text, spans, shared = _entity_doc()
    lines = text.split("\n")
    start = text.index("Ivor Quellstrom") - len(lines[0]) - 1
    doc = annotation.Document(
        document_id="ctx-1", source_group="grp-ctx-1", source_record="ctx-1.txt", source_sha256="0" * 64,
        domain="public-administration", language="ru",
        segments=tuple(annotation.Segment(str(i), line) for i, line in enumerate(lines)),
        targets=frozenset({"PERSON"}),
        mentions=((1, start, start + len("Ivor Quellstrom"), "PERSON", None),))
    assert tuple(doc)[1] == spans
    item = {"id": "ru-ref", "format": annotation.AGENT_FORMAT, "role": "reference", "labels": {"PERSON": "PERSON"}}
    legacy = ({"id": "legacy", "format": "ruslawod", "role": "training"},
              [(f"{_words_doc('legacyonly', 150)}\n{shared}", [])], ["training"])
    assert real_data.document_leakage([(item, [doc], ["reference"]), legacy]) == {("ru-ref", "reference", "ctx-1")}
    assert real_data.document_leakage([(item, [doc], ["reference"]), legacy], entity_context=False) == set()


def test_scan_audit_reports_inventory_before_and_after_and_no_text(monkeypatch):
    def conll(lines):
        return "\n\n".join("\n".join(f"{w}\t{t}" for w, t in line) for line in lines).encode("utf-8")

    _, _, shared = _entity_doc()
    leaked = [(w, "O") for w in shared.split()]
    leaked[2:4] = [("Ivor", "B-PER"), ("Quellstrom", "I-PER")]
    long_test = [(w, "O") for w in _words_doc("fresh", 120).split()] + leaked + \
        [(w, "O") for w in _words_doc("tail", 140).split()]
    test_data = conll([long_test, [(w, "O") for w in "a short clean test sentence here".split()]])
    train_data = conll([[(w, "O") for w in (_words_doc("trainonly", 150) + " " + shared).split()]])
    test = {"id": "fixture-test", "format": "conll", "role": "reported_before", "language": "en",
            "labels": {"PER": "PERSON"}, "sha256": hashlib.sha256(test_data).hexdigest(),
            "annotation": {"method": "fixture", "coverage": "complete", "human_verified": True}}
    train = {**test, "id": "fixture-train", "role": "training", "sha256": hashlib.sha256(train_data).hexdigest()}
    monkeypatch.setattr(real_data, "fetch", lambda item, cache, storage=None:
                        test_data if item["id"] == "fixture-test" else train_data)
    receipt = real_data.scan_audit({"datasets": [test, train]}, None)
    row = receipt["parts"]["fixture-test/reported_before"]
    # conll lines carry no newline, so the 300-word test text is one line: its shared shingles hold
    # the mention, and only the v3 entity-context rule excludes it.
    assert row["samples"] == 2 and row["excluded_entity_context"] == 1 and row["clean"] == 1
    assert row["eligible"] == 1 and row["eligible_v2_policy"] == 2
    assert {entry["id"]: entry["parsed_samples"] for entry in receipt["inventory"]} == {
        "fixture-test": 2, "fixture-train": 1}
    assert receipt["scan_version"] == "contamination-scan.v3" and receipt["scan"]["status"] == "complete"
    assert "Quellstrom" not in json.dumps(receipt, ensure_ascii=False)


def test_lineage_inventory_verifies_storage_checkpoints_and_flags_protected_learning(tmp_path):
    checkpoints = tmp_path / "models" / "checkpoints"
    clean = _artifact(checkpoints / "clean-run")
    provenance.stamp(clean, _trained())
    tampered = _artifact(checkpoints / "tampered-run")
    provenance.stamp(tampered, _trained())
    (tampered / "model.bin").write_bytes(b"changed")
    contaminated = _artifact(checkpoints / "contaminated-run")
    corpus = _corpus()
    corpus["datasets"].append({"id": "kaznerd-test", "sha256": DATASETS["kaznerd-test"]["sha256"],
                               "deployable_training": False,
                               "parts": {"training": 3, "development": 0, "auxiliary": 0}})
    provenance.stamp(contaminated, provenance.derive("train", source=None, corpus=corpus))
    _artifact(checkpoints / "no-record")
    journal = tmp_path / "experiments" / "study" / "optuna.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text('{"op": 0}\n{"op": 1}\n', encoding="utf-8")
    receipt = provenance.inventory(tmp_path)
    rows = {row["directory"]: row for row in receipt["checkpoints"]}
    assert rows["clean-run"]["embedded_record"] == "verified" and rows["clean-run"]["learned_protected_parts"] == []
    assert rows["tampered-run"]["embedded_record"].startswith("invalid")
    assert rows["no-record"]["embedded_record"] == "absent"
    assert rows["contaminated-run"]["ancestry_status"] == "confirmed_contaminated"
    assert rows["contaminated-run"]["learned_protected_parts"] == ["kaznerd-test/training"]
    assert rows["contaminated-run"]["deployable"] is False
    assert receipt["optuna_journals"][0]["records"] == 2
    production = {row["id"]: row for row in receipt["models"] if row["status"] == "production"}
    assert set(production) == {
        "e5-small-person-v6-expanded-20261213",
        "e5-small-l12-kk-org-v15-20261222",
        "e5-small-person-v8-prec-20261216",
        "xlmr-base-l12-org-v20-20261225",
    }


def test_registered_ancestry_never_claims_more_than_the_evidence():
    """A registered ancestry status is either recomputed from the register or read from a verified
    embedded record in persistent storage (`provenance.py inventory`); never asserted by hand."""
    receipt = provenance.inventory(None)
    recomputed = {row["id"]: row["recomputed_ancestry_status"] for row in receipt["models"]}
    for model in MODELS["models"]:
        assert model["ancestry_evidence"] == "register" or model["ancestry_evidence"].startswith(
            "embedded:models/checkpoints/"), model["id"]
        if model["ancestry_evidence"] == "register":
            assert model["ancestry_status"] == recomputed[model["id"]], model["id"]
    production = {row["id"]: row for row in receipt["models"] if row["status"] == "production"}
    assert production["e5-small-l12-kk-org-v15-20261222"]["learned_protected_parts"] == []
    assert production["e5-small-person-v8-prec-20261216"]["learned_protected_parts"] == []


def test_shipped_model_attributions_follow_the_register():
    notices = (ROOT / "src/privacyguard/THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8").splitlines()
    for model in MODELS["models"]:
        if model["status"] == "production":
            assert f"{model['id']} ({model['artifact_licence']})" in notices
            for line in model["notices"]:
                if line.startswith("attribution:"):
                    assert line.removeprefix("attribution:") in notices


def test_model_and_dataset_registers_enforce_consistency():
    """Automated consistency checks across evaluation/models.json, evaluation/datasets.json,
    and src/privacyguard/detection_ner.py (QR-01, QR-11, QR-14)."""
    from privacyguard import detection_ner as ner

    valid_ancestry = {
        "verified_independent_from_scratch",
        "unverifiable_external_pretraining",
        "confirmed_contaminated",
        "unverifiable_ancestry",
    }
    for model in MODELS["models"]:
        assert model.get("ancestry_status") in valid_ancestry, (model["id"], model.get("ancestry_status"))

    for item in DATASETS.values():
        qr = (item.get("annotation") or {}).get("quality_report")
        if qr:
            assert (ROOT / qr).is_file(), (item["id"], qr)

    current_fp = provenance.protected_partitions_fingerprint()
    expected_thresholds = {
        ner.MODEL_DIR.relative_to(ROOT).as_posix(): ner.MODEL_THRESHOLD,
        ner.ORG_MODEL_DIR.relative_to(ROOT).as_posix(): ner.ORG_MODEL_THRESHOLD,
        ner.PERSON_MODEL_DIR.relative_to(ROOT).as_posix(): ner.PERSON_MODEL_THRESHOLD,
        ner.KK_PERSON_MODEL_DIR.relative_to(ROOT).as_posix(): ner.PERSON_MODEL_THRESHOLD,
    }
    for model in MODELS["models"]:
        if model["status"] != "production":
            continue
        lv = model.get("leakage_verification") or {}
        assert lv.get("protected_fingerprint") == current_fp, model["id"]
        receipt_rel = lv.get("receipt")
        assert receipt_rel and (ROOT / receipt_rel).is_file(), (model["id"], receipt_rel)
        if lv.get("receipt_sha256"):
            assert provenance.file_sha256(ROOT / receipt_rel) == lv["receipt_sha256"], model["id"]
        repo_arts = [a for a in model.get("artifacts", ()) if a.get("location") == "repository"]
        if repo_arts and isinstance(model.get("threshold"), dict):
            path = repo_arts[0]["path"]
            assert model["threshold"] == expected_thresholds[path], (model["id"], path)


def test_qualification_receipt_validator_flags_v19_historical_defects():
    """Verify validate_qualification_receipt catches modified trees, stale/non-deployable lineage,
    version/policy drift, and mismatched model digests on historical V19 receipts."""
    v19_ref = json.loads(
        (ROOT / "docs/quality/ml/v19-multilingual-20261223/confirm-v19-ref.json").read_text(encoding="utf-8")
    )
    problems = provenance.validate_qualification_receipt(
        v19_ref, expected_version="1.38.0", expected_policy="detection.v38"
    )
    joined = "\n".join(problems)
    assert "package version mismatch" in joined
    assert "policy version mismatch" in joined
    assert "src_modified" in joined
    assert "not deployable" in joined
    assert "not fresh" in joined
    assert "not matched by lineage.models" in joined
