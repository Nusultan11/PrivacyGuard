"""Detection-only character folding with reversible source coordinates."""

from dataclasses import dataclass, field
from unicodedata import decimal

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


def _fold_space_or_digit(match: regex.Match) -> str:
    digit = decimal(match[0], None)
    return " " if digit is None else str(digit)


@dataclass(frozen=True, slots=True)
class DetectionText:
    text: str = field(repr=False)
    offsets: tuple[int, ...] = field(default=(), repr=False)

    @classmethod
    def from_source(cls, source: str) -> "DetectionText":
        if source.isascii():
            return cls(source)
        folded = _NON_ASCII_VARIANT.sub(_fold_space_or_digit, source.translate(_FOLD))
        if _FORMAT.search(folded) is None:
            return cls(folded)
        kept = [(index, char) for index, char in enumerate(folded) if not _FORMAT.fullmatch(char)]
        return cls("".join(char for _, char in kept), tuple(index for index, _ in kept))

    def source_range(self, start: int, end: int) -> tuple[int, int]:
        if not 0 <= start < end <= len(self.text):
            raise ValueError
        if self.offsets:
            return self.offsets[start], self.offsets[end - 1] + 1
        return start, end
