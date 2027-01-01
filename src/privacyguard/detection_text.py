"""Detection-only character folding with reversible source coordinates."""

from bisect import bisect_left
from dataclasses import dataclass, field
from unicodedata import decimal, is_normalized, normalize

import regex


_FOLD = str.maketrans({
    "＠": "@", "．": ".", "。": ".", "｡": ".", "＋": "+", "－": "-",
    "（": "(", "）": ")", "：": ":", "＝": "=", "＃": "#",
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "−": "-",
    **{chr(code): chr(code - 0xFEE0)
       for start, stop in ((0xFF21, 0xFF3A), (0xFF41, 0xFF5A))
       for code in range(start, stop + 1)},
})
_NON_ASCII_VARIANT = regex.compile(r"(?V1)[\p{Nd}\p{Zs}--[0-9 ]]")
# Keep joiners and bidi controls in the source. A match spanning any removed
# control is unconfirmed and therefore cannot become a reversible reference.
_FORMAT = regex.compile(r"[\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")
_CLUSTER = regex.compile(r"\X")
# A Cyrillic "О" typed among digits (a keyboard-layout slip or a disguise) reads as zero: "+7 7О1 234"
# (detection.v22). One character for one, so source coordinates stay exact.
_DIGIT_O = regex.compile(r"(?<=[0-9][ \u00a0.()-]?)[Оо](?=[ \u00a0.()-]?[0-9])")
_HAS_ASCII_DIGIT = regex.compile(r"[0-9]")


def _fold_space_or_digit(match: regex.Match) -> str:
    digit = decimal(match[0], None)
    return " " if digit is None else str(digit)


@dataclass(frozen=True, slots=True)
class DetectionText:
    text: str = field(repr=False)
    offsets: tuple[int, ...] = field(default=(), repr=False)
    ends: tuple[int, ...] = field(default=(), repr=False)
    omissions: tuple[int, ...] = field(default=(), repr=False)

    @classmethod
    def from_source(cls, source: str) -> "DetectionText":
        if source.isascii():
            return cls(source)
        folded = _NON_ASCII_VARIANT.sub(_fold_space_or_digit, source.translate(_FOLD))
        if _HAS_ASCII_DIGIT.search(folded) is not None:
            folded = _DIGIT_O.sub("0", folded)
        omissions = tuple(match.start() for match in _FORMAT.finditer(folded))
        if not omissions and is_normalized("NFC", folded):
            return cls(folded)
        omitted = set(omissions)
        kept = tuple(index for index in range(len(folded)) if index not in omitted)
        cleaned = "".join(folded[index] for index in kept) if omissions else folded
        if is_normalized("NFC", cleaned):
            return cls(cleaned, kept, omissions=omissions)
        parts, starts, ends = [], [], []
        for match in _CLUSTER.finditer(cleaned):
            start, end = match.span()
            part = normalize("NFC", match[0])
            parts.append(part)
            if part == match[0]:
                starts.extend(kept[start:end])
                ends.extend(index + 1 for index in kept[start:end])
            else:
                starts.extend([kept[start]] * len(part))
                ends.extend([kept[end - 1] + 1] * len(part))
        return cls("".join(parts), tuple(starts), tuple(ends), omissions)

    def source_range(self, start: int, end: int) -> tuple[int, int]:
        if not 0 <= start < end <= len(self.text):
            raise ValueError
        if self.offsets:
            right = self.ends[end - 1] if self.ends else self.offsets[end - 1] + 1
            return self.offsets[start], right
        return start, end

    def uncertain_range(self, start: int, end: int) -> bool:
        """Return whether a match omits controls or cuts a transformed cluster."""
        left, right = self.source_range(start, end)
        omission = bisect_left(self.omissions, left)
        return (
            (omission < len(self.omissions) and self.omissions[omission] < right)
            or bool(self.ends and (
                (start > 0 and self.ends[start - 1] > left)
                or (end < len(self.text) and self.offsets[end] < right)
            ))
        )
