"""Regression checks on historical aggregate receipts. No recognition data is loaded."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
import v19_reconcile as audit  # noqa: E402


def test_v19_published_pairs_match_receipts():
    assert audit.render() == (audit.STUDY / "historical-pairs.md").read_text(encoding="utf-8")


def test_unsupported_cap_metric_is_rejected():
    cap = audit.read("confirm-v19-ref")["results"][0]
    cap["metrics"]["ORGANIZATION"]["overlap"]["precision"] = 1.0
    with pytest.raises(ValueError, match="unsupported metric"):
        audit.reconcile(cap, {}, "candidate")


def test_category_and_aggregate_are_checked_separately():
    row = audit.read("confirm-v19-test")["results"][0]
    points = audit.read("bootstrap-test")["parts"][row["dataset"] + "/" + row["part"]]
    row["metrics"]["PERSON"]["exact"]["f1"] = 1.0
    with pytest.raises(ValueError, match="PERSON"):
        audit.reconcile(row, points, "candidate")
    row["document_privacy"]["false_positive_density_per_1k_words"] = 0
    with pytest.raises(ValueError, match="FP"):
        audit.reconcile(row, points, "candidate")
