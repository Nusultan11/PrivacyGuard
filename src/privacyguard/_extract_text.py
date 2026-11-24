"""Plain text lines with decoded-source offsets."""

import re

from ._document_extract import Inventory
from ._extract_csv import _decode
from .document_ir import MAX_ITEMS, IngestionError, Issue, ValueKind


_LINE = re.compile(r"[^\r\n]*")


def extract_text(blob: bytes, options: list, inventory: Inventory) -> None:
    text = _decode(blob, options[0])
    inventory.add(("body",), "body")
    position = line = 0
    while True:
        match = _LINE.match(text, position)
        start, end = match.span()
        line += 1
        if line > MAX_ITEMS:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        value = text[start:end]
        inventory.value(("body", f"paragraph.{line}"), value, ValueKind.TEXT if value else ValueKind.EMPTY,
                        lexical=value, source_range=(start, end))
        if end == len(text):
            return
        position = end + (2 if text.startswith("\r\n", end) else 1)
