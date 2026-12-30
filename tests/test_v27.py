"""Structural controls only. No generated recognition evidence."""
import json

import pytest

import v27
import v27_eval
from file_privacy import ROOT
from v27 import ORG


@pytest.mark.parametrize("ends", [False, True])
def test_offsets_and_adjacent_mentions(ends):
    ts = v27.tokens("🙂 A-B C D")
    spans = [(2, 5, ORG), (6, 7, ORG), (8, 9, "LOCATION")]
    tags = v27.encode(ts, spans, ends)
    assert tags == (["O", "B", "I", "E", "S", "O"] if ends else ["O", "B", "I", "I", "B", "O"])
    assert list(v27.decode(ts, tags)) == [(2, 5), (6, 7)]
    assert len(v27.inputs(ts)) == len(ts)


def test_incomplete_alignment_and_conflict():
    ts = v27.tokens("ABC DEF")
    assert v27.encode(ts, [(0, 2, ORG)], True) is None
    with pytest.raises(ValueError, match="OVERLAP"):
        v27.encode(ts, [(0, 7, ORG), (4, 7, ORG)], True)
    with pytest.raises(ValueError):
        list(v27.decode(ts, ["O"]))
    assert v27_eval.predict(None, "A " * 513) == []


def test_corrupted_weights(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "pycrfsuite", object())
    (tmp_path/"joint.crf").write_bytes(b"invalid")
    (tmp_path/"train.json").write_text(json.dumps({"models": {"joint": {"sha256": "0"*64}}}))
    with pytest.raises(ValueError, match="WEIGHTS"):
        v27_eval.load(tmp_path, "joint")


def test_registered_research():
    folder = ROOT/"docs/quality/ml/v27-20261230"
    train, dev, audit, results, load = [
        json.loads((folder/(name+".json")).read_bytes()) for name in ("train", "dev", "audit", "results", "load")]
    # The original Windows writer appended one CRLF after the LF source body.
    assert train["code"] == results["scripts"]["v27.py"]
    assert dev["code"] == results["scripts"]["v27_eval.py"]
    for name, digest in results["scripts"].items():
        source = (ROOT/"evaluation"/name).read_bytes()
        assert source.endswith(b"\n")
        assert v27.sha(source[:-1] + b"\r\n") == digest
    assert audit["order_verified"] and audit["draws"] == sum(s["counts"]["used"] for s in train["sources"].values())
    assert train["models"]["bio"]["order"] == train["models"]["ends"]["order"]
    register = json.loads((ROOT/"evaluation/models.json").read_bytes())
    for arm, model in train["models"].items():
        item = next(m for m in register["models"] if m["id"] == f"crf-org-v27-{arm}-20261230")
        assert item["status"] == "rejected" and item["artifacts"][0]["sha256"] == model["sha256"]
        assert set(item["exposure"]["development"]) == set(dev["sources"])
    assert dev["build"] == results["build"] == load["build"]
    assert load["weights"] == train["models"]["joint"]["sha256"]
    for key, cell in dev["cells"].items():
        assert all(s[ORG]["gold"] == audit["dev"][key]["gold"] for s in cell["counts"].values())
        assert all("LOCATION" not in s for s in cell["counts"].values())
    assert results["replay"] == ["bridge", "multi"]
    assert results["qualification"] == "NOT_EVALUATED"
    assert results["panels"]["all"]["base"]["all/ORGANIZATION"]["base"]["full"] == 477
