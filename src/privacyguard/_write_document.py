"""Worker-side writer: apply replacement spans while keeping the original structure.

The worker re-extracts the same document with node tracking, so every edit is
bound to the element the Core analysed. XML parts are patched at the byte level:
only the edited text nodes change, all markup, styles and other parts stay as they
were. Core verifies the result by extracting it again in a fresh worker.
"""

import io
import re
import zipfile
from xml.parsers import expat
from xml.sax.saxutils import escape

from ._document_extract import Inventory
from ._extract_csv import _BOMS, _decode
from .document_ir import MAX_ITEMS, DocumentFormat, IngestionError, Issue


_MAX_REPLACEMENT = 200
_XLSX_ESCAPE = re.compile(r"_(x[0-9A-Fa-f]{4}_)")
_TYPE_ATTRIBUTE = re.compile(rb"""\s+t\s*=\s*(?:"[^"]*"|'[^']*')""")
_EMPTY_ANNOTS = re.compile(r"/Annots\s*(?:\[\s*\]|null)")
_XML_ENCODING = re.compile(rb"""^<\?xml[^>]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")


def _unsupported() -> IngestionError:
    return IngestionError(Issue.OUTPUT_UNSUPPORTED)


def parse_edits(raw: object) -> dict[tuple[str, ...], tuple[tuple[int, int, str], ...]]:
    if type(raw) is not list or not raw or len(raw) > MAX_ITEMS:
        raise IngestionError(Issue.INPUT_INVALID)
    edits = {}
    for item in raw:
        if type(item) is not list or len(item) != 2 or type(item[0]) is not list or type(item[1]) is not list:
            raise IngestionError(Issue.INPUT_INVALID)
        path = tuple(item[0])
        if not path or any(type(part) is not str for part in path) or path in edits or not item[1]:
            raise IngestionError(Issue.INPUT_INVALID)
        spans, cursor = [], 0
        for span in item[1]:
            if (type(span) is not list or len(span) != 3 or type(span[0]) is not int
                    or type(span[1]) is not int or type(span[2]) is not str
                    or not cursor <= span[0] < span[1] or len(span[2]) > _MAX_REPLACEMENT
                    or any(ord(char) < 32 for char in span[2])):
                raise IngestionError(Issue.INPUT_INVALID)
            spans.append((span[0], span[1], span[2]))
            cursor = span[1]
        edits[path] = tuple(spans)
    return edits


def apply_spans(text: str, spans: tuple[tuple[int, int, str], ...]) -> str:
    if spans and spans[-1][1] > len(text):
        raise IngestionError(Issue.INPUT_INVALID)
    parts, cursor = [], 0
    for start, end, replacement in spans:
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _tracked(blob: bytes, format: DocumentFormat, options: list) -> Inventory:
    inventory = Inventory()
    inventory.nodes = {}
    if format is DocumentFormat.DOCX:
        from ._extract_docx import extract_docx

        extract_docx(blob, inventory)
    elif format is DocumentFormat.XLSX:
        from ._extract_xlsx import extract_xlsx

        extract_xlsx(blob, options[2], inventory)
    elif format is DocumentFormat.PDF:
        from ._extract_pdf import extract_pdf

        extract_pdf(blob, inventory)
    elif format is DocumentFormat.TEXT:
        from ._extract_text import extract_text

        extract_text(blob, options, inventory)
    else:
        from ._extract_csv import extract_csv

        extract_csv(blob, options, inventory)
    if inventory.issues:
        # Only completely inventoried documents are written.
        raise _unsupported()
    return inventory


def write_document(blob: bytes, format: DocumentFormat, options: list, raw_edits: object) -> bytes:
    edits = parse_edits(raw_edits)
    inventory = _tracked(blob, format, options)
    records = {record[0]: record for record in inventory.records}
    if not edits.keys() <= records.keys():
        raise IngestionError(Issue.INPUT_INVALID)
    for path, spans in edits.items():
        if spans[-1][1] > len(records[path][2]):
            raise IngestionError(Issue.INPUT_INVALID)
    if format in (DocumentFormat.CSV, DocumentFormat.TEXT):
        return _write_delimited(blob, format, options, edits, records)
    if format is DocumentFormat.PDF:
        return _write_pdf(blob, edits, records)
    return _write_ooxml(blob, edits, records, inventory)


def _write_delimited(blob, format, options, edits, records) -> bytes:
    encoding, bom = options[0] or "utf-8", b""
    for mark, detected in _BOMS:
        if blob.startswith(mark):
            encoding, bom = detected, mark
            break
    text = _decode(blob, options[0])
    patches = []
    for path, spans in edits.items():
        record = records[path]
        value = apply_spans(record[2], spans)
        start, end = record[5]
        lexeme = text[start:end]
        if format is DocumentFormat.TEXT:
            if "\r" in value or "\n" in value:
                raise _unsupported()
            patches.append((start, end, value))
        elif lexeme.startswith('"') or any(char in value for char in '"\r\n,;\t|'):
            patches.append((start, end, '"' + value.replace('"', '""') + '"'))
        else:
            patches.append((start, end, value))
    parts, cursor = [], 0
    for start, end, value in sorted(patches):
        parts += [text[cursor:start], value]
        cursor = end
    parts.append(text[cursor:])
    try:
        return bom + "".join(parts).encode(encoding, "strict")
    except UnicodeError:
        raise _unsupported() from None


class _Layout:
    """Byte offsets of every element in one XML part, in document order."""

    def __init__(self, data: bytes) -> None:
        declared = _XML_ENCODING.match(data.removeprefix(b"\xef\xbb\xbf"))
        if data.startswith((b"\xff\xfe", b"\xfe\xff")) or (
                declared and declared[1].lower() not in (b"utf-8", b"utf8")):
            raise _unsupported()
        self.data = data
        self.starts: list[tuple[int, str]] = []
        self.ends: dict[int, int] = {}
        stack: list[int] = []
        parser = expat.ParserCreate()

        def start(name, _attributes):
            stack.append(len(self.starts))
            self.starts.append((parser.CurrentByteIndex, name))

        def end(_name):
            self.ends[stack.pop()] = parser.CurrentByteIndex

        parser.StartElementHandler = start
        parser.EndElementHandler = end
        parser.Parse(data, True)

    def element(self, order: int) -> tuple[int, int, int | None, int, str]:
        """Return start, start-tag end, content end (None if empty) and element end."""
        start, name = self.starts[order]
        data, index, quote = self.data, start + 1, None
        while True:
            char = data[index]
            if quote is not None:
                if char == quote:
                    quote = None
            elif char in (0x22, 0x27):
                quote = char
            elif char == 0x3E:
                break
            index += 1
        tag_end = index + 1
        if data[index - 1] == 0x2F:
            return start, tag_end, None, tag_end, name
        content_end = self.ends[order]
        return start, tag_end, content_end, data.index(b">", content_end) + 1, name


def _xlsx_text(value: str) -> str:
    value = _XLSX_ESCAPE.sub(r"_x005F_\1", value)
    return "".join(f"_x{ord(char):04X}_" if ord(char) < 32 and char not in "\t\n" else char for char in value)


class _OoxmlPatcher:
    def __init__(self, inventory: Inventory, xlsx: bool) -> None:
        self.inventory = inventory
        self.xlsx = xlsx
        self.layouts: dict[str, _Layout] = {}
        self.patches: dict[str, list[tuple[int, int, bytes]]] = {}

    def locate(self, element) -> tuple[str, tuple]:
        owner = self.inventory.owners.get(id(element))
        if owner is None or owner[2] is not element:
            raise _unsupported()
        part, order, _ = owner
        if part not in self.layouts:
            self.layouts[part] = _Layout(self.inventory.files[part])
        return part, self.layouts[part].element(order)

    def text(self, value: str) -> bytes:
        return escape(_xlsx_text(value) if self.xlsx else value).encode("utf-8")

    def replace_text_element(self, element, value: str) -> None:
        part, (start, _, _, end, name) = self.locate(element)
        body = b'<%s xml:space="preserve">%s</%s>' % (name.encode(), self.text(value), name.encode())
        self.patches.setdefault(part, []).append((start, end, body))

    def remove_element(self, element) -> None:
        part, (start, _, _, end, _) = self.locate(element)
        self.patches.setdefault(part, []).append((start, end, b""))

    def replace_content(self, element, value: str) -> None:
        part, (_, tag_end, content_end, _, _) = self.locate(element)
        if content_end is None:
            raise _unsupported()
        self.patches.setdefault(part, []).append((tag_end, content_end, self.text(value)))

    def inline_number(self, element, value: str) -> None:
        part, (start, tag_end, content_end, end, name) = self.locate(element)
        if content_end is None or len(element) != 1:
            raise _unsupported()
        data = self.layouts[part].data
        opening = _TYPE_ATTRIBUTE.sub(b"", data[start:tag_end - 1]).rstrip()
        prefix = name.rsplit(":", 1)[0].encode() + b":" if ":" in name else b""
        body = (opening + b' t="inlineStr"><' + prefix + b'is><' + prefix + b't xml:space="preserve">'
                + self.text(value) + b"</" + prefix + b"t></" + prefix + b"is></" + name.encode() + b">")
        self.patches.setdefault(part, []).append((start, end, body))

    def pieces(self, pieces: list[tuple[int, int, object, bool]], value: str,
               spans: tuple[tuple[int, int, str], ...]) -> None:
        """Place each replacement into the first text piece the span touches."""
        placed: set[int] = set()
        for start, end, element, is_text in pieces:
            touching = [(index, span) for index, span in enumerate(spans) if span[0] < end and start < span[1]]
            if not touching:
                continue
            if not is_text:
                self.remove_element(element)
                continue
            out, cursor = [], start
            for index, (span_start, span_end, replacement) in touching:
                if span_start > cursor:
                    out.append(value[cursor:span_start])
                if index not in placed:
                    out.append(replacement)
                    placed.add(index)
                cursor = max(cursor, min(span_end, end))
            out.append(value[cursor:end])
            self.replace_text_element(element, "".join(out))
        if len(placed) != len(spans):
            raise _unsupported()

    def apply(self) -> dict[str, bytes]:
        result = {}
        for part, patches in self.patches.items():
            data = self.layouts[part].data
            out, cursor = [], 0
            for start, end, body in sorted(patches):
                if start < cursor:
                    raise _unsupported()
                out += [data[cursor:start], body]
                cursor = end
            out.append(data[cursor:])
            result[part] = b"".join(out)
        return result


def _write_ooxml(blob: bytes, edits, records, inventory: Inventory) -> bytes:
    from ._extract_docx import _RUN_SPECIAL, _TEXT
    from ._ooxml import S, q

    xlsx = any(name.startswith("xl/") for name in inventory.files)
    patcher = _OoxmlPatcher(inventory, xlsx)
    shared_paths = {path[-1]: path for path, node in inventory.nodes.items()
                    if node[0] == "rich" and len(path) == 2 and path[-1].startswith("string.")}
    for path, spans in edits.items():
        record, node = records[path], inventory.nodes.get(path)
        if node is None:
            raise _unsupported()
        kind, element = node
        value = record[2]
        if kind == "paragraph":
            children = list(element)
            pieces = []
            for child_index, start, end in record[6]:
                position = start
                for item in children[child_index - 1]:
                    if item.tag == _TEXT:
                        text = item.text or ""
                        pieces.append((position, position + len(text), item, True))
                        position += len(text)
                    elif item.tag in _RUN_SPECIAL:
                        pieces.append((position, position + 1, item, False))
                        position += 1
                if position != end:
                    raise _unsupported()
            patcher.pieces(pieces, value, spans)
        elif kind == "rich":
            children = list(element)
            pieces = []
            for child_index, start, end in record[6]:
                child = children[child_index - 1]
                text_node = child if child.tag == q(S, "t") else child.find(q(S, "t"))
                if text_node is None:
                    raise _unsupported()
                pieces.append((start, end, text_node, True))
            patcher.pieces(pieces, value, spans)
        elif kind == "shared":
            # The referenced shared string carries the same edits; it is patched once.
            target = shared_paths.get(f"string.{element + 1}")
            if target is None or edits.get(target) != spans:
                raise _unsupported()
        elif kind == "cell":
            patcher.inline_number(element, apply_spans(value, spans))
        elif kind == "text":
            patcher.replace_content(element, apply_spans(value, spans))
        else:
            raise _unsupported()
    changed = patcher.apply()
    source = zipfile.ZipFile(io.BytesIO(blob))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as target:
        for info in source.infolist():
            entry = zipfile.ZipInfo(info.filename, info.date_time)
            entry.compress_type = info.compress_type
            entry.external_attr = info.external_attr
            entry.create_system = info.create_system
            target.writestr(entry, changed.get(info.filename, inventory.files[info.filename]))
    return output.getvalue()


def _write_pdf(blob: bytes, edits, records) -> bytes:
    import pymupdf

    document = pymupdf.open(stream=blob, filetype="pdf")
    try:
        touched = set()
        for path, spans in edits.items():
            record = records[path]
            if record[4] is None:
                # Metadata values are removed from the whole document below.
                if not any(part.startswith("metadata.") or part in ("producer", "language") for part in path):
                    raise _unsupported()
                continue
            page_number = int(path[0].split(".", 1)[1])
            page = document[page_number - 1]
            clip = pymupdf.Rect(record[4]) + (-2, -2, 2, 2)
            for start, end, _ in spans:
                needle = record[2][start:end]
                hits = page.search_for(needle, clip=clip)
                if not hits:
                    for word in needle.split():
                        found = page.search_for(word, clip=clip)
                        if not found:
                            raise _unsupported()
                        hits.extend(found)
                for rect in hits:
                    # No fill: a drawn box would add vector content outside the verified PDF profile.
                    page.add_redact_annot(rect, fill=False)
            touched.add(page_number - 1)
        for index in sorted(touched):
            page = document[index]
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            # apply_redactions leaves an empty /Annots array; remove the key itself.
            source = document.xref_object(page.xref, compressed=True)
            cleaned = _EMPTY_ANNOTS.sub("", source)
            if cleaned != source:
                document.update_object(page.xref, cleaned)
        document.set_metadata({})
        document.del_xml_metadata()
        return document.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        document.close()
