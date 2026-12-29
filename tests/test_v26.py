"""Structural E2 and private-free checks on archived V26 diagnostics."""
import hashlib
import json

import pytest

import v26
import v26_multi
from file_privacy import ROOT
from v25 import ORG


class Encoder:
    _threshold = {ORG: .75}

    def __init__(self, raw):
        self.calls = []
        self.raw = raw

    def applies_to(self, text):
        return "Қ" not in text

    def predict(self, texts):
        self.calls.append(texts)
        return [self.raw for _ in texts]


def test_selective_batch_original_offsets_and_conflicts():
    text = "🙂 Қала Банк"
    end = len(text)
    model = Encoder([(2, end, ORG, .75), (0, 2, ORG, 1.)])
    hit = (text, [(2, 6, ORG)])
    inputs = [hit, hit, (text, [(2, 6, ORG), (7, end, "PERSON")]),
              ("Other", [(0, 3, ORG)]), (text, []), (text*60, hit[1])]
    assert list(v26.propose(inputs, "joint", model)) == [[(2, end)], [(2, end)], [], [], [], []]
    assert model.calls == [[text]]
    assert text[2:end] == "Қала Банк"
    model.raw = [(2, end, ORG, .74), (-1, end, ORG, 1.), (2, end+1, ORG, 1.)]
    assert list(v26.propose([hit], "short", model)) == [[]]
    model.raw = [(2, end, ORG, 1.), (0, end, ORG, 1.)]
    assert list(v26.propose([hit], "short", model)) == [[]]


def test_original_anchor_requires_local_support_and_unambiguous_word():
    anchor = ("Alpha Beta", [(0, 10, ORG)])
    repeat = ("!Alpha Beta.", [(1, 6, ORG)])
    model = Encoder([])
    rows = [anchor, repeat, ("Alpha Beta", []), ("Alpha Betas", [(0, 5, ORG)]),
            ("Alpha Beta", [(0, 5, ORG), (6, 10, "PERSON")])]
    assert list(v26.propose(rows, "repeat", model)) == [[], [(1, 11)], [], [], []]
    assert not model.calls
    assert not any(v26.propose(rows + [("Alpha Gamma", [(0, 11, ORG)])], "repeat", model))
    assert not any(v26.propose([repeat], "repeat", model))


def test_batch_limit_and_failure_propagation(monkeypatch):
    model = Encoder([])
    lines = [(f"Қала {i}", [(0, 4, ORG)]) for i in range(65)]
    assert not any(v26.propose(lines, "short", model))
    assert list(map(len, model.calls)) == [32, 32, 1]
    with pytest.raises(ValueError, match="ARM"):
        list(v26.propose(lines, "unknown", model))
    monkeypatch.setattr(model, "predict", lambda texts: [])
    with pytest.raises(ValueError):
        list(v26.propose(lines, "short", model))

    def failed(texts):
        raise RuntimeError("UNAVAILABLE")

    monkeypatch.setattr(model, "predict", failed)
    with pytest.raises(RuntimeError, match="^UNAVAILABLE$"):
        list(v26.propose(lines, "joint", model))


def test_multi_requires_adjacent_fragments_without_outer_growth():
    text = " Қала Банк "
    pred = [(1, 5, ORG), (6, 10, ORG)]
    model = Encoder([(1, 10, ORG, .8)])
    lines = [(text, pred), (text, pred[:1]), (text.replace(" Б", ".Б"), pred),
             (text.replace(" Б", "аБ"), pred), (text, [pred[0], (6, 10, "PERSON")])]
    assert list(v26_multi.guarded(lines, "short", model)) == [[(1, 10)], [], [], [], []]
    assert model.calls == [[text]]
    model.raw = [(0, 10, ORG, .8)]
    assert not any(v26_multi.guarded(lines, "short", model))
    assert not v26_multi.fragments("Қала          Банк", [(0, 4, ORG), (14, 18, ORG)])


def test_archived_replay_and_exposure():
    folder = ROOT / "docs/quality/ml/v26-20261229"
    result = json.loads((folder / "results.json").read_bytes())
    register = json.loads((ROOT / "evaluation/models.json").read_bytes())
    record = next(r for r in register["research_compositions"] if r["id"] == "v26-org-late-20261229")
    assert record["status"] == "rejected" and not record["training"]
    assert result["qualification"] == "NOT_EVALUATED" and result["historical_rows_equal"]
    assert set(record["exposure"]["diagnostic"]) == set(result["sources"])
    for name, sha in result["scripts"].items():
        assert hashlib.sha256((ROOT / "evaluation" / (name+".py")).read_bytes()).hexdigest() == sha
    for path, sha in record["artifacts"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == sha
    for name in ("parity", "dev", "multi-dev", "load", "active"):
        obj = json.loads((folder / (name+".json")).read_bytes())
        assert obj["build"] == result["build"] and obj["qualification"] == "NOT_EVALUATED"
        if name.endswith("dev"):
            assert {k.split("/")[0] for k in obj["cells"]} == set(record["exposure"]["development"])
        if name == "parity":
            assert all(not c["batch_mismatch"] for c in obj["cells"].values())
        if name == "active":
            assert obj["script"] == hashlib.sha256((ROOT / "evaluation/org_active_load.py").read_bytes()).hexdigest()
            assert all(row["secondary_lines"] for row in obj["rows"]["multi"])
    pooled = result["panels"]["pooled"]
    for arm in ("multi", "joint"):
        assert pooled[arm]["all/ALL"]["newly_leaking"] == 0
        assert pooled[arm]["all/PERSON"]["base"] == pooled[arm]["all/PERSON"]["candidate"]
        for language in ("en", "ru"):
            assert result["diagnostics"][language]["transitions_"+arm]["changed"] == 0
        assert result["restore"][arm] == {"NA": 1, "PASS": 47}
    assert pooled["multi"]["all/ALL"]["newly_clean"] == 2
    assert pooled["multi"]["all/ORGANIZATION"]["candidate"]["full"] == 483
    assert pooled["joint_vs_disabled"]["all/ORGANIZATION"]["newly_clean"] == 4
    for c in result["diagnostics"].values():
        assert c["multi"]["outside_org"] == c["base"]["outside_org"]
