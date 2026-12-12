"""Held-out reserve selection (E2 only).

Fixtures are synthetic and test behaviour, never recognition quality (QR-02).
"""

import json
import sys
import types
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))

import annotation  # noqa: E402
import heldout_cohort  # noqa: E402
import real_data  # noqa: E402


def test_verified_shard_download_streams_and_publishes_only_after_pin_check(tmp_path, monkeypatch):
    import hashlib
    import io
    import urllib.request

    class Response(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 1024 * 1024
            return super().read(size)

    data = b"x" * (1024 * 1024 + 4)
    path = tmp_path / "ruslawod_01.parquet"
    path.write_bytes(b"previous")
    args = types.SimpleNamespace(out=tmp_path)
    monkeypatch.setattr(heldout_cohort, "shard_urls",
                        lambda: {"01": ("https://example.test/fixture", hashlib.sha256(data).hexdigest())})
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: Response(data[:-1]))
    with pytest.raises(SystemExit, match="checksum mismatch"):
        heldout_cohort.command_download(args)
    assert path.read_bytes() == b"previous" and list(tmp_path.iterdir()) == [path]
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: Response(data))
    heldout_cohort.command_download(args)
    assert path.read_bytes() == data


@pytest.mark.parametrize("limit", [4, 5])
def test_verified_snapshot_survives_cache_changes(tmp_path, monkeypatch, limit):
    import hashlib

    path = tmp_path / "fixture.parquet"
    path.write_bytes(b"first")
    sha = hashlib.sha256(b"first").hexdigest()
    monkeypatch.setattr(heldout_cohort, "_MEMORY_SNAPSHOT", limit)
    with heldout_cohort._verified_snapshot(path, sha) as snapshot:
        path.write_bytes(b"other")
        assert (snapshot if isinstance(snapshot, bytes) else snapshot.read()) == b"first"
    with pytest.raises(SystemExit, match="checksum mismatch"):
        with heldout_cohort._verified_snapshot(path, sha):
            pytest.fail("unverified bytes exposed")


def _act(identifier, date, number, heading, text):
    return {"pravogovruNd": identifier, "docdateIPS": date, "docNumberIPS": number, "headingIPS": heading,
            "doc_typeIPS": "Постановление", "textIPS": text}


def _words(seed, count=120):
    return " ".join(f"{seed}слово{index}" for index in range(count))


def test_private_subject_pattern_matches_the_learning_parser():
    assert heldout_cohort.PRIVATE_SUBJECT_ACT.pattern == real_data.PRIVATE_SUBJECT_ACT.pattern
    sample = 'Передать АО "Ромашка" и ООО «Лютик»; ПАОX "нет"; ОАО «\n»'
    assert ([m.span() for m in heldout_cohort._COMPANY.finditer(sample)]
            == [m.span() for m in real_data._COMPANY_IN_ACT.finditer(sample)] == [(9, 21), (24, 35)])


def test_citation_keys_survive_unicode_normalization():
    keys = heldout_cohort.cited_keys({"headingIPS": "О внесении изменений в постановление от 1.02.2003 г. № 10-р"})
    assert keys == {"01.02.2003#10-р"}
    assert heldout_cohort.act_key("01.02.2003", "10-Р") == "01.02.2003#10-р"


def test_citation_keys_catch_russian_textual_month_dates():
    keys = heldout_cohort.cited_keys({
        "headingIPS": "О внесении изменений в постановление от 15 мая 2020 года № 123-ФЗ и от 3 января 1995 г. N 45"
    })
    assert keys == {"15.05.2020#123-фз", "03.01.1995#45"}
    learning = [_act("1", "15.05.2020", "123-ФЗ", "О порядке", _words("а"))]
    reserve = [_act("2", "01.06.2021", "55", "О внесении изменений в закон от 15 мая 2020 г. № 123-ФЗ", _words("б"))]
    counts = Counter()
    families, _ = heldout_cohort.select(reserve, learning, counts)
    assert counts["excluded_family_in_learning"] == 1
    assert not any(families.values())


def test_selection_excludes_learning_families_private_subjects_and_learning_text():
    learning = [
        _act("1", "01.02.2003", "10", "О порядке", _words("а")),
        _act("2", "03.04.2005", "20", "О внесении изменений в указ от 07.08.2009 № 30", _words("б")),
    ]
    reserve = [
        _act("11", "05.06.2010", "7", "О внесении изменений в постановление от 01.02.2003 № 10", _words("в")),
        _act("12", "07.08.2009", "30", "Об утверждении положения", _words("г")),  # amended by a learning act
        _act("13", "05.06.2011", "8", "О награждении медалью", _words("д")),
        _act("14", "05.06.2012", "9", "О копии", _words("а")),
        _act("15", "05.06.2013", "11", "О порядке учета", "коротко"),
        _act("16", "05.06.2014", "12", "О назначении на должность", _words("е")),
    ]
    counts = Counter()
    families, population = heldout_cohort.select(reserve, learning, counts)
    assert counts["excluded_family_in_learning"] == 2
    assert counts["excluded_private_subject"] == 1
    assert counts["excluded_duplicate_of_learning_text"] == 1
    assert counts["excluded_length_short"] == 1
    assert {row["id"] for bucket in families.values() for row in bucket} == {"16"}
    assert population == {"administrative-personnel": 1}


def test_selection_keeps_one_document_per_reserve_family_and_ignores_input_order():
    reserve = [
        _act("21", "01.01.2015", "1", "О комиссии по делам", _words("ж")),
        _act("22", "02.02.2016", "2", "О внесении изменений в постановление от 01.01.2015 № 1", _words("з")),
        _act("23", "03.03.2017", "3", "О порядке", 'АО "Ромашка" ' + _words("и")),
        _act("24", "04.04.2018", "4", "О порядке", _words("к")),
    ]
    first = heldout_cohort.select(reserve, [])[0]
    second = heldout_cohort.select(list(reversed(reserve)), [])[0]
    ids = lambda result: {name: [row["id"] for row in bucket] for name, bucket in result.items()}  # noqa: E731
    assert ids(first) == ids(second)
    chosen = [row["id"] for bucket in first.values() for row in bucket]
    assert len({"21", "22"} & set(chosen)) == 1
    assert {"23", "24"} <= set(chosen)
    assert ids(first)["administrative-corporate"] == ["23"]


def test_near_duplicates_inside_the_reserve_are_not_both_selected():
    text = _words("л", 300)
    reserve = [_act("31", "01.01.2015", "1", "О порядке", text),
               _act("32", "02.01.2015", "2", "О порядке", text + " дополнение")]
    counts = Counter()
    families, _ = heldout_cohort.select(reserve, [], counts)
    assert sum(len(bucket) for bucket in families.values()) == 1
    assert counts["skipped_near_duplicate_in_reserve"] == 1


def test_substantive_learning_shingle_overlap_above_20pct_is_excluded():
    shared = _words("совп", 40)
    learning = [_act("1", "01.01.2015", "1", "О порядке", shared + " " + _words("уч", 80))]
    # 30% substantive overlap (< 50% raw threshold) must still be excluded
    reserve = [_act("2", "02.02.2016", "2", "О другом", shared + " " + _words("рез", 80))]
    counts = Counter()
    families, _ = heldout_cohort.select(reserve, learning, counts)
    assert counts["excluded_substantive_near_duplicate_of_learning_text"] == 1
    assert not any(families.values())


def test_reserve_shards_never_enter_learning_and_stay_selection_only():
    reserve, learning = heldout_cohort.pins()
    assert set(reserve) == {f"{index:02d}" for index in range(1, 9)}
    assert set(learning) == {"09", "10", "11"}
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    candidate = next(item for item in registry["acquisition_candidates"] if item["id"] == heldout_cohort.CANDIDATE)
    assert all(entry["url"].endswith(f"/ruslawod_{shard}.parquet") and "2e7fab2ae7f6" in entry["url"]
               for shard, entry in candidate["reserve_shards"].items())
    use = candidate["approved_runtime_use"]
    assert "No PrivacyGuard detector, model, training or tuning reads the unselected reserve" in use
    assert "registered annotation models of evaluation/annotate_run.py" in use


def test_inventory_from_selection_is_accepted_by_the_annotation_tool(tmp_path, monkeypatch):
    reserve, _ = heldout_cohort.pins()
    rows = [_act("41", "01.01.2015", "1", "О назначении", "Назначить\n\n" + _words("м") + "\n<a href='x'>ссылка</a>")]
    monkeypatch.setattr(heldout_cohort, "shard_rows", lambda path, sha: iter(rows if path.name.endswith("01.parquet")
                                                                             else []))
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"seed": heldout_cohort.SEED, "reserve_shards": reserve, "documents": [
        {"id": "41", "family": "administrative-personnel", "source_group": "rlod-family-0123456789abcdef"}]}),
        encoding="utf-8")
    out = tmp_path / "cohort"
    out.mkdir()
    args = types.SimpleNamespace(shards=tmp_path, selection=selection, out=out, part="documents")
    assert heldout_cohort.command_inventory(args) == 0
    records = annotation.inventory((out / "inventory.json").read_bytes())
    doc, row = records["rlod-41"]
    assert doc.domain == "administrative-personnel" and doc.targets == {"PERSON", "ORGANIZATION"}
    assert all("<" not in segment.text and segment.text.strip() for segment in doc.segments)
    assert annotation.digest((out / "raw" / doc.source_record).read_bytes()) == doc.source_sha256
    selection.write_text(json.dumps({"seed": "other", "reserve_shards": reserve, "documents": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        heldout_cohort.command_inventory(types.SimpleNamespace(shards=tmp_path, selection=selection,
                                                               out=tmp_path / "second", part="documents"))
    extension = {"seed": heldout_cohort.SEED, "reserve_shards": reserve, "documents": [], "extension": [
        {"id": "41", "family": "administrative-personnel", "source_group": "rlod-family-0123456789abcdef"}]}
    texts = {}
    inventory = heldout_cohort.build_inventory(tmp_path, extension, "extension", texts)
    assert [row["document_id"] for row in inventory["documents"]] == ["rlod-41"] and list(texts) == ["ruslawod-41.txt"]
