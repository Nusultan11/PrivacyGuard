"""Strict, lossless CSV fields with decoded-source offsets."""

import codecs
import re

from ._document_extract import Inventory
from .document_ir import MAX_ITEMS, MAX_VALUE, IngestionError, Issue, ValueKind


DELIMITERS = (",", ";", "\t", "|")
ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be", "cp1251", "cp1252")
_BOMS = ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
         (codecs.BOM_UTF16_BE, "utf-16-be"))


def _decode(blob: bytes, encoding: str | None) -> str:
    if blob.startswith((codecs.BOM_UTF32_BE, codecs.BOM_UTF32_LE)):
        raise IngestionError(Issue.ENCODING_INVALID)
    for bom, detected in _BOMS:
        if blob.startswith(bom):
            if encoding not in (None, detected):
                raise IngestionError(Issue.ENCODING_INVALID)
            blob, encoding = blob[len(bom):], detected
            break
    try:
        text = blob.decode(encoding or "utf-8", errors="strict")
    except UnicodeError:
        raise IngestionError(Issue.ENCODING_INVALID) from None
    if any(ord(char) < 32 and char not in "\r\n\t" for char in text):
        raise IngestionError(Issue.ENCODING_INVALID)
    return text


def _rows(text: str, delimiter: str):
    sep = re.escape(delimiter)
    field = re.compile(rf'(?:"((?:[^"]|"")*)"|([^"\r\n{sep}]*))({sep}|\r\n|\n|\r|\Z)')
    position = width = count = 0
    row = []
    while position < len(text) or row:
        match = field.match(text, position)
        if match is None:
            raise IngestionError(Issue.CSV_STRUCTURE_INVALID)
        quoted, plain, terminator = match.groups()
        raw = plain if quoted is None else quoted
        if len(raw) > 2 * MAX_VALUE or len(row) >= 16_384 or count >= MAX_ITEMS:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        row.append((raw if quoted is None else raw.replace('""', '"'), position, match.start(3)))
        count += 1
        position = match.end()
        if terminator == delimiter:
            continue
        if width and len(row) != width:
            raise IngestionError(Issue.CSV_STRUCTURE_INVALID)
        width = len(row)
        yield row
        row = []


def extract_csv(blob: bytes, options: list, inventory: Inventory) -> None:
    encoding, delimiter, header = options
    text = _decode(blob, encoding)
    if not text:
        raise IngestionError(Issue.CSV_STRUCTURE_INVALID)
    if delimiter is None:
        candidates = []
        for candidate in DELIMITERS:
            try:
                widths = (len(row) for row in _rows(text, candidate))
                if next(widths) > 1:
                    for _ in widths:
                        pass
                    candidates.append(candidate)
            except IngestionError as error:
                if error.code is Issue.RESOURCE_LIMIT:
                    raise
        if len(candidates) != 1:
            raise IngestionError(Issue.CSV_DIALECT_AMBIGUOUS)
        delimiter = candidates[0]
    for row_number, row in enumerate(_rows(text, delimiter), 1):
        path = ("table", f"row.{row_number}")
        inventory.add(path, "header_row" if header and row_number == 1 else "row")
        for column, (value, start, end) in enumerate(row, 1):
            inventory.value((*path, f"cell.{column}"), value, ValueKind.TEXT if value else ValueKind.EMPTY,
                            lexical=text[start:end], source_range=(start, end))
