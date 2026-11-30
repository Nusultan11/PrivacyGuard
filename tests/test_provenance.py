"""Model provenance and deployment eligibility (QR-01, QR-07, QR-14) and Russian distant labels (E2 only).

Fixtures are synthetic and test behaviour, never recognition quality (QR-02).
"""

import copy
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


def _corpus(purpose="deployment", datasets=("kaznerd-train",), partial=()):
    entries = [{"id": name, "sha256": DATASETS[name]["sha256"], "deployable_training": True,
                "parts": {"training": 5, "development": 0, "auxiliary": 0}} for name in datasets]
    entries += [{"id": name, "sha256": DATASETS[name]["sha256"], "deployable_training": True,
                 "parts": {"training": 0, "development": 0, "auxiliary": 5}} for name in partial]
    return {"schema": provenance.SCHEMA, "stage": "corpus", "purpose": purpose, "files": {}, "datasets": entries}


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
    production = next(model for model in models["models"] if model["id"] == "spacy-k50")
    production["provenance"]["corpus"]["purpose"] = "research"
    assert any("research-only" in problem for problem in provenance.check_production(models))
    models = copy.deepcopy(MODELS)
    production = next(model for model in models["models"] if model["id"] == "spacy-k50")
    production["provenance"]["artifact"]["sha256"] = "0" * 64
    assert any("not bound" in problem for problem in provenance.check_production(models))
    models = copy.deepcopy(MODELS)
    del next(model for model in models["models"] if model["id"] == "spacy-ner-v2")["provenance"]
    assert any("provenance missing" in problem for problem in provenance.check_production(models))


def test_share_alike_lineage_requires_licence_and_notices_on_the_production_model():
    models = copy.deepcopy(MODELS)
    production = next(model for model in models["models"] if model["id"] == "spacy-k50")
    production["provenance"]["corpus"]["datasets"].append(
        {"id": "wikiner-ru-wp3", "sha256": DATASETS["wikiner-ru-wp3"]["sha256"], "parts": {"training": 1}})
    problems = provenance.check_production(models)
    assert any("CC BY-SA 4.0" in problem for problem in problems)
    assert any("missing notice attribution:WikiNER" in problem for problem in problems)
    production["artifact_licence"] = "CC BY-SA 4.0"
    production["notices"] = DATASETS["wikiner-ru-wp3"]["obligations"][:2]
    assert provenance.check_production(models) == []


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
    assert "factrueval-2016/reported_before" in shipped["exposure"]


def test_candidate_without_provenance_is_never_an_independent_qualification(tmp_path):
    candidate = _artifact(tmp_path / "candidate")
    origin = real_data.lineage("candidate", candidate)
    assert not origin["known"] and not origin["deployable"] and origin["reasons"] == ["provenance missing"]
    provenance.stamp(candidate, _trained(purpose="research"))
    origin = real_data.lineage("candidate", candidate)
    assert origin["known"] and not origin["deployable"] and "kaznerd-train/training" in origin["exposure"]


def _spacy_source(tmp_path: Path, record: dict | None) -> tuple[Path, Path]:
    """A copy of the shipped pipeline as a training output, with a development corpus for packaging."""
    import spacy
    from spacy.tokens import DocBin

    work = tmp_path / "work"
    source = work / "output" / "model-best"
    shutil.copytree(MODEL_DIR, source)
    nlp = spacy.load(source)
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
    work, source = _spacy_source(tmp_path, provenance.derive(
        "continue", source=provenance.registered(model_digest(MODEL_DIR)), corpus=_corpus()))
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
    assert record["stage"] == "continue" and record["source"]["model"] == "spacy-ner-v2"
    assert provenance.assess(provenance.load(tmp_path / "out" / "output" / "model-best"))["deployable"]
    (data / "training.spacy").write_bytes(b"changed")
    record = train_ner.train(tmp_path / "out2", data, 0, [], include_partial=False)
    assert not provenance.assess(record)["deployable"]  # corpus changed after preparation


def test_transformer_checkpoint_records_corpus_base_model_and_partial_labels(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("training.jsonl", "development.jsonl", "auxiliary.jsonl"):
        (data / name).write_text("", encoding="utf-8")
    (data / provenance.FILE).write_text(json.dumps(_corpus(partial=("wikiner-ru-wp3",))), encoding="utf-8")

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

    partial = {**DATASETS["wikiner-ru-wp3"], "id": "partial-fixture"}
    held = {**DATASETS["uner-ru-pud-test"]}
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
    assert provenance.assess(None)["exposure"] == {"training": [], "development": []}
