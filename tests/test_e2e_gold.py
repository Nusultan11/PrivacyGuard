"""E2 controls for the original-file surface diagnostic."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))

from e2e_doc_quality import _gold_output  # noqa: E402


def test_published_adilet_reserve_cannot_be_fresh_confirmation():
    import doc_quality

    item = next(d for d in doc_quality.real_data.load_registry()["datasets"]
                if d["id"] == "kk-adilet-reserve-ai-20261212")
    status = doc_quality._check_dataset_admissibility(item)
    assert not status["text_level_independent_allowed"]
    assert "reported_before_exposed_benchmark" in status["disqualifications"]


def test_separate_categories_and_duplicate_surface_attribution():
    gold = [("PERSON", "Name"), ("ORGANIZATION", "Firm"), ("ORGANIZATION", "Firm")]
    result = _gold_output(gold, "name firm firm", "firm", {"name": 1, "firm": 1}, set())
    assert result["gold_total"] == 3
    assert result["by_category"]["ORGANIZATION"]["repeat_detection_misses"] == 2
    assert result["by_category"]["PERSON"]["protected_verified_in_output"] == 1
    assert result["residual_in_output"] == 2
    assert "firm" not in str(result)


def test_missing_output_is_unverified():
    result = _gold_output([("ORGANIZATION", "Firm")], "firm", None, {}, set())
    assert result["by_category"]["ORGANIZATION"]["output_verification_failures"] == 1
    assert result["output_protection_rate"] == 0
    assert result["document_leaked"] is None
