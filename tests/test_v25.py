"""V25 E2 structural checks, never quality evidence."""
import hashlib
import json

import pytest

from file_privacy import ROOT

import v25_bridge
import v25_run
from v25 import ORG
from v25_report import paired


def test_bridge_keeps_offsets_and_refuses_conflicts():
    text = "🙂 A B C"
    raw = [(2, 7, ORG, .8)]
    pred = [(2, 3, ORG), (6, 7, ORG)]
    assert list(v25_bridge.bridge(text, pred, raw, .8)) == [(2, 7)]
    assert not list(v25_bridge.bridge(text, pred, raw, .81))
    for items in ([], [*pred, (4, 5, "PERSON")], [(2, 7, ORG)]):
        assert not list(v25_bridge.bridge(text, items, raw, .8))
    assert not list(v25_bridge.bridge(text, pred, [(-1, 7, ORG, 1), (2, 8, ORG, 1)], .8))
    assert v25_run.proposals(text, pred, [(2, 7)], set()) == ([], [])
    assert v25_run.proposals(text, pred[:1], [(2, 7)], set()) == ([(2, 7)], [])


def test_repeat_no_substrings_or_existing_spans():
    text = "ABC ABCD ABC ABC"
    assert v25_run.proposals(text, [(0, 3, "PERSON")], [], {"ABC", "AB", "Abc"}) == (
        [], [(9, 12), (13, 16)])
    assert v25_run.proposals(text, [], [], set()) == ([], [])


def test_panel_fails_closed():
    with pytest.raises(ValueError, match="PANEL"):
        paired([], {}, {}, {})


def test_measured_tradeoffs_and_omission():
    folder = ROOT / "docs/quality/ml/v25-20261229"
    receipt = json.loads((folder / "results.json").read_bytes())
    assert receipt["qualification"] == "NOT_EVALUATED" and receipt["historical_cells_equal"]
    pooled = receipt["panels"]["pooled"]
    assert pooled["bridge"]["all/ALL"]["newly_clean"] == 5
    assert pooled["bridge"]["all/ALL"]["newly_leaking"] == 0
    assert pooled["combined"]["all/ALL"]["candidate"]["fp"] > pooled["extend"]["all/ALL"]["candidate"]["fp"]
    for arm in ("bridge", "extend", "combined"):
        assert pooled[arm]["all/PERSON"]["base"] == pooled[arm]["all/PERSON"]["candidate"]
        assert pooled["restore"][arm] == {"NA": 1, "PASS": 47}
    recipe = json.loads((folder / "recipe.json").read_bytes())
    assert recipe["cap"]["blocked_train"] == recipe["cap"]["collisions"]["source_group"] == 180
    assert sum(r["draws"] for r in recipe["sources"].values()) + sum(recipe["uppercase"].values()) == 306397
    assert "cap-us-court-ai-v2" not in recipe["sources"]


def test_research_code_pins_and_intake_separation():
    folder = ROOT / "docs/quality/ml/v25-20261229"
    result = json.loads((folder / "results.json").read_bytes())
    register = json.loads((ROOT / "evaluation/models.json").read_bytes())
    record = next(r for r in register["research_compositions"] if r["id"] == "v25-org-boundary-20261229")
    assert record["status"] == "rejected" and not record["training"]
    for path, sha in record["artifacts"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == sha
    for name, sha in result["scripts"].items():
        assert hashlib.sha256((ROOT / "evaluation" / name).read_bytes()).hexdigest() == sha
    intake = json.loads((folder / "intake.json").read_bytes())
    sources = json.loads((ROOT / "evaluation/datasets.json").read_bytes())["datasets"]
    assert not {r["sha256"] for r in intake["acquisition_candidates"]} & {r["sha256"] for r in sources}
