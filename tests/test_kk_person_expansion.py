"""E2 checks for the training audit and reserve partition, without ML inference."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))

import kk_person_expansion as kk  # noqa: E402
import annotate_run  # noqa: E402


def test_reserve_rejects_different_calibration(tmp_path, monkeypatch):
    monkeypatch.setattr(annotate_run, "kk_calibration_passed", lambda _: True)
    roles = {"extractors": ["a", "b"], "adjudicator": "a", "verifier": "b"}
    specs = {k: {"repo": k, "revision": "0" * 40, "licence": "fixture"} for k in ("a", "b")}
    with pytest.raises(SystemExit, match="matching Kazakh calibration"):
        annotate_run.execute("kk-reserve", tmp_path / "out", specs, roles, None,
                             cache=tmp_path / "cache", data_cache=tmp_path, profile="kazakh-gpu",
                             legal_acts=43, calibration={"stage": "calibrate", "models": {}})


def test_reserve_matches_frozen_extension_only():
    selection = json.loads((ROOT / "docs/quality/ml/fresh-eval-20261204/kk-select/selection.json")
                           .read_text(encoding="utf-8"))
    expected = {(r["id"], r["family"], r["tier"]) for r in selection["extension"]}
    actual = {(code, family, "b") for family, codes in kk.RESERVE.items() for code in codes.split()}
    assert actual == expected and len(actual) == 43
    assert not {r["id"] for r in selection["documents"]} & {code for code, _, _ in actual}


def test_signals_distinguish_partial_and_missing():
    rows = ["сөзА.Б. ТЕСТОВ", "Тестұлы", "А. Тестова"]
    counts = kk.audit(rows, [(0, 8, 14, "PERSON", 1), (1, 0, 7, "ORGANIZATION", None),
                             (2, 0, 10, "PERSON", 2)])
    assert counts["glued_partial"] == counts["initial_partial"] == counts["uppercase_partial"] == 1
    assert counts["patronymic_absent"] == counts["initial_covered"] == 1
    assert counts["mentions"] == 2


def test_inventory_excludes_previous_records_and_repeated_content():
    def row(key, lines):
        return {"source_record": key, "segments": lines}

    prior = [row("a", ["X", "Y"])]
    pool = [row("a", ["new"]), row("b", ["x", "y", "z"]), row("c", ["other"]), row("d", ["OTHER"])]
    assert list(kk.expansion(prior, pool, str.lower)) == [pool[2]]


def test_unresolved_initials_and_overlaps_are_unknown():
    short = (0, 3, 9, "PERSON")
    correct = (1, 0, 9, "PERSON")
    doc = {"segments": ["А. Тестов", "Б. Тестов", "В. Тестов", "Тест"]}
    accepted, unknown = kk.consensus(doc, {
        "a": [short, correct, (3, 0, 4, "PERSON")],
        "b": [short, correct],
        "c": [correct],
    })
    assert accepted == {correct}
    assert unknown == [(0, 0, 9), (2, 0, 9), (3, 0, 4)]


def test_selection_preserves_previous_document_eligibility():
    import annotation
    from kk_person_disjoint import select

    def document(key, group, line):
        return annotation.document({"document_id": key, "source_group": group, "source_record": key,
                                    "source_sha256": annotation.digest(key.encode()), "domain": "test",
                                    "language": "kk", "segments": [line]}, frozenset({"PERSON"}))

    item = {"id": "candidate", "format": annotation.AI_FORMAT, "role": "held_out", "labels": {"PERSON": "PERSON"}}
    old = document("old", "prior", "First line")
    repeated = document("same", "different", "First line")
    linked = document("linked", "prior", "Second line")
    fresh = document("fresh", "fresh", "Third line")
    previous = [({**item, "id": "earlier"}, [old], ["reference"])]
    assert select(previous, item, [repeated, linked, fresh]) == [fresh]
