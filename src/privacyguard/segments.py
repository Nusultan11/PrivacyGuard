"""Immutable source text and the coordinate contract used by detectors."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Segment:
    """A source segment identified by an opaque, server-assigned ID."""

    segment_id: str
    text: str = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.segment_id, str) or not self.segment_id.strip():
            raise ValueError("Segment ID must be a non-empty string")
        if not isinstance(self.text, str):
            raise TypeError("Segment text must be a string")
        try:
            self.text.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("Segment text must be valid Unicode") from None

    def read_span(self, start: int, end: int) -> str:
        """Read a non-empty, half-open range in Unicode code points."""
        if type(start) is not int or type(end) is not int:
            raise TypeError("Span offsets must be integers")
        if not 0 <= start < end <= len(self.text):
            raise ValueError("Span lies outside the segment or is empty")
        return self.text[start:end]
