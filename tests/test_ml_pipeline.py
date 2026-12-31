"""ML lifecycle tooling: register, partitions, leakage control, decoding, Kaggle packaging (E2 only).

Fixtures are synthetic and test behaviour, never recognition quality (QR-02).
"""

import bz2
import hashlib
import io
import json
import re
import sys
import tarfile
import zipfile
from collections import Counter
from pathlib import Path

import numpy
import pytest
import spacy

import kaggle_run
import kk_org_gate
import annotation
import colab_run
import onnx_ner
import real_data
import train_ner
import train_transformer

ROOT = Path(__file__).resolve().parents[1]

SPLIT = {"role": "split", "split": {"training": 70, "development": 15, "held_out": 15}}


def _texts(count: int) -> list[tuple[str, list]]:
    return [(f"Образец номер {index} про погоду и дорогу в городе с рекой {index * 7}", []) for index in range(count)]


def test_register_parts_are_valid_and_split_entries_name_their_roles():
    registry = real_data.load_registry()
    for item in registry["datasets"]:
        assert set(real_data.parts(item)) <= real_data.EVALUATION_ROLES | real_data.LEARNING_ROLES | real_data.REFERENCE_ROLES
        if item["role"] == "split":
            assert sum(item["split"].values()) == 100
        for digest in item.get("contaminated_for", ()):
            assert re.fullmatch("[0-9a-f]{64}", digest)
    # Every split corpus used before the ML cycle after 1.2.0 is marked contaminated for the shipped model.
    assert all(item.get("contaminated_for") for item in registry["datasets"] if item["role"] == "split")


def test_partition_is_deterministic_order_free_and_close_to_the_shares():
    samples = _texts(3000)
    roles = real_data.partition(SPLIT, samples)
    reverse = real_data.partition(SPLIT, samples[::-1])[::-1]
    assert roles == reverse
    shares = {role: roles.count(role) / len(roles) for role in SPLIT["split"]}
    assert abs(shares["training"] - 0.70) < 0.04 and abs(shares["held_out"] - 0.15) < 0.04


def test_near_duplicates_never_cross_parts():
    base = "Пресс служба сообщила что совещание по вопросам бюджета пройдёт в среду утром в здании"
    samples = _texts(400) + [(base, []), (base.upper() + "!", []), (base + " снова", [])]
    roles = real_data.partition(SPLIT, samples)
    assert len(set(roles[-3:])) == 1


def test_official_split_keeps_its_role():
    assert real_data.partition({"role": "held_out"}, _texts(5)) == ["held_out"] * 5


def test_factrueval_keeps_original_test_and_near_duplicates_out_of_learning():
    item = next(item for item in real_data.load_registry()["datasets"] if item["id"] == "factrueval-2016")
    item = {key: value for key, value in item.items() if key != "parsed_samples"}  # fixture bytes
    demo_text = next(text for text, _ in _texts(50) if real_data.partition(SPLIT, [(text, [])]) == ["training"])
    shared = "one two three four five six seven eight nine ten"
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for part, name, data in (("devset", "eligible", demo_text), ("devset", "related", shared + " before"),
                                 ("testset", "reserved", shared + " after")):
            for extension, body in (("txt", data), ("spans", ""), ("objects", "")):
                archive.writestr(f"release/{part}/{name}.{extension}", body)
    samples = real_data.registered_samples(item, payload.getvalue())
    assert [sample.source_part for sample in samples] == ["devset", "devset", "testset"]
    assert real_data.partition(item, samples) == ["training", "reported_before", "reported_before"]
    assert list(real_data.test_parts(item)) == ["reported_before"]
    assert real_data._contaminated(item, ["7cc5b442e41d686852d17d387fc82575bc2246f432e9fe34fa88194f9718cc14"])


def test_kazakh_legal_chunks_exclude_reserved_acts_and_label_from_rules(monkeypatch):
    monkeypatch.setattr(real_data, "load_registry", lambda: {"datasets": [], "acquisition_candidates": [
        {"id": real_data.KK_LEGAL_CANDIDATE, "reserved_records": ["V22ZZ0000001", "V2200000002"]}]})
    url = "https://adilet.zan.kz/kaz/docs/"
    body = ("Заңына сәйкес, Арал аудандық мәслихаты ШЕШТІ:Осы шешім он күн өткен соң қолданысқа енгізіледі."
            "\nАудандық мәслихат хатшысы Р. Абеуов қол қойды.")
    rows = [  # synthetic acts: two chunks of an eligible act, a reserved act, a local act of its region,
        # a reserved national act and an act about awards
        {"source": url + "V23XX0000010", "chunk_id": 1, "doc_id": "Туралы", "text": "Бұл сөйлем белгісіз мәтін болып қалады."},
        {"source": url + "V23XX0000010", "chunk_id": 0, "doc_id": "Туралы", "text": body},
        {"source": url + "V22ZZ0000001", "chunk_id": 0, "doc_id": "Туралы", "text": body},
        {"source": url + "V19ZZ0000003", "chunk_id": 0, "doc_id": "Туралы", "text": body},
        {"source": url + "V2200000002", "chunk_id": 0, "doc_id": "Туралы", "text": body},
        {"source": url + "V21YY0000004", "chunk_id": 0, "doc_id": "Марапаттау туралы", "text": body},
    ]
    samples = list(real_data.parse_kk_legal_chunks(json.dumps(rows, ensure_ascii=False).encode("utf-8")))
    counts = real_data.PARSE_COUNTS["kk_legal_chunks"]
    assert (counts["acts"], counts["acts_used"], counts["acts_reserved_for_evaluation"],
            counts["acts_excluded_private_subject"]) == (5, 1, 3, 1)
    labelled = {text[start:end]: label for text, spans in samples for start, end, label in spans}
    assert labelled == {"Арал аудандық мәслихаты": "ORG", "Р. Абеуов": "PER"}
    assert len(samples) == 3 and sum(not spans for _, spans in samples) == 1  # unlabelled text stays (partial)


def test_kazakh_legal_learning_selection_replaces_the_region_heuristic(monkeypatch, tmp_path):
    """A pinned cohort-disjoint learning selection excludes exactly its acts and sentences: regions of reserved
    acts are no longer excluded wholesale, an excluded sentence is not replaced, and a selection module that
    differs from its registered SHA-256 stops parsing (heldout_cohort.py kk-learning-select decides)."""
    url = "https://adilet.zan.kz/kaz/docs/"
    first, second = "Аудандық мәслихат хатшысы Р. Абеуов қол қойды.", "Осы шешім он күн өткен соң қолданысқа енгізіледі."
    rows = [{"source": url + code, "chunk_id": 0, "doc_id": "Туралы", "text": first + chr(10) + second}
            for code in ("V22ZZ0000001", "V19ZZ0000003", "V19ZZ0000004", "V23XX0000010")]
    data = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    candidate = {"id": real_data.KK_LEGAL_CANDIDATE, "reserved_records": ["V22ZZ0000001"]}
    monkeypatch.setattr(real_data, "load_registry", lambda: {"datasets": [], "acquisition_candidates": [candidate]})
    assert real_data.kk_legal_exclusions() == (frozenset({"V22ZZ0000001"}), True, frozenset())
    assert {code for code, _, _ in real_data.kk_legal_sentences(data, frozenset({"V22ZZ0000001"}))} == {"V23XX0000010"}
    module = tmp_path / "evaluation" / "kk_legal_selection.py"
    module.parent.mkdir()
    module.write_text(f"EXCLUDED_RECORDS = frozenset({{'V19ZZ0000004'}})\n"
                      f"EXCLUDED_SENTENCES = frozenset({{'{real_data.kk_sentence_key(second)}'}})\n", encoding="utf-8")
    monkeypatch.setattr(real_data, "ROOT", tmp_path)
    candidate["learning_selection"] = {"module_sha256": hashlib.sha256(module.read_bytes()).hexdigest()}
    excluded, regions, sentences = real_data.kk_legal_exclusions()
    assert excluded == {"V22ZZ0000001", "V19ZZ0000004"} and regions is False and len(sentences) == 1
    texts = [text for text, _ in real_data.parse_kk_legal_chunks(data)]
    counts = real_data.PARSE_COUNTS["kk_legal_chunks"]
    assert (counts["acts_used"], counts["acts_reserved_for_evaluation"], counts["sentences_excluded_for_leakage"]) == (2, 2, 2)
    assert texts == [first, first]
    candidate["learning_selection"]["module_sha256"] = "0" * 64
    with pytest.raises(SystemExit):
        real_data.kk_legal_exclusions()


def test_short_learning_line_equal_to_a_test_text_is_excluded():
    test_item = {"id": "t", "role": "held_out"}
    loaded = [(test_item, [("Нурлан Абенов приехал.", [])], ["held_out"])]
    shingles, keys = train_ner.test_index(loaded)
    assert real_data.normalized("нурлан  абенов приехал") in keys
    assert not real_data.leaked("Нурлан Абенов приехал", shingles)  # the shingle check alone misses it


def test_trim_removes_blank_and_format_characters_only():
    text = " Нурлан​ "
    assert train_ner._trim(text, 0, len(text)) == (1, 7)


def test_conll_parser_aligns_tokens_and_spans():
    data = "Нурлан\tB-person\nАбенов\tI-person\nиз\tO\nKaspi\tB-corporation\n\nok\tO\n".encode()
    samples = list(real_data.parse_conll(data))
    text, spans = samples[0]
    assert [text[s:e] for s, e, _ in spans] == ["Нурлан Абенов", "Kaspi"]
    assert len(samples) == 2


def _probabilities(tags):
    rows = numpy.full((len(tags), len(onnx_ner.LABELS)), 0.01)
    for row, tag in enumerate(tags):
        rows[row, onnx_ner.LABELS.index(tag)] = 0.94
    return rows


def test_decoding_covers_whole_inflected_words_and_trims_blanks():
    text = "Видел Нурланды вчера"
    offsets = [(0, 5), (6, 10), (10, 14), (15, 20)]
    spans = onnx_ner.decode_window(text, offsets, _probabilities(["O", "B-PERSON", "O", "O"]))
    assert [(text[s:e], c) for s, e, c, _ in spans] == [("Нурланды", "PERSON")]


def test_decoding_drops_separators_at_the_edges_of_a_mention():
    # The tokenizer gives a comma or bracket after a name its own token; tagged I-PERSON, it used
    # to end up in the label («Айгерим Сапарова,» in the installed window).
    text = "Менеджер Айгерим Сапарова, телефон"
    offsets = [(9, 16), (17, 25), (25, 26), (27, 34)]
    spans = onnx_ner.decode_window(text, offsets, _probabilities(["B-PERSON", "I-PERSON", "I-PERSON", "O"]))
    assert [text[s:e] for s, e, *_ in spans] == ["Айгерим Сапарова"]
    text = "Иванов И.И.; John Smith:"
    offsets = [(0, 6), (7, 9), (9, 11), (11, 12), (13, 17), (18, 23), (23, 24)]
    tags = ["B-PERSON", "I-PERSON", "I-PERSON", "I-PERSON", "B-PERSON", "I-PERSON", "I-PERSON"]
    spans = onnx_ner.decode_window(text, offsets, _probabilities(tags))
    assert [text[s:e] for s, e, *_ in spans] == ["Иванов И.И.", "John Smith"]


@pytest.mark.parametrize(("text", "offsets", "tags", "expected"), [
    # QA-1.22: a closing quote kept in the name cut an Excel formula's string literal, so a real
    # workbook could not be protected in its own format; an opening bracket broke a sentence.
    ('&"Кузнецов Сергей"', [(0, 2), (2, 10), (11, 17), (17, 18)], "OBII", "Кузнецов Сергей"),
    ('="Кузнецов Сергей"', [(0, 1), (1, 10), (11, 17), (17, 18)], "OBII", "Кузнецов Сергей"),
    ("иванов иван (строчными)", [(0, 6), (7, 11), (12, 13), (13, 22)], "BIIO", "иванов иван"),
    ("[Сапарова Айгерим] уволен", [(0, 9), (10, 17), (17, 18), (19, 25)], "BIIO", "Сапарова Айгерим"),
    # A pair inside the mention is part of the name.
    ("ТОО «Береке Агро» сообщает", [(0, 3), (4, 11), (12, 16), (16, 17), (18, 26)], "BIIIO", "ТОО «Береке Агро»"),
    ("Mr. O'Neil-Smith (CFO)", [(4, 10), (10, 16), (17, 22)], "BIO", "O'Neil-Smith"),
    ("K. Smith", [(0, 1), (1, 2), (3, 8)], "BOO", "K"),  # a one-letter mention stays
])
def test_decoding_drops_brackets_and_quotes_without_their_pair(text, offsets, tags, expected):
    tags = [{"B": "B-PERSON", "I": "I-PERSON", "O": "O"}[tag] for tag in tags]
    spans = onnx_ner.decode_window(text, offsets, _probabilities(tags))
    assert [text[s:e] for s, e, *_ in spans] == [expected]


def test_decoding_starts_a_new_mention_when_the_category_changes():
    text = "Иван Kaspi"
    offsets = [(0, 4), (5, 10)]
    spans = onnx_ner.decode_window(text, offsets, _probabilities(["B-PERSON", "I-ORGANIZATION"]))
    assert [c for *_, c, _ in spans] == ["PERSON", "ORGANIZATION"]


def test_window_merge_unites_overlapping_mentions_of_one_category():
    merged = onnx_ner.merge_spans([(0, 6, "PERSON", 0.7), (3, 10, "PERSON", 0.9), (3, 10, "LOCATION", 0.8)])
    assert merged == [(0, 10, "PERSON", 0.9), (3, 10, "LOCATION", 0.8)]


def test_kaggle_source_archive_holds_code_and_source_record_only():
    data, source = kaggle_run.build_archive()
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        names = archive.getnames()
        record = json.loads(archive.extractfile("SOURCE.json").read())
    assert record == source and re.fullmatch("[0-9a-f]{40}", source["commit"])
    assert "src/privacyguard/detection.py" in names and "evaluation/datasets.json" in names
    allowed_receipts = {
        (entry.get("leakage_verification") or {}).get("receipt")
        for entry in json.loads((ROOT / "evaluation/models.json").read_text(encoding="utf-8")).get("models", ())
    } - {None}
    assert not any(
        n.startswith((".", "tests/"))
        or (n.startswith("docs/") and n not in allowed_receipts)
        or n.endswith((".db", ".json.lock"))
        for n in names if n != "SOURCE.json"
    )


def test_kaggle_corpus_bundle_omits_packaged_model_files():
    data, source = kaggle_run.build_archive(data_only=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        names = archive.getnames()
        assert json.loads(archive.extractfile("SOURCE.json").read()) == source
    assert {"src/privacyguard/detection.py", "evaluation/datasets.json", "evaluation/train_ner.py"} <= set(names)
    assert not any(name.startswith("src/privacyguard/models/") for name in names)
    assert kaggle_run.build_archive(data_only=True)[0] == data  # reproducible; the packaged models only add files


def test_kaggle_archive_can_ship_a_baseline_detector_without_models():
    data, source = kaggle_run.build_archive(data_only=True, baseline="HEAD")  # a shallow CI checkout has no parent commit
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        names = archive.getnames()
        recorded = json.loads(archive.extractfile("baseline/BASELINE.json").read())
    assert recorded == source["baseline"] and re.fullmatch("[0-9a-f]{40}", recorded["commit"])
    assert "baseline/src/privacyguard/detection.py" in names
    assert not any(name.startswith("baseline/src/privacyguard/models/") for name in names)
    with pytest.raises(SystemExit, match="not a commit"):
        kaggle_run.build_archive(baseline="no-such-ref")


def test_kaggle_source_is_an_immutable_dataset_per_archive(monkeypatch, tmp_path):
    calls = []
    ready = set()

    def kaggle(*args, check=True, timeout=900):
        calls.append(args[:2])
        if args[1] == "status":
            return "ready" if args[2] in ready else "404 not found"
        assert args[1] == "create"  # never a new version of a shared dataset
        folder = Path(args[args.index("-p") + 1])
        meta = json.loads((folder / "dataset-metadata.json").read_text(encoding="utf-8"))
        ready.add(meta["id"])
        return ""

    monkeypatch.setattr(kaggle_run, "_kaggle", kaggle)
    monkeypatch.setattr(kaggle_run.time, "sleep", lambda s: None)
    first = kaggle_run.upload_source(tmp_path, "user", b"archive one")
    assert first == f"user/{kaggle_run.source_dataset(hashlib.sha256(b'archive one').hexdigest())}"
    assert kaggle_run.upload_source(tmp_path, "user", b"archive one") == first  # reused, not uploaded
    assert calls.count(("datasets", "create")) == 1
    assert kaggle_run.upload_source(tmp_path, "user", b"archive two") != first


def test_kaggle_artifact_needs_provenance_and_is_a_reproducible_tar(monkeypatch, tmp_path):
    import provenance

    created = []

    def kaggle(*args, check=True, timeout=900):
        if args[1] == "status":
            return "ready" if created else "404 not found"
        staging = Path(args[args.index("-p") + 1])
        created.append((staging, next(staging.glob("artifact-*.bin")).read_bytes()))
        return ""

    monkeypatch.setattr(kaggle_run, "_kaggle", kaggle)
    monkeypatch.setattr(kaggle_run.time, "sleep", lambda s: None)
    folder = tmp_path / "candidate"
    (folder / "sub").mkdir(parents=True)
    (folder / "model.onnx").write_bytes(b"weights")
    (folder / "sub" / "labels.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(provenance, "require_parent_integrity", lambda *a, **k: (_ for _ in ()).throw(
        provenance.ProvenanceError("missing provenance.json")))
    with pytest.raises(SystemExit, match="provenance"):
        kaggle_run.upload_artifacts(tmp_path / "work", "user", [folder])
    assert not created
    monkeypatch.setattr(provenance, "require_parent_integrity", lambda *a, **k: {})
    references, digests = kaggle_run.upload_artifacts(tmp_path / "work", "user", [folder])
    assert references == [f"user/pg-artifact-{digests['candidate'][:20]}"] and len(created) == 1
    staging, tar = created[0]
    assert not staging.exists()
    assert hashlib.sha256(tar).hexdigest() == digests["candidate"]
    with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
        assert sorted(archive.getnames()) == ["model.onnx", "sub/labels.json"]
    assert kaggle_run.upload_artifacts(tmp_path / "work", "user", [folder])[1] == digests  # reproducible, reused
    assert len(created) == 1
    script = kaggle_run.RUNNER.format(expected="e", command=["x", "@ART/candidate/model.onnx"], pip=[],
                                      archive="a", private={}, artifacts=digests)
    assert f"ARTIFACTS = {digests!r}" in script and '.replace("@ART/", "/kaggle/temp/artifacts/")' in script


def test_real_data_baseline_scores_on_a_paired_candidate_cohort(monkeypatch, tmp_path):
    output, candidate = tmp_path / "paired.json", tmp_path / "cand"
    candidate.mkdir()
    monkeypatch.setattr(sys, "argv", ["real_data.py", "--split", "development", "--output", str(output),
                                      "--paired-with", str(candidate)])
    monkeypatch.setattr(real_data, "resolve_storage_root", lambda *a, **k: None)
    monkeypatch.setattr(real_data, "load_registry", lambda: {"datasets": [], "not_evaluated": [], "excluded": []})
    monkeypatch.setattr(real_data, "repository_shingles", lambda: set())
    monkeypatch.setattr(real_data, "model_digest", lambda path: "c" * 64)
    seen = []

    def lineage(ner, path=None, **kwargs):
        seen.append((ner, kwargs))
        if ner == "packaged":
            return {"known": True, "exposure": ["base-train"]}
        return {"known": True, "exposure": ["cand-train"], "models": ["cand"], "reasons": []}

    monkeypatch.setattr(real_data, "lineage", lineage)
    assert real_data.main() == 0
    assert seen[1] == (str(candidate), {"beside_packaged": True})
    assert json.loads(output.read_text(encoding="utf-8"))["paired_with"] == [
        {"model": "cand", "sha256": "c" * 64, "models": ["cand"]}]
    monkeypatch.setattr(real_data, "lineage", lambda ner, path=None, **k: (
        {"known": True, "exposure": []} if ner == "packaged" else {"known": False, "reasons": ["missing"]}))
    with pytest.raises(SystemExit, match="unknown lineage"):
        real_data.main()


def test_real_data_cli_reports_packaged_models(monkeypatch, tmp_path):
    output = tmp_path / "packaged.json"
    monkeypatch.setattr(sys, "argv", ["real_data.py", "--split", "development", "--output", str(output)])
    monkeypatch.setattr(real_data, "resolve_storage_root", lambda *a, **k: None)
    monkeypatch.setattr(real_data, "load_registry", lambda: {"datasets": [], "not_evaluated": [], "excluded": []})
    monkeypatch.setattr(real_data, "repository_shingles", lambda: set())
    monkeypatch.setattr(real_data, "lineage", lambda *a: {"known": True, "exposure": []})

    assert real_data.main() == 0
    ner = json.loads(output.read_text(encoding="utf-8"))["ner"]
    assert ner["model"] == "packaged"
    assert set(ner["models"]) == {real_data.MODEL_SHA256, real_data.PERSON_MODEL_SHA256, real_data.KK_PERSON_MODEL_SHA256, real_data.ORG_MODEL_SHA256}


def test_kaggle_runner_refuses_a_work_folder_inside_the_repository():
    with pytest.raises(SystemExit, match="outside the repository"):
        kaggle_run.run("x", ["python"], gpu=False, sources=[], timeout=None, fetch="x", work_root=ROOT / "tmp",
                       extra_pip=[])


def test_kaggle_runner_never_replaces_an_existing_job_unless_asked(monkeypatch, tmp_path):
    monkeypatch.setattr(kaggle_run, "_user", lambda: "someone")
    monkeypatch.setattr(kaggle_run, "_exists", lambda kernel: kernel == "someone/privacyguard-train")
    with pytest.raises(SystemExit, match="already exists"):
        kaggle_run.run("train", ["python"], gpu=False, sources=[], timeout=None, fetch="x", work_root=tmp_path,
                       extra_pip=[])


@pytest.mark.parametrize("matching_source", [True, False])
def test_kaggle_collection_binds_version_and_source(monkeypatch, tmp_path, matching_source):
    work = tmp_path / "example"
    work.mkdir()
    (work / "pushed.json").write_text(json.dumps({
        "job": "example", "kernel": "privacyguard-example", "version": 2,
        "started": 0, "source_archive_sha256": "a" * 64,
    }), encoding="utf-8")

    def kaggle(*args, check=True):
        assert args[:1] == ("kernels",)
        assert args[2] == "user/privacyguard-example/2"
        if args[1] == "status":
            return 'user/privacyguard-example/2 has status "KernelWorkerStatus.COMPLETE"'
        destination = Path(args[args.index("-p") + 1])
        destination.mkdir(exist_ok=True)
        if args[1] == "output":
            assert re.search(args[args.index("--file-pattern") + 1], "environment.json")
            runtime = {"source_sha256": ("a" if matching_source else "b") * 64, "exit_code": 0}
            (destination / "environment.json").write_text(json.dumps(runtime), encoding="utf-8")
        else:
            assert args[1] == "pull"
            (destination / "kernel-metadata.json").write_text("{}", encoding="utf-8")
        return ""

    monkeypatch.setattr(kaggle_run, "_kaggle", kaggle)
    monkeypatch.setattr(kaggle_run, "_user", lambda: "user")
    receipt = work / "output-v2" / "kaggle-receipt.json"
    if matching_source:
        assert kaggle_run.collect("example", r"metrics\.json$", tmp_path) == receipt.parent
        assert json.loads(receipt.read_text(encoding="utf-8"))["version"] == 2
    else:
        with pytest.raises(SystemExit, match="runtime receipt does not match"):
            kaggle_run.collect("example", r"metrics\.json$", tmp_path)
        assert not receipt.exists()


def test_kaggle_runner_pins_detection_packages_from_the_product_lock():
    pins = kaggle_run._pins()
    assert all(re.fullmatch(r"[a-z-]+==\S+", pin) for pin in pins) and any(p.startswith("spacy==") for p in pins)


def test_budget_quotas_are_equal_capped_and_pass_unused_quota_on():
    assert real_data.quotas({"small": 100, "mid": 4000, "big": 50000}, 10000) == {"small": 100, "mid": 4000,
                                                                                    "big": 5900}
    assert sum(real_data.quotas({"a": 9000, "b": 9000, "c": 9000}, 10000).values()) == 10000
    assert real_data.quotas({"a": 10, "b": 20}, 10000) == {"a": 10, "b": 20}


def test_training_limits_scale_independently_across_any_language():
    sizes = {"kazakh": 120000, "russian": 380000, "mixed": 20, "french": 1500}
    languages = {"kazakh": "kk", "russian": "ru", "mixed": "mixed", "french": "fr"}
    assert real_data.allocate(sizes, languages, real_data.training_budget(None)) == sizes
    limits = real_data.training_budget(["ru=220000", "fr=200", "mixed=3"])
    assert real_data.allocate(sizes, languages, limits) == {
        "kazakh": 120000, "russian": 220000, "mixed": 3, "french": 200}
    for broken in (["kk=0"], ["kk=-1"], ["kk=many"], ["ru=3", "ru=4"]):
        with pytest.raises(SystemExit):
            real_data.training_budget(broken)


def test_training_budget_caps_each_language_without_passing_quota_on():
    sizes = {"kk": 50000, "ru": 2000, "en-a": 9000, "en-b": 9000}
    languages = {"kk": "kk", "ru": "ru", "en-a": "en", "en-b": "en"}
    limits = real_data.allocate(sizes, languages, {"kk": 10000, "ru": 10000, "en": 10000})
    assert limits == {"kk": 10000, "ru": 2000, "en-a": 5000, "en-b": 5000}


def test_budget_selection_is_reproducible_order_free_and_bounded():
    rows = [text for text, _ in _texts(500)]
    chosen = real_data.budgeted(rows, 50)
    assert len(chosen) == 50 and set(chosen) == set(real_data.budgeted(rows[::-1], 50))
    assert real_data.budgeted(rows[:10], 50) == rows[:10]


def test_kaggle_cli_takes_the_command_only_after_the_separator(monkeypatch):
    calls = []
    monkeypatch.setattr(kaggle_run, "collect", lambda *a: calls.append(("collect", a[0])))
    monkeypatch.setattr(kaggle_run, "run", lambda job, command, **k: calls.append(("run", job, command)))
    for argv in (["audit", "--collect"], ["audit", "--gpu", "--", "python", "--collect"]):
        monkeypatch.setattr(sys, "argv", ["kaggle_run.py", *argv])
        kaggle_run.main()
    assert calls == [("collect", "audit"), ("run", "audit", ["python", "--collect"])]
    monkeypatch.setattr(sys, "argv", ["kaggle_run.py", "audit", "--collect", "--", "python"])
    with pytest.raises(SystemExit):
        kaggle_run.main()


def test_budget_is_shared_by_language_before_corpora():
    sizes = {"kk": 50000, "ru": 2000, "en-a": 9000, "en-b": 9000, "en-c": 9000}
    languages = {"kk": "kk", "ru": "ru", "en-a": "en", "en-b": "en", "en-c": "en"}
    limits = real_data.allocate(sizes, languages, 10000)
    assert limits["ru"] == 2000 and limits["kk"] == 4000 and sum(limits.values()) == 10000
    assert limits["en-a"] + limits["en-b"] + limits["en-c"] == 4000


def test_candidate_scopes_select_kazakh_cyrillic_or_all_text():
    from types import SimpleNamespace

    from privacyguard.detection_ner import KAZAKH_LETTERS

    def reads(scope, text):
        return onnx_ner.OnnxNerModel.applies_to(SimpleNamespace(scope=scope, _kazakh=KAZAKH_LETTERS), text)

    assert [reads("kazakh", t) for t in ("Қазақ", "Иван", "John")] == [True, False, False]
    assert [reads("cyrillic", t) for t in ("Қазақ", "Иван", "John")] == [True, True, False]
    assert [reads("all", t) for t in ("Иван", "John", "123")] == [True, True, False]


def test_detector_accepts_the_onnx_candidate_adapter():
    from privacyguard.detection import Detector

    model = object.__new__(onnx_ner.OnnxNerModel)
    model.sha256, model.scope, model.entities = "0" * 64, "all", frozenset({"PERSON", "ORGANIZATION"})
    detector = Detector(ner_model=model)
    assert detector.ner_model_sha256 == "0" * 64


def _stub_candidate(predict):
    """An OnnxNerModel without a model file: `predict` is replaced, the prefetch route is real."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from presidio_analyzer.nlp_engine import NlpArtifacts

    from privacyguard.detection_ner import KAZAKH_LETTERS

    model = object.__new__(onnx_ner.OnnxNerModel)
    model.sha256, model.scope, model.entities = "0" * 64, "all", frozenset({"PERSON"})
    model._labels, model._threshold, model._kazakh, model._artifacts = {"PERSON": "PERSON"}, 0.0, KAZAKH_LETTERS, NlpArtifacts
    model._local = threading.local()
    model._executor = ThreadPoolExecutor(max_workers=1)
    model.predict = predict
    return model


def _mentions(artifacts):
    return [(e.label_, e.start_char, e.end_char, score) for e, score in zip(artifacts.entities, artifacts.scores)]


def test_background_prefetch_gives_the_results_of_single_predictions():
    calls = []

    def predict(texts):
        calls.append(list(texts))
        return [[(0, len(text.split()[0]), "PERSON", 0.5 + len(text) / 100)] for text in texts]

    model = _stub_candidate(predict)
    texts = [f"Имя{index} текст" for index in range(40)] + ["123", "Имя0 текст"]
    model.prefetch(texts)
    read = [text for text in texts if model.applies_to(text)]  # the detector asks only for these
    found = [_mentions(model.artifacts(text)) for text in read]
    model.release()
    # Unique in-scope texts in document order, PREFETCH_TEXTS at a time; "123" has no letter.
    assert [len(step) for step in calls] == [16, 16, 8] and calls[0][0] == "Имя0 текст"
    assert found == [_mentions(model._make(predict([text])[0])) for text in read]


def test_failed_background_step_blocks_every_affected_segment_without_retry():
    calls = []

    def predict(texts):
        calls.append(len(texts))
        raise RuntimeError("inference failed")

    model = _stub_candidate(predict)
    model.prefetch(["Имя один", "Имя два"])
    with pytest.raises(RuntimeError):
        model.artifacts("Имя один")
    with pytest.raises(RuntimeError):
        model.artifacts("Имя два")
    assert calls == [2]
    model.release()


def test_release_cancels_pending_background_steps():
    import threading

    gate, seen = threading.Event(), []

    def predict(texts):
        gate.wait(5)
        seen.append(len(texts))
        return [[] for _ in texts]

    model = _stub_candidate(predict)
    model.prefetch([f"Имя{index}" for index in range(64)])
    model.release()
    gate.set()
    model._executor.shutdown(wait=True)
    assert len(seen) <= 1 and model._local.steps == {}


def test_inference_batches_bound_padding_and_size():
    lengths = sorted([3, 4, 4, 5, 40, 41, 44, 200] + [256] * 12 + [10] * 70)
    windows = [(n, i, None) for i, n in enumerate(lengths)]
    batches = list(onnx_ner._batches(windows))
    assert [w for batch in batches for w in batch] == windows  # order kept, nothing lost
    for batch in batches:
        sizes = [w[0] for w in batch]
        padded = len(sizes) * max(sizes)
        assert padded <= 1024
        assert len(batch) <= onnx_ner.BATCH and padded - sum(sizes) <= onnx_ner.PADDING * padded


def test_transformer_model_fails_closed_before_reading_an_unverified_directory(tmp_path):
    from privacyguard.detection_ner import NerModelError, model_digest
    from onnx_ner import OnnxNerModel

    labels = {"PERSON": "PERSON"}
    with pytest.raises(NerModelError, match="NER_MODEL_MISSING"):
        OnnxNerModel(tmp_path / "absent", "0" * 64, labels=labels)
    (tmp_path / "labels.json").write_text('{"labels": [], "pad_token_id": 1}', encoding="utf-8")
    with pytest.raises(NerModelError, match="NER_MODEL_INTEGRITY"):
        OnnxNerModel(tmp_path, "0" * 64, labels=labels)
    # A verified directory whose files cannot be loaded (no model, wrong labels) is invalid, never empty.
    with pytest.raises(NerModelError, match="NER_MODEL_INVALID"):
        OnnxNerModel(tmp_path, model_digest(tmp_path), labels=labels)
    for options in ({"scope": "everything"}, {"threads": 0}, {"labels": {}}, {"labels": {"DATE": "PERSON"}}):
        with pytest.raises(NerModelError, match="NER_MODEL_INVALID"):
            OnnxNerModel(tmp_path, model_digest(tmp_path), **{"labels": labels, **options})


def test_vocabulary_pruning_keeps_latin_cyrillic_and_special_pieces_with_remapped_ids():
    import train_transformer

    vocab = [["<s>", 0.0], ["<pad>", 0.0], ["</s>", 0.0], ["<unk>", 0.0], ["▁Нур", -1.0], ["中", -2.0],
             ["▁John", -3.0], ["ә", -4.0], ["ا", -5.0], ["42,", -6.0], ["<mask>", 0.0]]
    tokenizer = {"model": {"type": "Unigram", "unk_id": 3, "vocab": vocab},
                 "added_tokens": [{"id": 0, "content": "<s>"}, {"id": 10, "content": "<mask>"}],
                 "post_processor": {"type": "RobertaProcessing", "sep": ["</s>", 2], "cls": ["<s>", 0]}}
    pruned, keep = train_transformer.prune_vocabulary(tokenizer)
    assert keep == [0, 1, 2, 3, 4, 6, 7, 9, 10]
    assert [piece for piece, _ in pruned["model"]["vocab"]][-1] == "<mask>" and pruned["added_tokens"][1]["id"] == 8
    assert pruned["post_processor"]["sep"] == ["</s>", 2] and pruned["model"]["unk_id"] == 3
    assert len(tokenizer["model"]["vocab"]) == 11  # the input is not modified


def test_paired_bootstrap_needs_the_same_samples_and_measures_the_difference():
    import paired_bootstrap

    base = [[1, 1, 1, 1, 1], [1, 0, 0, 0, 0], [0, 1, 0, 0, 0]] * 20
    better = [[1, 1, 1, 1, 1], [1, 1, 1, 1, 1], [0, 0, 0, 0, 0]] * 20
    same = paired_bootstrap.compare(base, base, resamples=200, seed=0)
    assert same["f1_difference_95ci"] == [0.0, 0.0]
    gain = paired_bootstrap.compare(base, better, resamples=200, seed=0)
    assert gain["candidate"]["f1"] == 1.0 and gain["f1_difference_95ci"][0] > 0
    with pytest.raises(ValueError):
        paired_bootstrap.compare(base, better[:-1], resamples=10, seed=0)


def test_bootstrap_validates_denominators_and_counts_and_is_reproducible():
    import paired_bootstrap as bootstrap

    base = [[3, 1, 1, 1, 1, 1, 2, 1], [0] * 8]
    result = bootstrap.compare(base, base, 120, 42)
    assert result == bootstrap.compare(base, base, 120, 42)
    assert result["candidate"]["document_zero_leakage"] == 0.5
    assert 0 < result["valid_diff_resamples"]["precision"] < 120
    assert result["valid_diff_resamples"] == result["valid_candidate_resamples"]
    assert result["candidate_95ci"]["document_zero_leakage"] == [0.5, 0.5]
    for rows in ([], [[3, -1, 1, 1, 1], [0] * 5], [[3, 1, 1, 1, 1, 1, 1, 1], [0] * 8],
                 [[3, 1, 1, 1, 4, 1, 2, 1], [0] * 8]):
        with pytest.raises(ValueError):
            bootstrap.compare(base, rows, 20, 1)
    with pytest.raises(ValueError):
        bootstrap.compare(base, base, 0, 1)


def test_bootstrap_cli_rejects_mismatched_cohorts_and_reports_removed_false_positives(tmp_path, monkeypatch):
    import paired_bootstrap

    old, new, out = (tmp_path / f"{name}.json" for name in ("old", "new", "comparison"))
    part = {"dataset": "fixture", "part": "development", "sha256": "0" * 64, "bootstrap_unit": "sample",
            "scored_positions_sha256": "1" * 64, "per_sample": {"PERSON": [[0, 1, 0, 0, 0]]}}
    report = {"ner": {}, "results": [part]}
    old.write_text(json.dumps(report))
    part["per_sample"]["PERSON"] = [[0] * 5]
    new.write_text(json.dumps(report))
    monkeypatch.setattr(sys, "argv", ["paired_bootstrap", str(old), str(new), "--output", str(out)])
    paired_bootstrap.main()
    assert "PERSON" in json.loads(out.read_text())["parts"]["fixture/development"]
    part["scored_positions_sha256"] = "2" * 64
    new.write_text(json.dumps(report))
    with pytest.raises(SystemExit, match="frozen cohort"):
        paired_bootstrap.main()


def test_span_index_matches_naive_nested_half_open_intervals():
    import random

    rng = random.Random(17)
    for n in (0, 1, 20, 100):
        spans = [(a, rng.randrange(a + 1, 51)) for a in rng.choices(range(50), k=n)]
        index = real_data._SpanIndex(spans)
        assert index.characters == len({k for a, b in spans for k in range(a, b)})
        for s in range(51):
            for e in range(s + 1, 52):
                assert index.covers(s, e) == any(a <= s and e <= b for a, b in spans)
                assert index.overlaps(s, e) == any(a < e and s < b for a, b in spans)
    assert not real_data._SpanIndex([(0, 3), (3, 5)]).covers(1, 5)


def test_model_register_is_traceable_and_promotes_nothing():
    from privacyguard.detection_ner import KK_PERSON_MODEL_SHA256, MODEL_SHA256, ORG_MODEL_SHA256, PERSON_MODEL_SHA256

    register = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    ids = {model["id"] for model in register["models"]}
    datasets = {item["id"] for item in real_data.load_registry()["datasets"]}
    production = [model for model in register["models"] if model["status"] == "production"]
    shipped = {artifact["digest"] for model in production for artifact in model["artifacts"]
               if artifact["location"] == "repository"}
    assert shipped == {KK_PERSON_MODEL_SHA256, MODEL_SHA256, PERSON_MODEL_SHA256, ORG_MODEL_SHA256}
    for model in register["models"]:
        assert model["status"] in {"production", "superseded", "rejected", "not_preserved"}, model["id"]
        assert model["parent"] is None or model["parent"] in ids
        assert set(model["exposure"]) == {"training", "development", "test"} and model["result"] and model["reuse"]
        assert all(part.split("/")[0] in datasets for part in model["exposure"]["test"]), model["id"]
        for artifact in model["artifacts"]:
            if artifact["location"] == "persistent storage":
                assert re.fullmatch("[0-9a-f]{64}", artifact["sha256"]) and artifact["path"].startswith("models/")
            if artifact["location"] == "repository":
                assert (ROOT / artifact["path"]).is_dir()


def test_spacy_training_can_continue_from_a_saved_spacy_pipeline(tmp_path):
    import spacy
    from spacy.util import load_config, load_model_from_config

    base = tmp_path / "base-spacy"
    nlp_base = spacy.blank("xx")
    nlp_base.add_pipe("tok2vec")
    nlp_base.add_pipe("ner")
    nlp_base.initialize()
    nlp_base.to_disk(base)
    config = train_ner.continued_config(ROOT / "evaluation" / "ner" / "config.cfg", base, tmp_path / "c.cfg")
    nlp = load_model_from_config(load_config(config, overrides={"paths.train": "t", "paths.dev": "d"}),
                                 auto_fill=True)
    text = "Нұрлан Әбенов Алматыда тұрады, ал Айгүл Серікқызы Астанада."
    entities = lambda pipeline: [(e.start_char, e.end_char, e.label_) for e in pipeline(text).ents]
    assert entities(nlp) == entities(spacy.load(base))


def test_prepared_corpus_audit_reports_groups_without_text(tmp_path):
    import data_audit

    def write(role, rows):
        (tmp_path / f"{role}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                                                encoding="utf-8")

    write("training", [{"dataset": "a", "language": "kk", "domain": "news", "text": "Айгүл Серікқызы келді", "spans": [[0, 15, "PERSON"]]},
                       {"dataset": "b", "language": "en", "text": "Acme Ltd hired Bob", "spans": [[0, 8, "ORGANIZATION"]]}])
    write("development", [{"dataset": "a", "language": "kk", "text": "Айгүл Серікқызы кетті", "spans": [[0, 15, "PERSON"]]}])
    report = data_audit.corpus_audit(tmp_path)
    groups = report["roles"]["training"]["groups"]
    assert report["roles"]["training"]["samples"] == 2 and groups["language:kk"]["exploration"]["mentions"] == {"PERSON": 1}
    assert groups["domain:news"]["samples"] == 1 and groups["domain:news"]["integrity"] == {}
    assert report["roles"]["development"]["groups"]["dataset:a"]["exploration"]["mentions_seen_in_training"] == {"PERSON": 1.0}
    assert "Айгүл" not in json.dumps(report, ensure_ascii=False)


def test_error_analysis_counts_without_text(tmp_path):
    import error_analysis

    rows = [{"dataset": "fixture", "language": "ru", "text": "ФИО: Иванов Иван Иванович работает в ТОО «Ромашка».",
             "spans": [[5, 25, "PERSON"], [37, 50, "ORGANIZATION"]]},
            {"dataset": "fixture", "language": "en", "text": "Nothing to see here.", "spans": []}]
    for name in ("training", "development"):
        with open(tmp_path / f"{name}.jsonl", "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n")
    groups = error_analysis.analyze(tmp_path, error_analysis._detector("none", None, {})[0])
    person = groups["dataset:fixture"]["PERSON"]
    assert person["gold_seen"] == 1 and sum(v for k, v in person.items() if k.startswith(("exact_", "overlap_",
                                                                                             "missed_seen", "other_"))) == 1
    rendered = json.dumps(groups, ensure_ascii=False)
    assert "Иванов" not in rendered and "Ромашка" not in rendered


def test_organization_candidate_keeps_packaged_person_and_kazakh_organization_models():
    from privacyguard.detection_ner import NerModel, packaged_model

    packaged_person, packaged_org = packaged_model()
    candidate = object.__new__(NerModel)
    candidate.entities = frozenset({"ORGANIZATION"})
    candidate.scope = "non_kazakh"
    candidate.sha256 = "candidate"
    org, person = real_data.beside_packaged_models(candidate)
    assert person is packaged_person
    assert org._models == (packaged_org, candidate)


def test_organization_selection_weights_languages_and_penalizes_low_precision():
    import types
    import train_transformer

    high = {"gold": 2, "f1": 0.8, "precision": 0.9, "protected_fully": 0.8}
    low = {"gold": 2, "f1": 0.6, "precision": 0.75, "protected_fully": 0.8}
    metrics = {"ru": {"ORGANIZATION": low, "PERSON": high},
               "en1": {"ORGANIZATION": high}, "en2": {"ORGANIZATION": high}}
    languages = {"ru": "ru", "en1": "en", "en2": "en"}
    params = {"objective_category": "ORGANIZATION", "objective_languages": ["ru", "en"],
              "precision_floor": 0.85, "privacy_weight": 0.25}
    assert train_transformer.selection_objective(metrics, languages, params) == pytest.approx(0.625)
    with pytest.raises(ValueError, match="no gold mentions for kk"):
        train_transformer.selection_objective(metrics, languages, {**params, "objective_languages": ["kk"]})
    args_a = types.SimpleNamespace(model="m", revision="r", include_partial=False, max_epochs=3,
                                   objective_dataset=None, no_label_smoothing=True,
                                   objective_category="ORGANIZATION", objective_languages=["ru", "en"],
                                   precision_floor=0.85, privacy_weight=0.25, objective_threshold=0.0)
    args_b = types.SimpleNamespace(**{**vars(args_a), "objective_threshold": 0.85})
    assert train_transformer._study_fingerprint("prov", args_a, repeat=4, pweight=0.15, max_partial=1500) != (
        train_transformer._study_fingerprint("prov", args_b, repeat=4, pweight=0.15, max_partial=1500)
    )


def test_kaggle_status_ignores_status_words_in_the_kernel_name():
    assert not kaggle_run.finished('user/privacyguard-errors-6c has status "KernelWorkerStatus.RUNNING"'.lower())
    assert kaggle_run.finished('user/privacyguard-errors-6c has status "KernelWorkerStatus.ERROR"'.lower())
    assert kaggle_run.finished('user/privacyguard-train has status "kernelworkerstatus.complete"')
    assert not kaggle_run.finished("")


def test_kaggle_default_fetch_keeps_aggregates_and_never_trained_pipelines():
    fetch = re.compile(kaggle_run.FETCH)
    for kept in ("dev/dev-none.json", "environment.json", "audit/data-audit-lengths.png", "x.log",
                 "corpus/prepare-receipt.json"):
        assert fetch.search(kept), kept
    for dropped in ("output/model-best/vocab/strings.json", "output/model-best/meta.json",
                    "output/model-last/config.json", "corpus-k50000/training.jsonl",
                    "package/ner/vocab/strings.json"):
        assert not fetch.search(dropped), dropped


def test_held_out_share_of_a_split_is_not_counted_as_seen_text(monkeypatch):
    lines = [f"sample number {i} about something else entirely" for i in range(200)]
    data = "\n\n".join(f"{line.split()[0]}\tO\n" + "\n".join(f"{w}\tO" for w in line.split()[1:]) for line in lines)
    item = {"id": "fixture", "format": "conll", "role": "split", "split": {"training": 70, "held_out": 30},
            "language": "en", "labels": {}, "sha256": "x"}
    monkeypatch.setattr(real_data, "fetch", lambda item, cache, storage=None: data.encode("utf-8"))
    samples = real_data.dataset_samples(item, data.encode("utf-8"))
    roles = real_data.partition(item, samples)
    held = {real_data.normalized(text) for (text, _), role in zip(samples, roles) if role == "held_out"}
    assert held
    held_texts = [text for (text, _), role in zip(samples, roles) if role == "held_out"]
    decisions, receipt = real_data.contamination_decisions({"datasets": [item]}, held_texts, None)
    assert receipt["status"] == "complete" and receipt["sources"][0]["owner"] == "fixture/training"
    assert not any(kind in real_data.DUPLICATE_KINDS for kind, _ in decisions.values())
    seen, _ = real_data.contamination_decisions({"datasets": [{**item, "contaminated_for": ["m"]}]}, held_texts,
                                                None, digests=["m"])
    assert {kind for kind, _ in seen.values()} == {"exact"} and len(seen) == len(set(held_texts))
    references = real_data.reference_texts({"datasets": [{**item, "contaminated_for": ["m"]}]}, None, digests=["m"])
    assert references == {"fixture": held}


def _document(**overrides):
    return {
        "document_id": "fixture-1", "source_group": "series-1", "source_record": "original-1",
        "source_sha256": annotation.digest(b"fixture source"), "domain": "fixture", "language": "mixed",
        "segments": ["🙂 Qora called", "Qora left"], **overrides,
    }


def _document_item(**overrides):
    return {"id": "fixture-docs", "format": annotation.FORMAT, "labels": {"PERSON": "PERSON"},
            "role": "held_out", "language": "mixed", "domain": "fixture", "sha256": "0" * 64, "real": True,
            "licence": "fixture", "deployable_training": True,
            "annotation": {"method": "manual review", "coverage": "complete", "human_verified": True}, **overrides}


def _document_release(doc, mentions=(), release_format=annotation.FORMAT):
    return annotation.encode({"format": release_format, "categories": ["PERSON"],
                              "document": doc, "mentions": mentions})


@pytest.mark.parametrize("role, duplicate, published, independent", [
    ("held_out", False, False, True), ("held_out", True, False, False),
    ("reported_before", False, False, False), ("held_out", False, True, False),
])
def test_document_scoring_cli_requires_scored_held_out_data_for_independence(
        monkeypatch, tmp_path, role, duplicate, published, independent):
    item = _document_item(role=role, language="ru", labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"})
    if published:
        item["reported_in"] = "docs/quality/previous.json"
    person, company = "Тестов Т.Т.", 'ООО «Проверка»'
    doc = _document(language="ru", segments=[person, company])
    data = annotation.encode({"format": annotation.FORMAT, "categories": sorted(item["labels"]),
                              "document": doc, "mentions": [[0, 0, len(person), "PERSON", 1],
                                                            [1, 0, len(company), "ORGANIZATION", None]]})
    legacy = {"id": "legacy", "format": "conll", "role": "training", "language": "ru", "labels": {}}
    learning = f"{person}\tO\n".encode("utf-8")
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["real_data.py", "--only", item["id"], "--ner", "none",
                                      "--language-mode", "mixed", "--output", str(output)])
    monkeypatch.setattr(real_data, "resolve_storage_root", lambda *a, **k: None)
    monkeypatch.setattr(real_data, "load_registry", lambda: {
        "datasets": [item, legacy] if duplicate else [item], "not_evaluated": [], "excluded": [],
    })
    monkeypatch.setattr(real_data, "fetch", lambda entry, *a, **k: data if entry == item else learning)
    monkeypatch.setattr(real_data, "repository_shingles", lambda: set())

    assert real_data.main() == 0
    rendered = output.read_text(encoding="utf-8")
    report = json.loads(rendered)
    result, = report["results"]
    assert report["lineage"]["independent_qualification"] is independent
    assert report["lineage"]["independent_datasets"] == ([item["id"]] if independent else [])
    assert result["samples"] == int(not duplicate)
    assert result["excluded_document_leakage"] == int(duplicate)
    for metrics in result["metrics"].values():
        assert metrics["gold"] == int(not duplicate)
        assert {"exact", "overlap", "protected_fully", "wilson_95ci"} <= metrics.keys()
    assert result["metrics"].keys() == item["labels"].keys()
    assert all(value not in rendered for value in (person, company, doc["document_id"], doc["source_group"]))


def test_annotation_review_assembles_only_complete_adjudicated_hash_pinned_sources(monkeypatch, tmp_path, capsys):
    original = tmp_path / "original-1"
    original.write_bytes(b"fixture source")
    inventory = tmp_path / "inventory.json"
    inventory.write_bytes(annotation.encode({
        "format": annotation.FORMAT, "categories": ["PERSON"], "documents": [_document()]}))
    source_hash = annotation.digest(inventory.read_bytes())

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["annotation.py", str(inventory), *(str(arg) for arg in args)])
        return annotation.main()

    first, second, third, rights, output = (tmp_path / name for name in ("first", "second", "third", "rights", "out"))
    assert run("review-template", "reviewer-a", first) == 0
    assert run("review-template", "reviewer-b", second) == 0
    args = ("assemble", first, second, output, "--rights", rights, "--raw", tmp_path)
    assert run(*args) == 2
    assert "INCOMPLETE_REVIEW" in capsys.readouterr().err
    reviewed = [[0, 2, 6, "PERSON", 17, "Qora"], [1, 0, 4, "PERSON", 17, "Qora"]]
    for path, anns in ((first, reviewed), (second, reviewed[:1])):
        record = json.loads(path.read_bytes())
        record["documents"]["fixture-1"] = {"complete": True, "mentions": anns}
        path.write_bytes(annotation.encode(record))
    assert run(*args) == 2
    assert "ADJUDICATION_REQUIRED" in capsys.readouterr().err
    assert run("compare", first, second, third) == 0
    assert set(json.loads(third.read_bytes())["documents"]) == {"fixture-1"}
    record = json.loads(first.read_bytes())
    record["reviewer"] = "reviewer-c"
    third.write_bytes(annotation.encode(record))
    rights.write_bytes(annotation.encode({
        "inventory_sha256": source_hash, "status": "approved_public_redistribution",
        "content_terms": "https://example.org/text", "annotation_terms": "https://example.org/annotations",
        "review_record": "https://example.org/decision"}))
    resolved = (*args, "--adjudication", third)
    original.write_bytes(b"changed")
    assert run(*resolved) == 2 and not output.exists()
    assert "SOURCE_CHECKSUM_MISMATCH" in capsys.readouterr().err
    original.write_bytes(b"fixture source")
    assert run(*resolved) == 0
    result = output.read_bytes()
    assert result == _document_release(_document(), [row[:4] + [1] for row in reviewed])
    assert "Qora" not in capsys.readouterr().out
    assert run(*resolved) == 2 and output.read_bytes() == result


@pytest.mark.parametrize("change, error", [
    ((0, 1, 6, "PERSON", 1, " Qora"), "INVALID_BOUNDARY"),
    ((0, 2, 6, "PERSON", 1, "Wrong"), "SURFACE_MISMATCH"),
    ((0, True, 6, "PERSON", 1, "Qora"), "INVALID_OFFSET"),
    ((0, 2, 6, "OTHER", 1, "Qora"), "UNDECLARED_CATEGORY"),
])
def test_annotation_offsets_and_invalid_metadata_fail_without_text(change, error):
    doc, = real_data.registered_samples(_document_item(), _document_release(_document()))
    with pytest.raises(annotation.AnnotationError, match=f"^{error}$"):
        annotation.mentions(doc, [list(change)], with_surface=True)


def test_document_group_partitions_and_cross_registry_leakage():
    item = _document_item(**SPLIT)
    data = (_document_release(_document()) +
            _document_release(_document(document_id="fixture-2", source_record="original-2",
                                        source_sha256="1" * 64, segments=["different text"])))
    docs = real_data.registered_samples(item, data)
    roles = real_data.partition(item, docs)
    assert roles[0] == roles[1]
    assert real_data.partition(item, docs[::-1]) == roles[::-1]
    historical = {"id": "past-test", "format": "conll"}
    past = (historical, [("Qora left", [])], ["reported_before"])
    # Evaluation and development documents matching past text are excluded whole; training documents
    # lose only the matching lines during preparation.
    for role in ("development", "held_out"):
        assert real_data.document_leakage([(item, docs, [role] * 2), past]) == {(item["id"], role, "fixture-1")}
    assert real_data.document_leakage([(item, docs, ["training"] * 2), past]) == set()
    second = {**item, "id": "second"}
    assert len(real_data.document_leakage([(item, docs[:1], ["training"]), (second, docs[1:], ["held_out"])])) == 2


def test_release_families_and_whole_source_digests_keep_text_level_leakage_checks():
    whole_source = "7" * 64
    first = _document(source_sha256=whole_source, segments=["Первый документ про Qora"])
    other = _document(document_id="fixture-2", source_group="series-2", source_record="original-2",
                      source_sha256=whole_source, segments=["Совсем другой текст"])
    source = {"id": "source-file", "format": "conll", "sha256": whole_source}
    v1 = _document_item(id="v1", role="training", release_family="fam")
    v2 = _document_item(id="v2", role="training", release_family="fam")
    docs_a = real_data.registered_samples(v1, _document_release(first) + _document_release(other))
    docs_b = real_data.registered_samples(v2, _document_release(first))
    nothing = (source, [], None)
    # Two releases of one family hold alternative labels of the same document: no exclusion.
    assert real_data.document_leakage([(v1, docs_a, ["training"] * 2), (v2, docs_b, ["training"]), nothing]) == set()
    # A protected entry stays its own source: the same text, or the same source record, still blocks both.
    held = _document_item(id="held")
    assert real_data.document_leakage([(v1, docs_a, ["training"] * 2), (held, docs_b, ["held_out"]), nothing]) == {
        ("v1", "training", "fixture-1"), ("held", "held_out", "fixture-1")}
    # A digest naming a whole registered source file links nothing; distinct texts stay independent.
    unrelated = real_data.registered_samples(held, _document_release(_document(
        document_id="fixture-3", source_group="series-3", source_record="original-3",
        source_sha256=whole_source, segments=["Третий независимый текст"])))
    assert real_data.document_leakage([(v1, docs_a, ["training"] * 2), (held, unrelated, ["held_out"]), nothing]) == set()
    # Without the registered source, the shared digest still links them (fail closed).
    assert real_data.document_leakage([(v1, docs_a, ["training"] * 2), (held, unrelated, ["held_out"])])


def test_document_scoring_preserves_segments_and_reports_repeated_protection():
    from privacyguard.detection import Finding, Evidence

    class Detector:
        def detect(self, segment, *, language):
            assert language == "mixed"
            if segment.segment_id == "0":
                evidence = Evidence("PERSON", 2, 6, "fixture.rule", 1.0, None, 1)
                return (Finding(segment.segment_id, 2, 6, (evidence,), False),)
            assert segment.text == "Qora left"
            return ()

    result = real_data.evaluate(_document_item(),
                                _document_release(_document(), [[0, 2, 6, "PERSON", 1], [1, 0, 4, "PERSON", 1]]),
                                Detector(), set(), per_sample=True)
    assert result["repeated_person"] == {"cross_segment_groups": 1, "mentions": 2, "fully_protected_mentions": 1,
                                         "fully_protected_groups": 0, "groups_all_protected_rate": 0.0}
    person = result["metrics"]["PERSON"]
    assert person["exact"] == {"precision": 1.0, "recall": .5, "f1": .6667}
    assert person["wilson_95ci"]["exact_recall"] == [.0945, .9055]
    assert result["per_sample"]["PERSON"] == [[2, 1, 1, 1, 1, 1, 1, 0]]
    assert result["document_privacy"]["document_zero_leakage_rate"] == 0.0
    assert result["document_privacy"]["residual_confidential_mentions"] == 1
    assert result["bootstrap_unit"] == "source_group"
    assert "Qora" not in json.dumps(result)


def test_cluster_bootstrap_counts_documents_within_each_source_group():
    import paired_bootstrap

    data = (_document_release(_document(), [[0, 2, 6, "PERSON", 1]])
            + _document_release(_document(document_id="fixture-2"), [[1, 0, 4, "PERSON", 1]]))
    result = real_data.evaluate(_document_item(), data, real_data.Detector(ner_model=None), set(), per_sample=True)
    rows = result["per_sample"]["PERSON"]
    assert len(rows) == 1 and rows[0][6] == 2
    point = paired_bootstrap.compare(rows, rows, 20, 0)["base"]
    assert point["document_zero_leakage"] == result["metrics"]["PERSON"]["document_zero_leakage_rate"]


def test_document_release_enters_existing_corpus_preparation(monkeypatch, tmp_path):
    item = _document_item(role="training", language="en")
    release = _document_release(_document(language="en"), [[0, 2, 6, "PERSON", 1], [1, 0, 4, "PERSON", 1]])
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (item, real_data.registered_samples(item, release), ["training"])])
    result = train_ner.prepare(tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "training.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {row["text"]: row["spans"] for row in rows} == {
        "🙂 Qora called": [[2, 6, "PERSON"]], "Qora left": [[0, 4, "PERSON"]]}
    assert result["excluded_document_leakage"] == 0


def test_document_admission_requires_pinned_public_rights_and_role_appropriate_labels():
    item = _document_item(
        provenance="fixture", url="https://example.org/archive.jsonl", licence_url="https://example.org/annotations",
        content_licence_url="https://example.org/text", rights_review_url="https://example.org/review",
        public_redistribution=True)
    real_data.check_admission(item)
    for change in ({"url": "file:///local"}, {"licence": ""}, {"real": False}, {"public_redistribution": False}):
        with pytest.raises(SystemExit, match="incomplete source or rights admission"):
            real_data.check_admission({**item, **change})
    weak = {**item, "format": annotation.RESEARCH_FORMAT, "deployable_training": False,
            "annotation": {"method": "teacher model", "coverage": "complete", "human_verified": False}}
    real_data.check_admission({**weak, "role": "training"})
    for role in ("development", "held_out", "reported_before"):
        with pytest.raises(SystemExit, match="unsuitable"):
            real_data.check_admission({**weak, "role": role})


def test_automatic_and_partial_document_release_reaches_the_correct_training_objective(monkeypatch, tmp_path):
    complete = _document_item(id="complete", role="training", format=annotation.RESEARCH_FORMAT,
                              annotation={"method": "automatic", "coverage": "complete", "human_verified": False})
    partial = _document_item(id="partial", role="training", format=annotation.RESEARCH_FORMAT,
                             language="fr", deployable_training=False,
                             annotation={"method": "distant", "coverage": "partial", "human_verified": False})
    training = _document_release(_document(segments=["Qora called"]), [[0, 0, 4, "PERSON", None]],
                                 annotation.RESEARCH_FORMAT)
    auxiliary = _document_release(
        _document(language="fr", source_group="second", source_record="second", source_sha256="1" * 64,
                  segments=["Mona arrive", "Mona part"]),
        [[0, 0, 4, "PERSON", None], [1, 0, 4, "PERSON", None]], annotation.RESEARCH_FORMAT)
    held_out = _document_item(id="held-out", format="conll", language="fr")
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (hold, samples, [hold["role"]] * len(samples)) for hold, samples in (
            (complete, real_data.registered_samples(complete, training)),
            (partial, real_data.registered_samples(partial, auxiliary)),
            (held_out, [("Mona part", [(0, 4, "PERSON")])]))])
    deploy = train_ner.prepare(tmp_path / "deploy")
    assert deploy["datasets"]["partial"]["training_excluded_by_scope"] == 1
    research = tmp_path / "research"
    result = train_ner.prepare(research, purpose="research", training_budget=["mixed=1"])
    supervised, _ = train_transformer._data(research)
    opted_in, _ = train_transformer._data(research, include_partial=True)
    assert [row["text"] for row in supervised] == ["Qora called"]
    assert [row["text"] for row in opted_in] == ["Qora called", "Mona arrive"]
    assert result["datasets"]["partial"]["auxiliary_samples"] == 1

    def tokenizer(*args, **kwargs):
        return {"input_ids": [[1, 2, 3]], "offset_mapping": [[(0, 4), (5, 11), (0, 0)]],
                "special_tokens_mask": [[0, 0, 1]]}

    features = train_transformer.encode(tokenizer, opted_in[1:])
    assert features[0]["labels"] == [onnx_ner.LABELS.index("B-PERSON"), -100, -100]
    invalid = _document_release(_document(), [[0, 2, 200, "PERSON", None]], annotation.RESEARCH_FORMAT)
    with pytest.raises(SystemExit, match="INVALID_OFFSET"):
        real_data.registered_samples(complete, invalid)


def test_wikiner_adapter_retains_original_words_and_validates_tags():
    data = bz2.compress("Qora|S|I-PER came|V|O .|PUNCT|O\n".encode("utf-8"))
    assert list(real_data.parse_wikiner(data)) == [("Qora came .", [(0, 4, "PER")])]
    with pytest.raises(SystemExit, match="invalid WikiNER"):
        list(real_data.parse_wikiner(bz2.compress(b"Qora|S|BAD\n")))


def test_openlit_reports_invalid_offsets_without_training_on_them():
    data = json.dumps({"0": {"text": "Alice", "entities": [[0, 5, "PER"]]},
                       "1": {"text": "Mona", "entities": [[0, 9, "PER"]]}}).encode()
    assert list(real_data.parse_openlit(data)) == [("Alice", [(0, 5, "PER")]), ("Mona", None)]
    assert real_data.PARSE_COUNTS["openlit"]["paragraphs_with_invalid_spans"] == 1


def test_ruslawod_company_projection_keeps_offsets_and_private_subject_exclusion():
    text = "Поручить ПАО «Маяк» и ООО \"Луч\". Ссылка на АО «123»."
    counts = Counter()
    rows = [{"textIPS": text, "headingIPS": heading} for heading in ("Распоряжение", "О награждении")]
    [(actual, spans)] = real_data.ruslawod_samples(rows, counts, companies=True)
    assert actual == text
    assert [(actual[start:end], label) for start, end, label in spans] == [("ПАО «Маяк»", "ORG"), ("ООО \"Луч\"", "ORG")]
    assert counts["acts_excluded_private_subject"] == counts["company_candidates_rejected"] == 1


def test_positive_auxiliary_preparation_keeps_unknown_tokens_missing(monkeypatch, tmp_path):
    item = {"id": "ru-partial", "format": "conll", "language": "ru", "domain": "news", "role": "training",
            "labels": {"PER": "PERSON", "LOC": "LOCATION"}, "sha256": "0" * 64, "licence": "fixture",
            "annotation": {"coverage": "partial"}, "deployable_training": True}
    samples = [("Алиса работает", [(0, 5, "PER")]), ("Астана", [(0, 6, "LOC")]), ("Документ", [])]
    monkeypatch.setattr(train_ner, "load", lambda cache: [(item, samples, ["training"] * len(samples))])
    receipt = train_ner.prepare(tmp_path / "corpus", positive_auxiliary_only=True)
    record = receipt["datasets"][item["id"]]
    assert record["auxiliary_excluded_without_target_mentions"] == 2
    rows, _ = train_transformer._data(tmp_path / "corpus", include_partial=True)
    assert [row["spans"] for row in rows] == [[[0, 5, "PERSON"]]]
    nlp = spacy.blank("xx")
    docs = list(spacy.tokens.DocBin().from_disk(tmp_path / "corpus" / "auxiliary.spacy").get_docs(nlp.vocab))
    assert [token.ent_iob_ for token in docs[0]] == ["B", ""]


def test_duplicate_annotation_signature_distinguishes_repeated_occurrences():
    text = "Ava called Ava"
    assert real_data.mention_signature(text, [(0, 3, "PERSON")]) != real_data.mention_signature(text, [(11, 14, "PERSON")])


def test_flat_character_output_keeps_one_original_per_aligned_token_span():
    from spacy.util import filter_spans

    doc = spacy.blank("xx").make_doc("Ava works")
    originals = [(0, 2, "PERSON"), (0, 3, "PERSON")]
    aligned = [(doc.char_span(start, end, label=label, alignment_mode="expand"), (start, end, label))
               for start, end, label in originals]
    assert train_ner._original_spans(aligned, filter_spans([span for span, _ in aligned])) == [(0, 2, "PERSON")]


def test_paired_document_cohort_commitment_covers_original_positions():
    class EmptyDetector:
        def detect(self, segment, *, language):
            return ()

    item = _document_item()
    records = (_document_release(_document()) +
               _document_release(_document(document_id="fixture-2", segments=["Other example"])))
    reports = [real_data.evaluate(item, records, EmptyDetector(), set(), per_sample=True,
                                  blocked={(item["id"], "held_out", excluded)})
               for excluded in ("fixture-1", "fixture-2")]
    assert reports[0]["per_sample"] == reports[1]["per_sample"]
    assert reports[0]["scored_positions_sha256"] != reports[1]["scored_positions_sha256"]


def test_prepared_development_rows_use_the_same_metrics_and_cannot_be_test_evidence():
    from privacyguard.detection import Detector

    item = next(item for item in real_data.load_registry()["datasets"] if item["id"] == "uner-en-ewt-dev")
    item = {key: value for key, value in item.items() if key != "parsed_samples"}  # fixture bytes
    data = b"# text = John Smith\n1\tJohn\tB-PER\n2\tSmith\tI-PER\n"
    rows = [(0, ("John Smith", [(0, 10, "PERSON")]))]
    detector = Detector(ner_model=None)
    standard = real_data.evaluate(item, data, detector, set(), per_sample=True)
    prepared = real_data.evaluate({**item, "labels": {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}},
                                  b"", detector, set(), per_sample=True, prepared_development=rows)
    for field in ("metrics", "per_sample", "scored_positions_sha256"):
        assert standard[field] == prepared[field]
    with pytest.raises(ValueError, match="cannot supply test evidence"):
        real_data.evaluate({**item, "role": "held_out"}, b"", detector, set(), prepared_development=rows)


def test_partial_data_preserves_location_and_repeats_complete_ru(tmp_path):
    (tmp_path / "training.jsonl").write_text(
        json.dumps({"dataset": "factrueval-2016", "language": "ru", "text": "Иван в Москве",
                    "annotation": {"coverage": "complete"}, "spans": [[0, 4, "PERSON"], [7, 13, "LOCATION"]]}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "development.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "auxiliary.jsonl").write_text(
        json.dumps({"dataset": "wikiner-ru-wp3", "language": "ru", "text": "Москва столица",
                    "annotation": {"coverage": "partial"}, "spans": [[0, 6, "LOCATION"]]}) + "\n",
        encoding="utf-8",
    )
    rows, _ = train_transformer._data(tmp_path, include_partial=True, complete_ru_repeat=3)
    assert len(rows) == 4
    assert rows[-1]["spans"] == [[0, 6, "LOCATION"]]


def test_wordpiece_vocabulary_pruning_keeps_latin_and_cyrillic():
    tok = {
        "model": {
            "type": "WordPiece",
            "unk_token": "[UNK]",
            "continuing_subword_prefix": "##",
            "vocab": {"[PAD]": 0, "[UNK]": 1, "[CLS]": 2, "[SEP]": 3, "Москва": 4, "##ов": 5, "London": 6, "東京": 7},
        },
        "added_tokens": [{"id": 0, "content": "[PAD]"}, {"id": 1, "content": "[UNK]"},
                         {"id": 2, "content": "[CLS]"}, {"id": 3, "content": "[SEP]"}],
        "post_processor": {"special_tokens": {"[CLS]": {"ids": [2]}, "[SEP]": {"ids": [3]}}},
    }
    pruned, keep = train_transformer.prune_vocabulary(tok)
    assert keep == [0, 1, 2, 3, 4, 5, 6]
    assert "東京" not in pruned["model"]["vocab"]
    assert pruned["model"]["vocab"]["Москва"] == 4
    assert pruned["model"]["vocab"]["##ов"] == 5


def test_onnx_scopes_and_per_category_thresholds():
    model = _stub_candidate(lambda texts: [[(0, 4, "PERSON", 0.8), (5, 9, "ORGANIZATION", 0.7)] for _ in texts])
    model._labels = {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}
    model._threshold = {"PERSON": 0.75, "ORGANIZATION": 0.85}
    found = _mentions(model.artifacts("Иван тест"))
    assert found == [("PERSON", 0, 4, 0.8)]
    for scope, expected in (
        ("cyrillic_non_kazakh", {"Привет": True, "Сәлем": False, "Hello": False}),
        ("latin", {"Hello": True, "Привет": False, "Hello Привет": False}),
        ("non_kazakh", {"Привет": True, "Hello": True, "Сәлем": False}),
    ):
        model.scope = scope
        for text, want in expected.items():
            assert model.applies_to(text) is want


def test_wikigold_parser_aligns_iob1_tokens():
    data = b"Alice I-PER\nSmith I-PER\nworks O\nat O\nAcme I-ORG\nCorp I-ORG\n\nLondon I-LOC\n"
    samples = list(real_data.parse_wikigold(data))
    assert samples == [
        ("Alice Smith works at Acme Corp", [(0, 11, "PER"), (21, 30, "ORG")]),
        ("London", [(0, 6, "LOC")]),
    ]


def test_truncated_gzip_keeps_only_complete_lines():
    import gzip
    from collections import Counter

    from evaluation import real_data

    whole = gzip.compress(b'{"a": 1}\n{"a": 2}\n{"a": 3, "partial": true}\n')
    counts = Counter()
    lines = list(real_data._gzip_lines(whole[:-12], counts))  # drop CRC/size trailer and some data
    assert counts["truncated_stream"] == 1
    assert all(line.endswith("\n") for line in lines) and len(lines) <= 2
    counts = Counter()
    assert len(list(real_data._gzip_lines(whole, counts))) == 3 and not counts


def test_document_pipeline_scores_the_application_path_with_repeat_consistency_and_utility():
    from privacyguard.detection import Detector

    text = "Генеральный директор Иван Петров подписал приказ.\nСогласовано: Иван Петров\nПочта: ivan@example.test"
    first, second = text.index("Иван Петров"), text.rindex("Иван Петров")
    rows = [(0, (text, [(first, first + 11, "PER"), (second, second + 11, "PER")]))]
    item = {"id": "fixture", "language": "ru", "role": "development", "format": "conll", "sha256": "0" * 64,
            "labels": {"PER": "PERSON"}, "annotation": {"method": "test", "coverage": "complete",
                                                        "human_verified": True}}
    detector = Detector()
    results = {pipeline: real_data.evaluate(item, b"", detector, set(), mode="mixed", prepared_development=rows,
                                            pipeline=pipeline) for pipeline in ("detector", "document")}
    for pipeline, result in results.items():
        privacy = result["document_privacy"]
        assert result["pipeline"] == pipeline
        assert result["metrics"]["PERSON"]["protected_fully"] == 1.0
        assert privacy["repeated_entities"] == {"groups": 1, "all_protected": 1, "inconsistent": 0,
                                                "all_protected_rate": 1.0, "all_protected_95ci": [0.2065, 1.0]}
        # The e-mail is hidden but not annotated in this cohort: it counts as over-protection.
        assert 0 < privacy["overprotected_character_rate"] < 0.5
        assert privacy["failure_sources"]["recognition_missed_or_partial"] == 0
    assert results["document"]["document_privacy"]["failure_sources"]["documents_blocked"] == 0
    with pytest.raises(ValueError):
        real_data.evaluate(item, b"", detector, set(), prepared_development=rows, pipeline="other")


def test_colab_job_refuses_unsafe_names_and_roots_outside_the_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(colab_run, "hosted_colab", lambda: None)
    with pytest.raises(SystemExit, match="lower-case job name"):
        colab_run.run_job("../escape", Path("/content/jobs"), ["python", "-V"])
    with pytest.raises(SystemExit, match="under /content"):
        colab_run.run_job("v6b-train", tmp_path, ["python", "-V"])
    with pytest.raises(SystemExit, match="under /content"):
        colab_run.run_job("v6b-train", ROOT / "work", ["python", "-V"])


def test_train_cycle_with_fixed_parameters_trains_each_seed_once_and_exports_the_chosen_seed(tmp_path, monkeypatch):
    import train_cycle

    calls = []

    def fake_run(command, check):
        calls.append(command[2])
        out = Path(command[command.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        receipt = {"train": "train.json", "export": "export.json", "parity": "parity.json"}[command[2]]
        (out / receipt).write_text(json.dumps({"checkpoint": "checkpoint-seed" + command[-1]}), encoding="utf-8")

    monkeypatch.setattr(train_cycle.subprocess, "run", fake_run)
    base = ["train_cycle.py", "--data", "corpus", "--out", str(tmp_path), "--model", "m@6", "--revision", "r",
            "--params", json.dumps({"learning_rate": 5e-5, "epochs": 3})]
    monkeypatch.setattr(sys, "argv", [*base, "--seeds", "1"])
    assert train_cycle.main() == 0
    assert calls == ["train"] and not (tmp_path / "tune").exists() and not (tmp_path / "export").exists()
    monkeypatch.setattr(sys, "argv", [*base, "--seeds", "0", "1"])
    assert train_cycle.main() == 0
    assert calls == ["train", "train", "export", "parity"]
    monkeypatch.setattr(sys, "argv", [*base, "--seeds", "0", "1", "2"])
    assert train_cycle.main() == 0
    assert calls == ["train", "train", "export", "parity", "train"]


def test_jsonl_only_preparation_writes_the_same_jsonl_without_docbins(monkeypatch, tmp_path):
    item = {"id": "ru-partial", "format": "conll", "language": "ru", "domain": "news", "role": "training",
            "labels": {"PER": "PERSON"}, "sha256": "0" * 64, "licence": "fixture",
            "annotation": {"coverage": "partial"}, "deployable_training": True}
    samples = [("Алиса работает", [(0, 5, "PER")]), ("Борис пишет письмо", [(0, 5, "PER")])]
    monkeypatch.setattr(train_ner, "load", lambda cache: [(item, samples, ["training"] * len(samples))])
    full = train_ner.prepare(tmp_path / "full", positive_auxiliary_only=True)
    light = train_ner.prepare(tmp_path / "light", positive_auxiliary_only=True, jsonl_only=True)
    for part in ("training", "development", "auxiliary"):
        assert light[f"{part}_jsonl_sha256"] == full[f"{part}_jsonl_sha256"]
        assert not (tmp_path / "light" / f"{part}.spacy").exists() and f"{part}_spacy_sha256" not in light
    assert light["jsonl_only"] is True and "jsonl_only" not in full
    record = json.loads((tmp_path / "light" / "provenance.json").read_text(encoding="utf-8"))
    assert set(record["files"]) == {"training.jsonl", "development.jsonl", "auxiliary.jsonl"}


def test_dev_sweep_selection_applies_the_preregistered_rule_and_prefers_higher_thresholds(tmp_path):
    import dev_sweep

    def row(name, language, person, org, leak=0.5):
        metric = lambda f1, protected, precision, predicted: {"gold": 100, "predicted": predicted,
                                                              "overlap": {"f1": f1, "precision": precision},
                                                              "protected_fully": protected}
        return {"dataset": name, "language": language, "samples": 10,
                "document_privacy": {"document_leakage_rate": leak},
                "metrics": {"PERSON": metric(*person), "ORGANIZATION": metric(*org)}}

    shipped = {"results": [row("kaznerd-valid", "kk", (0.9, 0.9, 0.9, 50), (0.8, 0.7, 0.8, 50)),
                           row("fewnerd-dev", "en", (0.9, 0.9, 0.9, 50), (0.1, 0.05, 0.85, 50)),
                           row("wnut17-dev", "en", (0.5, 0.5, 0.9, 50), (0.0, 0.0, 0.0, 0))]}
    good = {"results": [shipped["results"][0], row("fewnerd-dev", "en", (0.9, 0.9, 0.9, 50), (0.5, 0.4, 0.9, 80)),
                        row("wnut17-dev", "en", (0.5, 0.5, 0.9, 50), (0.1, 0.1, 0.82, 40))]}
    noisy = {"results": [shipped["results"][0], row("fewnerd-dev", "en", (0.9, 0.9, 0.9, 50), (0.6, 0.5, 0.80, 90)),
                         shipped["results"][2]]}
    leaky = {"results": [shipped["results"][0], row("fewnerd-dev", "en", (0.85, 0.9, 0.9, 50), (0.5, 0.4, 0.9, 80), 0.6),
                         shipped["results"][2]]}
    reports = {"shipped": shipped, '{"ORGANIZATION": 0.9, "PERSON": 0.8}': noisy,
               '{"ORGANIZATION": 0.95, "PERSON": 0.8}': good, '{"ORGANIZATION": 0.95, "PERSON": 0.9}': good,
               '{"ORGANIZATION": 0.98, "PERSON": 0.9}': leaky}
    names = {}
    for index, (key, report) in enumerate(reports.items()):
        names[key] = f"r{index}.json"
        (tmp_path / names[key]).write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / "sweep.json").write_text(json.dumps({"pipeline": "document", "reports": names}), encoding="utf-8")
    result = dev_sweep.select(tmp_path, 0.995)
    assert result["selected_thresholds"] == {"ORGANIZATION": 0.95, "PERSON": 0.9}
    assert any("precision" in f for f in result["failures"]['{"ORGANIZATION": 0.9, "PERSON": 0.8}'])
    leaky_failures = result["failures"]['{"ORGANIZATION": 0.98, "PERSON": 0.9}']
    assert any("document-leakage" in f for f in leaky_failures) and any("overlap-f1" in f for f in leaky_failures)
    assert all("onnx-parity" in f[0] for f in dev_sweep.select(tmp_path, 0.98)["failures"].values())


def _ru_cohort(tmp_path):
    texts = {"rlod-1": ["РАСПОРЯЖЕНИЕ", "Назначить Петрова Ивана Сергеевича директором ООО «Проверка».",
                        "Контроль возложить на И.С. Петрова."],
             "rlod-2": ["ПОСТАНОВЛЕНИЕ", "Утвердить положение о комиссии."]}
    docs = []
    for number, (key, segments) in enumerate(texts.items(), 1):
        raw = tmp_path / f"ruslawod-{number}.txt"
        raw.write_bytes("\n".join(segments).encode("utf-8"))
        docs.append(_document(document_id=key, source_group=f"rlod-family-{number}", source_record=raw.name,
                              source_sha256=annotation.digest(raw.read_bytes()), language="ru",
                              domain="administrative-personnel" if number == 1 else "legal-regulatory",
                              segments=segments))
    inventory = tmp_path / "inventory.json"
    inventory.write_bytes(annotation.encode({"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                             "documents": docs}))
    return inventory, docs


def test_review_sheets_round_trip_through_compare_adjudication_and_assembly(monkeypatch, tmp_path, capsys):
    inventory, docs = _ru_cohort(tmp_path)
    source_hash = annotation.digest(inventory.read_bytes())

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["annotation.py", str(inventory), *(str(arg) for arg in args)])
        return annotation.main()

    def mark(folder, key, replacements, done=True):
        path, = folder.glob(f"*-{key}.txt")
        text = path.read_text(encoding="utf-8")
        for old, new in replacements:
            text = text.replace(old, new)
        if done:
            text = text.replace(annotation.SHEET_TODO, annotation.SHEET_DONE)
        # Windows Notepad: byte-order mark and CRLF line ends.
        path.write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8"))

    a, b, c = tmp_path / "sheets-a", tmp_path / "sheets-b", tmp_path / "sheets-c"
    assert run("sheets", a) == 0 and run("sheets", b) == 0
    assert sorted(path.name for path in a.iterdir()) == ["001-rlod-1.txt", "002-rlod-2.txt"]
    blank = (a / "001-rlod-1.txt").read_text(encoding="utf-8")
    assert "[[" not in blank.replace(annotation.SHEET_HELP, "") and "0002| Назначить" in blank
    person = [("Петрова Ивана Сергеевича", "[[ИМЯ-1:Петрова Ивана Сергеевича]]"),
              ("И.С. Петрова", "[[ИМЯ-1:И.С. Петрова]]")]
    mark(a, "rlod-1", [*person, ("ООО «Проверка»", "[[ОРГ: ООО «Проверка»]]")])
    mark(b, "rlod-1", person)  # reviewer B omits the organization
    mark(a, "rlod-2", [])
    assert run("import-sheets", a, "--reviewer", "reviewer-a") == 0
    assert capsys.readouterr().out.strip() == "documents=2 complete=2 mentions=3"
    assert run("import-sheets", b, "--reviewer", "reviewer-b") == 0
    assert "complete=1" in capsys.readouterr().out
    mark(b, "rlod-2", [])
    review_a, review_b, disputed = tmp_path / "review-a.json", tmp_path / "review-b.json", tmp_path / "disputed.json"
    assert run("import-sheets", a, "--reviewer", "reviewer-a", "--output", review_a) == 0
    assert run("import-sheets", b, "--reviewer", "reviewer-b", "--output", review_b) == 0
    record = json.loads(review_a.read_bytes())
    assert record["inventory_sha256"] == source_hash
    segment = docs[0]["segments"][1]
    assert record["documents"]["rlod-1"]["mentions"][0] == [
        1, segment.index("Петрова"), segment.index("Петрова") + len("Петрова Ивана Сергеевича"), "PERSON", 1,
        "Петрова Ивана Сергеевича"]
    capsys.readouterr()
    assert run("compare", review_a, review_b, disputed) == 0
    assert set(json.loads(disputed.read_bytes())["documents"]) == {"rlod-1"}
    report = json.loads(capsys.readouterr().out)
    assert report["administrative-personnel"] == {"documents": 1, "disputed": 1,
                                                  "ORGANIZATION": {"both": 0, "first_only": 1, "second_only": 0},
                                                  "PERSON": {"both": 2, "first_only": 0, "second_only": 0}}
    assert report["legal-regulatory"]["disputed"] == 0
    assert run("adjudication-sheets", review_a, review_b, disputed, c) == 0
    sheet, = c.iterdir()
    context = sheet.read_text(encoding="utf-8")
    assert "# A: Назначить [[ИМЯ-1:Петрова Ивана Сергеевича]] директором [[ОРГ:ООО «Проверка»]]." in context
    assert "# Б: Назначить [[ИМЯ-1:Петрова Ивана Сергеевича]] директором ООО «Проверка»." in context
    assert "0003| Контроль возложить на [[ИМЯ-1:И.С. Петрова]]." in context  # agreed lines stay marked
    mark(c, "rlod-1", [("0002| Назначить Петрова Ивана Сергеевича директором ООО «Проверка».",
                        "0002| Назначить [[ИМЯ-1:Петрова Ивана Сергеевича]] директором [[ОРГ:ООО «Проверка»]].")])
    adjudication = tmp_path / "adjudication.json"
    assert run("import-sheets", c, "--reviewer", "reviewer-c", "--only", disputed, "--output", adjudication) == 0
    rights, release = tmp_path / "rights.json", tmp_path / "release.jsonl"
    rights.write_bytes(annotation.encode({
        "inventory_sha256": source_hash, "status": "approved_public_redistribution",
        "content_terms": "https://example.org/text", "annotation_terms": "https://example.org/annotations",
        "review_record": "https://example.org/decision"}))
    assert run("assemble", review_a, review_b, release, "--adjudication", adjudication,
               "--rights", rights, "--raw", tmp_path) == 0
    rows = list(annotation.release_rows(release.read_bytes()))
    assert [len(row.mentions) for row in rows] == [3, 0]
    assert {row.mentions[0][4] for row in rows[:1]} == {1}


@pytest.mark.parametrize("edit, error", [
    (("директором", "директоромм"), "SHEET_TEXT_CHANGED rlod-1:6"),
    (("0003| ", "0009| "), "SHEET_LINE_CHANGED rlod-1:7"),
    (("ООО «Проверка»", "[[ОРГ ООО «Проверка»]]"), "SHEET_MARK_MALFORMED rlod-1:6"),
    (("ООО «Проверка»", "[[ИМЯ-0:ООО «Проверка»]]"), "SHEET_MARK_MALFORMED rlod-1:6"),
    (("директором ООО", "директором[[ОРГ: ООО"), "SHEET_MARK_MALFORMED rlod-1:6"),
    (("0003| Контроль возложить на И.С. Петрова.\n", ""), "SHEET_LINE_MISSING rlod-1"),
])
def test_review_sheet_edits_outside_marks_are_refused_without_text(monkeypatch, tmp_path, capsys, edit, error):
    inventory, _ = _ru_cohort(tmp_path)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["annotation.py", str(inventory), *(str(arg) for arg in args)])
        return annotation.main()

    folder = tmp_path / "sheets"
    assert run("sheets", folder) == 0
    path = folder / "001-rlod-1.txt"
    path.write_text(path.read_text(encoding="utf-8").replace(*edit), encoding="utf-8", newline="\n")
    assert run("import-sheets", folder, "--reviewer", "reviewer-a") == 2
    assert capsys.readouterr().err.strip() == error


def test_document_pipeline_separates_detection_misses_from_protection_by_family(tmp_path):
    _, docs = _ru_cohort(tmp_path)
    segment = docs[0]["segments"][1]
    company = segment.index("ООО")
    person = segment.index("Петрова")
    mentions = [[1, person, person + len("Петрова Ивана Сергеевича"), "PERSON", 1],
                [1, company, company + len("ООО «Проверка»"), "ORGANIZATION", None]]
    release = b"".join(annotation.encode({"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                          "document": doc, "mentions": rows})
                       for doc, rows in ((docs[0], mentions), (docs[1], [])))
    item = _document_item(language="ru", labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
                          domain="public-administration", domains=["administrative-personnel", "legal-regulatory"],
                          sha256=annotation.digest(release))
    with pytest.raises(SystemExit, match="invalid document release"):
        real_data.registered_samples({**item, "domains": ["legal-regulatory"]}, release)
    detector = real_data.Detector(ner_model=None)
    results = {pipeline: real_data.evaluate(item, release, detector, set(), pipeline=pipeline)
               for pipeline in ("detector", "document")}
    for result in results.values():
        privacy = result["document_privacy"]
        split = privacy["detection_and_protection"]
        assert split["documents_with_gold"] == 1 and split["documents"] == 2
        assert split["mentions_open_after_protection"] == (
            split["mentions_not_fully_detected"] + split["mentions_detected_but_left_open"])
        family = privacy["by_family"]["administrative-personnel"]
        assert family["metrics"]["ORGANIZATION"]["gold"] == 1 and family["metrics"]["PERSON"]["gold"] == 1
        assert privacy["by_family"]["legal-regulatory"]["documents_with_gold"] == 0
        assert {"exact", "overlap", "protected_fully_95ci"} <= family["metrics"]["PERSON"].keys()
        assert family["detection_miss_document_rate_95ci"] is not None
    # The organization rule finds the legal form; the application path hides what the detector found.
    assert results["document"]["metrics"]["ORGANIZATION"]["protected_fully"] == 1.0
    assert results["detector"]["document_privacy"]["detection_and_protection"]["mentions_detected_but_left_open"] == 0


def test_parse_masc_resolves_graf_spans_flattens_overlaps_and_keeps_line_crossing():
    buf = io.BytesIO()
    txt = "Acme\nCorp met Alice in Paris."
    seg_xml = (
        '<graph xmlns="http://www.xces.org/ns/GrAF/1.0/">'
        '<region xml:id="r0" anchors="0 4"/>'
        '<region xml:id="r1" anchors="5 9"/>'
        '<region xml:id="r2" anchors="14 19"/>'
        '<region xml:id="r3" anchors="23 28"/>'
        '</graph>'
    )
    penn_xml = (
        '<graph xmlns="http://www.xces.org/ns/GrAF/1.0/">'
        '<node xml:id="p0"><link targets="r0"/></node>'
        '<node xml:id="p1"><link targets="r1"/></node>'
        '<node xml:id="p2"><link targets="r2"/></node>'
        '<node xml:id="p3"><link targets="r3"/></node>'
        '</graph>'
    )
    ne_xml = (
        '<graph xmlns="http://www.xces.org/ns/GrAF/1.0/">'
        '<graphHeader><dependencies><dependsOn f.id="f.penn"/></dependencies></graphHeader>'
        '<node xml:id="n0"/><a label="org" ref="n0"/>'
        '<node xml:id="n1"/><a label="location" ref="n1"/>'
        '<node xml:id="n2"/><a label="person" ref="n2"/>'
        '<node xml:id="n3"/><a label="location" ref="n3"/>'
        '<edge from="n0" to="p0"/><edge from="n0" to="p1"/>'
        '<edge from="n1" to="p0"/>'
        '<edge from="n2" to="p2"/>'
        '<edge from="n3" to="p3"/>'
        '</graph>'
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("MASC-3.0.0/data/written/test/doc.txt", txt)
        zf.writestr("MASC-3.0.0/data/written/test/doc-seg.xml", seg_xml)
        zf.writestr("MASC-3.0.0/data/written/test/doc-penn.xml", penn_xml)
        zf.writestr("MASC-3.0.0/data/written/test/doc-ne.xml", ne_xml)
    rows = list(real_data.parse_masc(buf.getvalue()))
    assert rows == [(txt, [(0, 9, "org"), (14, 19, "person"), (23, 28, "location")])]
    assert real_data.PARSE_COUNTS["masc"]["overlaps_dropped"] == 1


def test_uncertain_ai_regions_reach_the_learner_as_masked_tokens(monkeypatch, tmp_path):
    item = _document_item(id="ai-ru", role="training", format=annotation.AI_FORMAT, language="ru",
                          labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
                          annotation={"method": "ai-annotation-v3", "coverage": "complete", "human_verified": False,
                                      "ai_verified": True})
    text = "Вектор и Банк России подписали договор"
    release = annotation.encode({"format": annotation.AI_FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                 "document": _document(language="ru", segments=[text]),
                                 "mentions": [[0, 9, 20, "ORGANIZATION", None]], "uncertain": [[0, 0, 6]]})
    held_out = _document_item(id="held-out", format="conll", language="ru")
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (hold, samples, [hold["role"]] * len(samples)) for hold, samples in (
            (item, real_data.registered_samples(item, release)), (held_out, [("Другой текст", [])]))])
    result = train_ner.prepare(tmp_path / "corpus", purpose="research")
    assert result["datasets"]["ai-ru"]["training_unknown_regions"] == 1
    rows, _ = train_transformer._data(tmp_path / "corpus")
    assert rows[0]["unknown"] == [[0, 6]] and rows[0]["spans"] == [[9, 20, "ORGANIZATION"]]
    with pytest.raises(TypeError, match="unknown_as_negative"):
        train_transformer._data(tmp_path / "corpus", unknown_as_negative=True)

    def tokenizer(*args, **kwargs):
        return {"input_ids": [[1, 2, 3, 4]], "offset_mapping": [[(0, 6), (7, 8), (9, 13), (0, 0)]],
                "special_tokens_mask": [[0, 0, 0, 1]]}

    assert train_transformer.encode(tokenizer, rows)[0]["labels"] == [
        -100, 0, onnx_ner.LABELS.index("B-ORGANIZATION"), -100]
    unlabeled = [{**rows[0], "spans": [], "annotation": {"coverage": "unlabeled"}}]
    assert train_transformer.encode(tokenizer, unlabeled) == []


def test_uncertain_development_still_blocks_training_overlap(monkeypatch, tmp_path):
    # Isolate the line index from the earlier whole-document duplicate check.
    monkeypatch.setattr(real_data, "document_leakage", lambda loaded: set())
    dev = _document_item(id="dev-ai", role="development", format=annotation.AI_FORMAT,
                         labels={"PERSON": "PERSON"}, language="ru")
    train = _document_item(id="train", role="training", format="conll", language="ru")
    text = "Вектор подписал договор"
    release = annotation.encode({"format": annotation.AI_FORMAT, "categories": ["PERSON"],
                                 "document": _document(language="ru", segments=[text, "Другая строка"]),
                                 "mentions": [], "uncertain": [[0, 0, 6]]})
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (dev, real_data.registered_samples(dev, release), ["development"]),
        (train, [(text, [])], ["training"]),
        (_document_item(id="held-out", format="conll"), [("Separate reference", [])], ["held_out"])])
    result = train_ner.prepare(tmp_path / "corpus", purpose="research")
    assert result["datasets"]["dev-ai"]["development_excluded_incomplete_lines"] == 1
    assert result["datasets"]["train"]["training_excluded_overlap_with_development"] == 1
    lines = (tmp_path / "corpus/development.jsonl").read_text(encoding="utf8").splitlines()
    assert [json.loads(line)["text"] for line in lines] == ["Другая строка"]


def test_release_family_is_training_only():
    item = next(entry for entry in real_data.load_registry()["datasets"] if entry["id"] == "ru-ai-complete-v3")
    real_data.check_admission(item)
    for broken in ({**item, "role": "held_out"}, {**item, "release_family": "Not A Slug"}):
        with pytest.raises(SystemExit, match="release_family"):
            real_data.check_admission(broken)


def test_load_app_candidate_composition_modes_are_mutually_exclusive():
    import subprocess

    result = subprocess.run([sys.executable, str(ROOT / "evaluation" / "load_app.py"), "--candidate", "missing",
                             "--replace-organization", "--replace-kazakh"], capture_output=True, text=True)
    assert result.returncode == 2 and "mutually exclusive" in result.stderr
    source = (ROOT / "evaluation" / "load_app.py").read_text(encoding="utf-8")
    assert "replace_organization(model)" in source and '"replace_organization": args.replace_organization' in source


def test_cross_line_and_overlap_fragments_never_teach_negatives(monkeypatch, tmp_path):
    item = _document_item(id="learn", format="conll", role="training", language="en",
                          labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"})
    rows = [("Alpha\nBeta approved", [(0, 10, "ORGANIZATION")]),
            ("Gamma Delta Epsilon Ltd", [(0, 19, "ORGANIZATION"), (12, 23, "PERSON")])]
    hold = _document_item(id="reserved", format="conll", language="en")
    monkeypatch.setattr(train_ner, "load", lambda cache: [
        (item, rows, ["training"] * 2), (hold, [("An unrelated example.", [])], ["held_out"])])
    train_ner.prepare(tmp_path, purpose="research")
    prepared, _ = train_transformer._data(tmp_path)
    by_text = {r["text"]: r for r in prepared}
    assert by_text["Alpha"]["unknown"] == [[0, 5]]
    assert by_text["Beta approved"]["unknown"] == [[0, 4]]
    assert by_text["Gamma Delta Epsilon Ltd"]["unknown"] == [[12, 23]]
    docs = spacy.tokens.DocBin().from_disk(tmp_path / "training.spacy").get_docs(spacy.blank("xx").vocab)
    tags = {doc.text: [t.ent_iob_ for t in doc] for doc in docs}
    assert tags == {"Alpha": [""], "Beta approved": ["", "O"], "Gamma Delta Epsilon Ltd": ["B", "I", "I", ""]}


def test_held_out_publication_and_shared_teachers_are_disclosed():
    registry = real_data.load_registry()
    rows = {d["id"]: d for d in registry["datasets"]}
    receipt = "docs/quality/ml/kk-person-v6-20261212/additive/test-expanded.json"
    for result in json.loads((ROOT / receipt).read_bytes())["results"]:
        if result["part"] == "held_out" and result["samples"]:
            assert rows[result["dataset"]]["reported_in"] == receipt
    item = rows["kk-adilet-reserve-ai-20261212"]
    info = real_data.evaluation_exposure(item, "held_out", registry, {"kk-legal-person-ai-v3/training"}, set())
    assert info["previously_scored"]
    assert info["shared_teachers"] == sorted(rows["kk-legal-person-ai-v3"]["teacher_models"])
    assert real_data.evaluation_exposure(rows["mapa-en-test"], "held_out", registry,
                                         {"mapa-en-train"}, set())["shared_source_family"] == "eu-eurlex"


def test_wrong_language_releases_are_not_learning_or_evaluation_sources():
    from kk_org_v5_job import KK_V5_TRAINING_DATASETS

    registry = real_data.load_registry()
    withdrawn = {"kk-diverse-ai-v1", "kk-diverse-dev-ai-v1"}
    assert withdrawn.isdisjoint(KK_V5_TRAINING_DATASETS)
    assert withdrawn.isdisjoint(item["id"] for item in registry["datasets"])
    assert withdrawn <= {item["id"] for item in registry["acquisition_candidates"]
                         if item.get("status", "").startswith("withdrawn")}


def test_hard_negatives_exclude_unknowns_partial_and_machine_labels():
    rows = [{"annotation": {"coverage": c, "human_verified": h}}
            for c, h in [("complete", True), ("partial", True), ("complete", False), ("unlabeled", False)]]
    eligible = numpy.array([train_transformer._trusted_negative_row(row) for row in rows])[:, None]
    truth = numpy.array([[0, 0, 0, -100, 1, 0]] * len(rows))
    predicted = numpy.array([[1, 4, 5, 1, 3, 0]] * len(rows))
    actual = train_transformer._false_entity_tokens(truth, predicted, eligible)
    assert actual.sum() == 2
    assert actual[0].tolist() == [True, True, False, False, False, False]


def test_lineup_presets_route_organizations_by_script_and_reproduce_the_shipped_detector():
    """`real_data.py --ner-lineup` arranges packaged encoders for research (E2, no quality claim)."""
    from privacyguard.detection import Detector
    from privacyguard.detection_ner import _scope_matches
    from privacyguard.segments import Segment

    assert real_data._lineup_scope({"kazakh", "cyrillic", "latin"}) == "all"
    assert real_data._lineup_scope({"cyrillic"}) == "cyrillic_non_kazakh"
    assert real_data._lineup_scope({"latin"}) == "non_kazakh_latin"
    with pytest.raises(SystemExit):
        real_data._lineup_scope({"kazakh", "latin"})
    with pytest.raises(SystemExit):
        real_data.lineup_spec('{"kazakh": "ner-kk", "cyrillic": "unknown", "latin": "ner-org"}')
    # Russian text and the rest of the non-Kazakh scope partition it.
    for text in ("Иван из ПАО «Газпром»", "Microsoft Corporation", "Асқар Google компаниясында", "Әкімдік"):
        assert (_scope_matches("cyrillic_non_kazakh", text) + _scope_matches("non_kazakh_latin", text)
                == _scope_matches("non_kazakh", text))
    text = "Ivan Petrov works at Microsoft. Иван Петров из ПАО «Газпром». Асқар Серікбаев «ҚазМұнайГаз» қоғамында."
    found = {}
    for name in ("shipped", "kk-person-org"):
        person, organization = real_data.packaged_lineup(name, 0.9)
        detector = Detector(ner_model=(person, organization))
        segment = Segment("lineup", text)
        detector.prefetch([segment])
        found[name] = [(f.entity_type, f.start, f.end) for f in detector.detect(segment)]
        detector.release()
        if name == "kk-person-org":
            # One encoder object serves both categories: no extra pass.
            assert set(organization._models) <= set(person._models)
    default = Detector()
    segment = Segment("lineup", text)
    default.prefetch([segment])
    assert found["shipped"] == [(f.entity_type, f.start, f.end) for f in default.detect(segment)]
    with pytest.raises(SystemExit):
        real_data.packaged_lineup('{"kazakh": "ner-kk", "cyrillic": "candidate", "latin": "ner-org"}', 0.9)


def test_organizations_inside_source_positions_are_masked_never_negative(monkeypatch, tmp_path):
    """kaznerd-train `schema_masked_labels`: a POSITION or FACILITY span that names an organization
    («"Ақ жол" партиясының төрағасы») is unknown in training; a bare position stays negative."""
    item = {"id": "kk-fixture", "format": "kaznerd", "language": "kk", "role": "training", "real": True,
            "sha256": "0" * 64, "licence": "fixture",
            "labels": {"ORGANISATION": "ORGANIZATION", "PERSON": "PERSON"}, "auxiliary_labels": {},
            "schema_masked_labels": ["POSITION", "FACILITY"], "deployable_training": True,
            "annotation": {"method": "fixture", "coverage": "complete", "human_verified": True}}
    first = "Ақ жол партиясының төрағасы Асқар сөйледі"
    second = "Министр Асқар Ақтау ауруханасында болды"
    samples = [(first, [(0, 27, "POSITION"), (28, 33, "PERSON")]),
               (second, [(0, 7, "POSITION"), (8, 13, "PERSON"), (14, 32, "FACILITY")])]
    monkeypatch.setattr(train_ner, "load", lambda cache: [(item, samples, ["training", "training"])])
    receipt = train_ner.prepare(tmp_path)
    rows = {row["text"]: row for row in map(json.loads, (tmp_path / "training.jsonl").read_text(
        encoding="utf-8").splitlines())}
    assert rows[first]["unknown"] == [[0, 27]] and rows[first]["spans"] == [[28, 33, "PERSON"]]
    assert rows[second]["unknown"] == [[14, 32]]  # the hospital is masked, the bare «Министр» stays negative
    assert receipt["datasets"]["kk-fixture"]["training_schema_masked_spans"] == 2


def test_schema_masked_labels_are_admitted_only_for_kazakh_training_sources():
    base = {"id": "x", "role": "training", "language": "kk", "labels": {"ORGANISATION": "ORGANIZATION"},
            "auxiliary_labels": {"GPE": "LOCATION"}}
    for masked in (["POSITION"], ["FACILITY", "EVENT"]):
        real_data_check = {**base, "schema_masked_labels": masked}
        assert set(real_data_check["schema_masked_labels"]) - set(real_data_check["labels"])
    item = next(d for d in real_data.load_registry()["datasets"] if d["id"] == "kaznerd-train")
    for change in ({"schema_masked_labels": []}, {"schema_masked_labels": ["ORGANISATION"]},
                   {"schema_masked_labels": ["GPE"]}, {"language": "ru"}, {"schema_masked_labels": "POSITION"}):
        with pytest.raises(SystemExit, match="schema_masked_labels"):
            real_data.check_admission({**item, **change})
    real_data.check_admission(item)
    assert real_data.embedded_organization("« Ақ жол » демократиялық партиясының төрағасы")
    assert real_data.embedded_organization("Біріккен Ұлттар Ұйымының Бас хатшысы")
    assert not real_data.embedded_organization("Президенттің кеңесшісі")


def test_training_arms_select_datasets_and_caps_from_one_corpus(tmp_path):
    import train_transformer

    rows = [{"dataset": name, "language": "kk", "text": f"{name} {i}", "spans": [],
             "annotation": {"coverage": "complete"}} for name, n in (("a", 5), ("b", 3), ("c", 4)) for i in range(n)]
    (tmp_path / "training.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (tmp_path / "development.jsonl").write_text("", encoding="utf-8")
    train, _ = train_transformer._data(tmp_path, train_datasets=["a", "b"], dataset_caps={"a": 2})
    assert Counter(row["dataset"] for row in train) == {"a": 2, "b": 3}
    train, _ = train_transformer._data(tmp_path, max_per_dataset=1, dataset_caps={"c": 3})
    assert Counter(row["dataset"] for row in train) == {"a": 1, "b": 1, "c": 3}
    assert train_transformer._caps('{"a": 2}') == {"a": 2}
    partial = [{**row, "language": lang, "annotation": {"coverage": "partial"},
                "spans": [[0, 1, "PERSON"]], "dataset": "p"} for row in rows for lang in ("kk", "ru")]
    (tmp_path / "auxiliary.jsonl").write_text("".join(json.dumps(r) + "\n" for r in partial), encoding="utf-8")
    train, _ = train_transformer._data(tmp_path, include_partial=True, train_languages=["kk"],
                                        train_datasets=["p"], dataset_caps={"p": 3})
    assert len(train) == 3 and all(row["language"] == "kk" for row in train)
    with pytest.raises(SystemExit, match="no matching rows"):
        train_transformer._data(tmp_path, train_datasets=["a", "absent"])
    for bad in ('{"a": 0}', '[1]', '{"a": "2"}'):
        with pytest.raises(SystemExit):
            train_transformer._caps(bad)

def test_kk_fusion_refuses_incomplete_or_development_supervision():
    import kk_org_fusion as fusion

    row = dict(dataset="kaznerd-train", text="ABC DEF", spans=[[0, 3, "ORGANIZATION"]],
               annotation={"coverage": "complete", "human_verified": True})
    proposals = ([], [(0, 3, .95), (4, 7, .85)], [(0, 2, .96)])
    _, support = fusion.fit([row], [proposals], True)
    assert support == {"positive": 1, "negative": 1}
    _, exact = fusion.fit([row], [proposals], False, boundary=True)
    assert exact == {"positive": 1, "negative": 1}
    for patch in ({"dataset": "kaznerd-valid"}, {"unknown": [[4, 7]]},
                  {"annotation": {"coverage": "complete", "human_verified": False}},
                  {"annotation": {"coverage": "partial", "human_verified": True}}):
        with pytest.raises(ValueError, match="inadmissible"):
            fusion.fit([row | patch], [proposals], True)


def test_kk_fusion_boundary_never_bridges_or_adds_independent_mentions():
    import kk_org_fusion as fusion

    base = [(0, 3, .8), (8, 11, .8)]
    proposals = (base, [(0, 7, .9), (12, 15, .9)], [(0, 11, .99)])
    text = "ABC DEF GHI JKL"
    weights = numpy.zeros_like(next(fusion.features(text, proposals))[2])
    weights[2:4] = 1
    assert fusion.fuse(text, proposals, weights, False, True) == [(0, 7, .9), base[1]]
    assert fusion.fuse(text, proposals, weights, True) == [*base, (12, 15, .9)]


def test_kk_fusion_endings_require_support_and_never_override_baseline():
    import kk_org_fusion as fusion

    row = dict(dataset="kaznerd-train", text="ABCD EFGH", spans=[[0, 4, "ORGANIZATION"]],
               annotation={"coverage": "complete", "human_verified": True})
    assert not fusion.learn_endings([row] * 4)
    keys = fusion.learn_endings([row] * 5)
    assert keys == {("word", "abcd")}
    base = [(0, 2, .9)]
    assert fusion.extend(row["text"], [base, [(0, 4, .95), (5, 9, .99)]], keys) == base
    with pytest.raises(ValueError, match="inadmissible"):
        fusion.learn_endings([row | {"unknown": [[0, 4]]}])


def test_kk_oof_groups_duplicates_and_holds_each_index_once():
    import kk_org_oof as oof

    rows = [{"text": f"Example {i} {hashlib.sha256(str(i).encode()).hexdigest()}"} for i in range(20)]
    rows += [rows[0], {"text": rows[1]["text"].upper()}]
    held_once = []
    for _, train, held in oof.folds(rows):
        assert not set(train).intersection(held)
        assert (0 in held) == (20 in held)
        assert (1 in held) == (21 in held)
        held_once.extend(held)
    assert sorted(held_once) == list(range(len(rows)))


def test_kk_oof_does_not_use_boundaries_or_unknown_as_negatives():
    import kk_org_oof as oof

    row = dict(dataset="kaznerd-train", text="ABC DEF GHI JKL",
               spans=[[0, 7, "ORGANIZATION"], [12, 15, "ORGANIZATION"]],
               annotation={"coverage": "complete", "human_verified": True})
    assert oof.hardness(row, [(0, 3, .8), (8, 11, .9)]) == {
        "negative": 1, "boundary": 1, "exact": 0, "missed": 1}
    for patch in ({"dataset": "kaznerd-valid"}, {"unknown": [[8, 11]]},
                  {"annotation": {"coverage": "complete", "human_verified": False}},
                  {"annotation": {"coverage": "partial", "human_verified": True}}):
        with pytest.raises(ValueError, match="unauthorized"):
            oof.hardness(row | patch, [])


def test_kk_oof_focus_masks_context_without_converting_a_person_into_outside():
    import kk_org_oof as oof

    row = dict(dataset="kaznerd-train", text="ABC DEF GHI JKL",
               spans=[[0, 7, "ORGANIZATION"], [12, 15, "PERSON"]],
               annotation={"coverage": "complete", "human_verified": True})
    sample = oof.focused(row, [(0, 3, .8), (12, 15, .9)])
    assert sample["unknown"] == [[7, 12]]
    assert sample["spans"] == row["spans"]
    assert oof.focused(row, [(0, 7, .8)]) is None
    with pytest.raises(ValueError, match="offsets"):
        oof.focused(row, [(17, 20, .8)])


def test_kk_oof_screen_excludes_existing_protection_and_singletons():
    import kk_org_oof as oof

    base = [(0, 3, .8)]
    extra = [(0, 7, .97), (4, 7, .99), (8, 15, .98), (16, 23, .9)]
    assert oof.high_confidence(base, extra, "ABC DEF GHI JKL MNO PQR", [(10, 12)]) == [*base, extra[-1]]


def test_crossfit_gate_rejects_tampered_receipts(tmp_path):
    path = tmp_path / "gate.json"
    weights = numpy.zeros(21, dtype="<f4")
    row = dict(weights=weights.tolist(), loss=.4, sha256=kk_org_gate.sha(weights.tobytes()),
               input_sha256="matrix", backend="cpu")
    path.write_text(json.dumps(row))
    assert kk_org_gate.result(path, "matrix", "cpu") == row
    for change in (dict(weights=[0]), dict(input_sha256="other"), dict(backend="gpu"),
                   dict(sha256="invalid"), dict(loss=float("nan"))):
        path.write_text(json.dumps(row | change))
        with pytest.raises(ValueError, match="invalid gate"):
            kk_org_gate.result(path, "matrix", "cpu")


def test_crossfit_gate_preserves_occupied_spans_and_abstains():
    weights = numpy.zeros(21)
    weights[0] = 3
    text = "A B C D E F"
    base = [[0, 1, .7]]
    proposals = [[0, 3, .95], [2, 5, .95], [6, 7, .95], [8, 11, .9]]
    assert kk_org_gate.select(text, base, [[4, 5, "PERSON"]], proposals, "cpu", weights,
                              guarded=True) == base + [proposals[-1]]
    weights[0] = 0
    assert kk_org_gate.select(text, base, [], proposals, "cpu", weights) == base
    assert [kk_org_gate.design(numpy.zeros((1, 21)), mode).shape[1]
            for mode in ("cpu", "gpu", "tpu")] == [21, 211, 149]
    with pytest.raises(ValueError, match="invalid proposal"):
        kk_org_gate.vector(text, -1, 1, .8)


def test_context_features_and_training_shape(tmp_path):
    path = tmp_path / "local.f32"
    ids = kk_org_gate.context_ids("Ab", 0, 2)
    assert len(ids) == 16 and all(0 <= i < 65536 for i in ids)
    assert kk_org_gate.context_ids("ab", 0, 2) == ids
    assert kk_org_gate.context_ids("ab cd", 0, 2) != ids
    with pytest.raises(ValueError, match="alignment"):
        kk_org_gate.fit_context(numpy.zeros((2, 22)), [ids], path)
    assert not path.exists()


def test_uppercase_views_covers_organization_and_person_spans():
    rows = [
        {
            "text": "Contract signed with Acme Corp yesterday.",
            "spans": [[21, 30, "ORGANIZATION"]],
            "annotation": {"coverage": "complete"},
        },
        {
            "text": "Director Ivan Petrov approved.",
            "spans": [[9, 20, "PERSON"]],
            "annotation": {"coverage": "complete"},
        },
    ]
    views = train_transformer._uppercase_views(rows, prob=1.0)
    texts = {v["text"] for v in views}
    assert "Contract signed with ACME CORP yesterday." in texts
    assert "Director IVAN PETROV approved." in texts


def test_annotation_agreement_reports_exact_and_overlap_f1():
    from privacyguard.segments import Segment

    doc = annotation.Document(
        "doc-1", "grp-1", "src.txt", "0" * 64, "biz-legal", "ru",
        (Segment("0", "ООО Альфа и Бета"),), frozenset({"ORGANIZATION", "PERSON"}),
    )
    records = {"doc-1": (doc, {})}
    primary = {"doc-1": ((0, 0, 9, "ORGANIZATION", None),)}
    secondary = {"doc-1": ((0, 4, 9, "ORGANIZATION", None),)}
    report = annotation.agreement(records, primary, secondary, {"doc-1"})
    assert report["biz-legal"]["ORGANIZATION"] == {"both": 0, "first_only": 1, "second_only": 1}
    iaa = report["_iaa"]
    assert iaa["documents"] == 1 and iaa["disputed"] == 1
    assert iaa["ORGANIZATION"]["exact_f1"] == 0.0
    assert iaa["ORGANIZATION"]["overlap_first_matched"] == 1 and iaa["ORGANIZATION"]["overlap_f1"] == 1.0
