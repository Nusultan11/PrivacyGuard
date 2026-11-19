from dataclasses import FrozenInstanceError

import pytest

from privacyguard.segments import Segment


def test_span_preserves_unicode_code_points_and_original_bytes() -> None:
    raw = " 🙂Әлия e\u0301\r\n"
    segment = Segment("opaque-1", raw)

    assert segment.read_span(2, 6) == "Әлия"
    assert segment.read_span(7, 9) == "e\u0301"
    assert segment.read_span(0, len(raw)).encode("utf-8") == raw.encode("utf-8")


@pytest.mark.parametrize(("start", "end"), [(-1, 1), (0, 4), (2, 1), (1, 1)])
def test_span_rejects_invalid_bounds(start: int, end: int) -> None:
    with pytest.raises(ValueError, match="Span lies outside"):
        Segment("opaque-1", "ABC").read_span(start, end)


def test_span_rejects_boolean_offsets() -> None:
    with pytest.raises(TypeError, match="offsets must be integers"):
        Segment("opaque-1", "ABC").read_span(True, 2)


def test_empty_segment_has_no_non_empty_span() -> None:
    with pytest.raises(ValueError, match="Span lies outside"):
        Segment("opaque-1", "").read_span(0, 1)


def test_segment_is_immutable_and_repr_omits_source_text() -> None:
    segment = Segment("opaque-1", "private sample")

    assert "private sample" not in repr(segment)
    with pytest.raises(FrozenInstanceError):
        segment.text = "changed"


def test_segment_rejects_missing_id() -> None:
    with pytest.raises(ValueError, match="Segment ID"):
        Segment(" ", "ABC")


def test_segment_rejects_unpaired_surrogates() -> None:
    with pytest.raises(ValueError, match="valid Unicode"):
        Segment("opaque-1", "\ud800")
