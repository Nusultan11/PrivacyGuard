"""One private request over stdin/stdout. Never emit exception details."""

import json
import sys

from .document_ir import MAX_INPUT, MAX_OUTPUT, DocumentFormat, IngestionError, Issue


def extract(blob: bytes, format: DocumentFormat, options: list):
    from ._document_extract import Inventory

    inventory = Inventory()
    if format is DocumentFormat.PDF:
        from ._extract_pdf import extract_pdf

        extract_pdf(blob, inventory)
    elif format is DocumentFormat.DOCX:
        from ._extract_docx import extract_docx

        extract_docx(blob, inventory)
    elif format is DocumentFormat.XLSX:
        from ._extract_xlsx import extract_xlsx

        extract_xlsx(blob, options[2], inventory)
    elif format is DocumentFormat.PPTX:
        from ._extract_pptx import extract_pptx

        extract_pptx(blob, inventory)
    elif format is DocumentFormat.TEXT:
        from ._extract_text import extract_text

        extract_text(blob, options, inventory)
    else:
        from ._extract_csv import extract_csv

        extract_csv(blob, options, inventory)
    return inventory.wire()


def main() -> int:
    import os

    if os.name == "nt":
        from ._win_sandbox import verify_worker_isolation as verify_isolation
    else:
        from ._parser_isolation import verify_isolation
    from ._parser_protocol import READY
    from ._extract_csv import DELIMITERS, ENCODINGS

    try:
        verify_isolation()
    except Exception:
        return 2
    reader, writer = sys.stdin.buffer, sys.stdout.buffer
    writer.write(READY)
    writer.flush()
    try:
        request = json.loads(reader.readline(256))
        edits = None
        if type(request) is list and len(request) == 5 and request[0] == "write":
            _, raw_format, length, options, edits_length = request
            if type(edits_length) is not int or not 0 < edits_length <= MAX_OUTPUT:
                return 3
            raw_edits = reader.read(edits_length)
            if len(raw_edits) != edits_length:
                return 3
            edits = json.loads(raw_edits.decode("utf-8"))
        else:
            raw_format, length, options = request
        format = DocumentFormat(raw_format)
        encoding, delimiter, header = options
        if (
            type(length) is not int or not 0 < length <= MAX_INPUT
            or encoding not in (None, *ENCODINGS) or delimiter not in (None, *DELIMITERS)
            or type(header) is not bool
        ):
            return 3
        blob = reader.read(length)
        if len(blob) != length or reader.read(1):
            return 3
        if format in (DocumentFormat.CSV, DocumentFormat.TEXT) and blob.startswith((
            b"%PDF-", b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\xd0\xcf\x11\xe0",
        )):
            raise IngestionError(Issue.FORMAT_INVALID)
        if edits is not None:
            from ._write_document import write_document

            try:
                document = write_document(blob, format, options, edits)
            except (MemoryError, OverflowError, RecursionError):
                raise IngestionError(Issue.RESOURCE_LIMIT) from None
            if len(document) > MAX_INPUT:
                raise IngestionError(Issue.RESOURCE_LIMIT)
            writer.write(json.dumps(["ok", len(document)]).encode("ascii") + b"\n" + document)
            writer.flush()
            return 0
        try:
            output = ["ok", extract(blob, format, options)]
            result = json.dumps(output, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(result) > MAX_OUTPUT:
                raise IngestionError(Issue.RESOURCE_LIMIT)
        except MemoryError:
            raise IngestionError(Issue.RESOURCE_LIMIT) from None
        except OverflowError:
            raise IngestionError(Issue.RESOURCE_LIMIT) from None
    except IngestionError as error:
        result = json.dumps(["error", error.code]).encode("ascii")
    except Exception:
        result = b'["error","FORMAT_INVALID"]'
    writer.write(result)
    writer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
