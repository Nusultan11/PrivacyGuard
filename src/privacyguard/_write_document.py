"""Worker-side writer: apply replacement spans while keeping the original structure.

The worker re-extracts the same document with node tracking, so every edit is
bound to the element the Core analysed. XML parts are patched at the byte level:
only the edited text nodes change, all markup, styles and other parts stay as they
were. Core verifies the result by extracting it again in a fresh worker.
"""

import io
import re
from xml.parsers import expat

from ._document_extract import Inventory, extract_into
from ._extract_csv import _BOMS, _decode
from .document_ir import MAX_ITEMS, MAX_REPLACEMENT, DocumentFormat, IngestionError, Issue


def escape(text: str, entities: dict[str, str] | None = None) -> str:
    """`xml.sax.saxutils.escape`, without the network modules that package imports into every worker."""
    text = text.replace("&", "&amp;").replace(">", "&gt;").replace("<", "&lt;")
    for character, entity in (entities or {}).items():
        text = text.replace(character, entity)
    return text


_XLSX_ESCAPE = re.compile(r"_(x[0-9A-Fa-f]{4}_)")
_TYPE_ATTRIBUTE = re.compile(rb"""\s+t\s*=\s*(?:"[^"]*"|'[^']*')""")
_EMPTY_ANNOTS = re.compile(r"/Annots\s*(?:\[\s*\]|null)")
_NULL_CATALOG_KEYS = re.compile(r"/(?:StructTreeRoot|MarkInfo|Lang)\s+null\b")
_NULL_STRUCT_PARENTS = re.compile(r"/StructParents\s+null\b")
_XML_ENCODING = re.compile(rb"""^<\?xml[^>]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")
_ATTRIBUTE = re.compile(rb"""(\s)([A-Za-z_][\w.:-]*)(\s*=\s*)("[^"]*"|'[^']*')""")


def _unsupported() -> IngestionError:
    return IngestionError(Issue.OUTPUT_UNSUPPORTED)


def parse_edits(raw: object, *, empty: bool = False) -> dict[tuple[str, ...], tuple[tuple[int, int, str], ...]]:
    if type(raw) is not list or (not raw and not empty) or len(raw) > MAX_ITEMS:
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
                    or not cursor <= span[0] < span[1] or len(span[2]) > MAX_REPLACEMENT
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
    extract_into(inventory, blob, format, options)
    if inventory.issues:
        # Only completely inventoried documents are written.
        raise _unsupported()
    return inventory


def write_document(blob: bytes, format: DocumentFormat, options: list, raw_edits: object) -> bytes:
    # A PDF is always written anew (no earlier revisions or leftovers), also with nothing to replace.
    edits = parse_edits(raw_edits, empty=format is DocumentFormat.PDF)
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

    def replace_text_element(self, element, value: str, *, preserve: bool = True) -> None:
        part, (start, _, _, end, name) = self.locate(element)
        space = b' xml:space="preserve"' if preserve else b""
        body = b"<%s%s>%s</%s>" % (name.encode(), space, self.text(value), name.encode())
        self.patches.setdefault(part, []).append((start, end, body))

    def start_tag(self, element) -> tuple[str, int, int, list]:
        """The element's start tag and its unprefixed attributes as (name, value start, value end)."""
        part, (start, tag_end, _, _, _) = self.locate(element)
        data = self.layouts[part].data
        found = [(match[2].decode(), match.start(4) + 1, match.end(4) - 1)
                 for match in _ATTRIBUTE.finditer(data, start, tag_end)]
        return part, start, tag_end, found

    def replace_attribute(self, element, name: str, value: str) -> None:
        """Replace one attribute value; a namespaced name is matched by its local name and a prefix."""
        part, _, _, found = self.start_tag(element)
        local = name.rsplit("}", 1)[-1]
        qualified = name.startswith("{")
        spans = [(start, end) for attribute, start, end in found
                 if (attribute.rsplit(":", 1)[-1] == local and (":" in attribute) == qualified
                     and not attribute.startswith("xmlns"))]
        if len(spans) != 1:
            raise _unsupported()
        quoted = escape(value, {'"': "&quot;", "'": "&apos;", "\t": "&#9;", "\n": "&#10;", "\r": "&#13;"})
        self.patches.setdefault(part, []).append((*spans[0], quoted.encode("utf-8")))

    def remove_attribute(self, element, name: str) -> None:
        """Remove one prefixed attribute (an `r:id` naming a dropped part) with its leading blank."""
        part, start, tag_end, _ = self.start_tag(element)
        local = name.rsplit("}", 1)[-1]
        data = self.layouts[part].data
        spans = [(match.start(1), match.end(4)) for match in _ATTRIBUTE.finditer(data, start, tag_end)
                 if b":" in match[2] and match[2].rsplit(b":", 1)[-1].decode() == local
                 and not match[2].startswith(b"xmlns")]
        if len(spans) != 1:
            raise _unsupported()
        self.patches.setdefault(part, []).append((*spans[0], b""))

    def set_flag(self, element, name: str) -> None:
        """Set an unprefixed attribute to "1", adding it when absent."""
        part, start, tag_end, found = self.start_tag(element)
        spans = [(value_start, value_end) for attribute, value_start, value_end in found if attribute == name]
        if len(spans) > 1:
            raise _unsupported()
        if spans:
            self.patches.setdefault(part, []).append((*spans[0], b"1"))
            return
        data = self.layouts[part].data
        position = tag_end - (2 if data[tag_end - 2:tag_end] == b"/>" else 1)
        self.patches.setdefault(part, []).append((position, position, b' %s="1"' % name.encode()))

    def insert_before(self, element, body: bytes, *, inside: bool = False) -> None:
        """Insert markup before an element, or before the end tag of its content."""
        part, (start, _, content_end, _, _) = self.locate(element)
        position = content_end if inside else start
        if position is None:
            raise _unsupported()
        self.patches.setdefault(part, []).append((position, position, body))

    def qualified(self, element, local_name: str) -> bytes:
        """A sibling name with the same namespace prefix as `element` in its source part."""
        _, (_, _, _, _, name) = self.locate(element)
        return (name.rsplit(":", 1)[0] + ":" if ":" in name else "").encode() + local_name.encode()

    def drop_cache(self, cell, value_tag: str) -> None:
        """Remove a formula's stored result and result type; the formula stays."""
        values = [child for child in cell if child.tag == value_tag]
        part, (start, tag_end, content_end, _, _) = self.locate(cell)
        if len(values) != 1 or content_end is None:
            raise _unsupported()
        data = self.layouts[part].data
        opening = _TYPE_ATTRIBUTE.sub(b"", data[start:tag_end - 1]).rstrip()
        self.patches.setdefault(part, []).append((start, tag_end, opening + b">"))
        self.remove_element(values[0])

    def replace_formula(self, element, value: str) -> None:
        part, (_, tag_end, content_end, _, _) = self.locate(element)
        if content_end is None:
            raise _unsupported()
        self.patches.setdefault(part, []).append((tag_end, content_end, escape(value).encode("utf-8")))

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
               spans: tuple[tuple[int, int, str], ...], *, preserve: bool = True) -> None:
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
            self.replace_text_element(element, "".join(out), preserve=preserve)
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
    from ._formula import same_structure
    from ._ooxml import DRAWING, S, W, q

    _HYPERLINK, _RUN = q(W, "hyperlink"), q(W, "r")

    xlsx = any(name.startswith("xl/") for name in inventory.files)
    patcher = _OoxmlPatcher(inventory, xlsx)
    shared_paths = {path[-1]: path for path, node in inventory.nodes.items()
                    if node[0] == "rich" and len(path) == 2 and path[-1].startswith("string.")}
    caches = False
    for path, spans in edits.items():
        record, node = records[path], inventory.nodes.get(path)
        if node is None:
            raise _unsupported()
        kind, element = node[0], node[1]
        value = record[2]
        if kind == "paragraph":
            children = list(element)
            pieces = []
            for child_index, start, end in record[6]:
                position = start
                child = children[child_index - 1]
                # A hyperlink holds runs; a run holds the text items.
                runs = [child] if child.tag != _HYPERLINK else [run for run in child if run.tag == _RUN]
                for item in (item for run in runs for item in run):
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
        elif kind == "drawing":
            # DrawingML: runs and fields hold one a:t each; a line break is one character.
            children = list(element)
            pieces = []
            for child_index, start, end in record[6]:
                child = children[child_index - 1]
                if child.tag == q(DRAWING, "br"):
                    if end != start + 1:
                        raise _unsupported()
                    pieces.append((start, end, child, False))
                    continue
                text_node = child.find(q(DRAWING, "t"))
                if text_node is None or len(text_node.text or "") != end - start:
                    raise _unsupported()
                pieces.append((start, end, text_node, True))
            patcher.pieces(pieces, value, spans, preserve=False)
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
            # The referenced shared string carries the same edits and is patched once; a cell with
            # its own edits (a confirmed column suggestion) becomes an inline string.
            target = shared_paths.get(f"string.{element + 1}")
            if target is None:
                raise _unsupported()
            if edits.get(target) != spans:
                patcher.inline_number(node[2], apply_spans(value, spans))
        elif kind == "cell":
            patcher.inline_number(element, apply_spans(value, spans))
        elif kind == "text":
            patcher.replace_content(element, apply_spans(value, spans))
        elif kind == "attribute":
            patcher.replace_attribute(element, node[2], apply_spans(value, spans))
        elif kind == "formula":
            # Only string-literal contents may change; references, names and functions stay.
            changed = apply_spans(value, spans)
            if not same_structure(value, changed):
                raise _unsupported()
            patcher.replace_formula(element, changed)
        elif kind == "cache":
            # A stored formula result is removed entirely; Excel recalculates it on opening.
            if spans != ((0, len(value), ""),):
                raise _unsupported()
            patcher.drop_cache(element, q(S, "v"))
            caches = True
        else:
            raise _unsupported()
    if caches:
        if inventory.calculation is None:
            raise _unsupported()
        workbook, calculation, extensions = inventory.calculation
        if calculation is not None:
            patcher.set_flag(calculation, "fullCalcOnLoad")
        else:
            body = b"<%s fullCalcOnLoad=\"1\"/>" % patcher.qualified(workbook, "calcPr")
            if extensions is not None:
                patcher.insert_before(extensions, body)
            else:
                patcher.insert_before(workbook, body, inside=True)
    dropped = set()
    for element, name in inventory.drop_attributes:
        patcher.remove_attribute(element, name)
    for name, relationship, override in inventory.drop:
        # A preview picture or the printer settings of the original are never released.
        dropped.add(name)
        patcher.remove_element(relationship)
        if override is not None:
            patcher.remove_element(override)
    changed = patcher.apply()
    import zipfile  # Loaded for Office files only: a text or table worker starts without it.

    source = zipfile.ZipFile(io.BytesIO(blob))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as target:
        for info in source.infolist():
            if info.filename in dropped:
                continue
            entry = zipfile.ZipInfo(info.filename, (2000, 1, 1, 0, 0, 0))
            entry.compress_type = info.compress_type
            entry.external_attr = info.external_attr
            entry.create_system = 0
            target.writestr(entry, changed.get(info.filename, inventory.files[info.filename]))
    return output.getvalue()


def _pdf_char_boxes(block: dict, pymupdf) -> tuple[str, list[tuple[int, tuple[float, float], str, object]]]:
    """Build per-codepoint bounding boxes aligned with `_extract_pdf.py`."""
    boxes = []
    lines = block["lines"]
    for line_number, line in enumerate(lines, 1):
        direction = tuple(line.get("dir", (1.0, 0.0)))
        for span in line["spans"]:
            for char in span["chars"]:
                rect = pymupdf.Rect(char["bbox"])
                for codepoint in char["c"]:
                    boxes.append((line_number, direction, codepoint, rect))
        if line_number < len(lines):
            boxes.append((line_number, (1.0, 0.0), "\n", None))
    return "".join(item[2] for item in boxes), boxes


_REDACT_EPS = 0.05


def _trim_redact_rect(rect, char_rects: list, kept_blocks: list[tuple[object, list]], pymupdf) -> list:
    """Trim a redaction box so it does not clip adjacent kept glyphs while covering every redacted glyph center."""
    padded = pymupdf.Rect(rect.x0 - _REDACT_EPS, rect.y0 - _REDACT_EPS,
                          rect.x1 + _REDACT_EPS, rect.y1 + _REDACT_EPS)
    hits = [kept for block_rect, rects in kept_blocks if not (padded & block_rect).is_empty
            for kept in rects if not (padded & kept).is_empty]
    if not hits:
        return [rect]
    cx0 = min((c.x0 + c.x1) / 2 for c in char_rects)
    cx1 = max((c.x0 + c.x1) / 2 for c in char_rects)
    cy0 = min((c.y0 + c.y1) / 2 for c in char_rects)
    cy1 = max((c.y0 + c.y1) / 2 for c in char_rects)
    trimmed = pymupdf.Rect(rect)
    unresolved = False
    for kept in hits:
        if kept.y1 <= cy0 - _REDACT_EPS:
            trimmed.y0 = max(trimmed.y0, kept.y1 + _REDACT_EPS)
        elif kept.y0 >= cy1 + _REDACT_EPS:
            trimmed.y1 = min(trimmed.y1, kept.y0 - _REDACT_EPS)
        elif kept.x1 <= cx0 - _REDACT_EPS:
            trimmed.x0 = max(trimmed.x0, kept.x1 + _REDACT_EPS)
        elif kept.x0 >= cx1 + _REDACT_EPS:
            trimmed.x1 = min(trimmed.x1, kept.x0 - _REDACT_EPS)
        else:
            unresolved = True
    if unresolved and len(char_rects) > 1:
        result = []
        for char_rect in char_rects:
            result.extend(_trim_redact_rect(pymupdf.Rect(char_rect), [char_rect], kept_blocks, pymupdf))
        return result
    if trimmed.x0 >= trimmed.x1:
        mid_x = (cx0 + cx1) / 2
        trimmed.x0, trimmed.x1 = mid_x - _REDACT_EPS, mid_x + _REDACT_EPS
    if trimmed.y0 >= trimmed.y1:
        mid_y = (cy0 + cy1) / 2
        trimmed.y0, trimmed.y1 = mid_y - _REDACT_EPS, mid_y + _REDACT_EPS
    return [trimmed]


def _write_pdf(blob: bytes, edits, records) -> bytes:
    import pymupdf

    document = pymupdf.open(stream=blob, filetype="pdf")
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    try:
        page_edits: dict[int, dict[int, tuple[tuple[int, int, str], ...]]] = {}
        for path, spans in edits.items():
            record = records[path]
            if record[4] is None:
                # Metadata and catalog language values are removed from the whole document below.
                if not any(part.startswith("metadata.") or part in ("producer", "language") for part in path):
                    raise _unsupported()
                continue
            if len(path) != 2 or not path[0].startswith("page.") or not path[1].startswith("block."):
                raise _unsupported()
            page_index = int(path[0].split(".", 1)[1]) - 1
            block_index = int(path[1].split(".", 1)[1]) - 1
            page_edits.setdefault(page_index, {})[block_index] = spans
        for page_index in sorted(page_edits):
            page = document[page_index]
            blocks = page.get_text("rawdict", clip=pymupdf.INFINITE_RECT(), flags=flags, sort=False)["blocks"]
            edited_blocks = page_edits[page_index]
            block_chars: dict[int, list] = {}
            for block_index, spans in edited_blocks.items():
                if not 0 <= block_index < len(blocks) or blocks[block_index]["type"] != 0:
                    raise _unsupported()
                extracted, char_boxes = _pdf_char_boxes(blocks[block_index], pymupdf)
                path = (f"page.{page_index + 1}", f"block.{block_index + 1}")
                if extracted != records[path][2]:
                    raise _unsupported()
                block_chars[block_index] = char_boxes
            # Collect kept non-whitespace glyph boxes on this page so redaction boxes never clip adjacent text.
            kept_blocks: list[tuple[object, list]] = []
            for block_index, block in enumerate(blocks):
                if block["type"] != 0:
                    continue
                if block_index in edited_blocks:
                    redacted = {idx for start, end, _ in edited_blocks[block_index] for idx in range(start, end)}
                    rects = [rect for idx, (_, _, codepoint, rect) in enumerate(block_chars[block_index])
                             if idx not in redacted and not codepoint.isspace()
                             and rect is not None and not rect.is_empty]
                else:
                    rects = [pymupdf.Rect(char["bbox"]) for line in block["lines"]
                             for span in line["spans"] for char in span["chars"]
                             if not char["c"].isspace()]
                    rects = [rect for rect in rects if not rect.is_empty]
                if rects:
                    kept_blocks.append((pymupdf.Rect(block["bbox"]), rects))
            for block_index, spans in edited_blocks.items():
                char_boxes = block_chars[block_index]
                for start, end, _ in spans:
                    by_line: dict[int, list] = {}
                    extra: list[list] = []
                    has_visible = False
                    for line_number, direction, codepoint, rect in char_boxes[start:end]:
                        if codepoint.isspace():
                            continue
                        has_visible = True
                        if rect is None or rect.is_empty or rect.is_infinite:
                            raise _unsupported()
                        if abs(direction[1]) <= 0.01 or abs(direction[0]) <= 0.01:
                            by_line.setdefault(line_number, []).append(rect)
                        else:
                            extra.append([rect])
                    if has_visible and not by_line and not extra:
                        raise _unsupported()
                    for group in (*by_line.values(), *extra):
                        union = pymupdf.Rect()
                        for char_rect in group:
                            union |= char_rect
                        for rect in _trim_redact_rect(union, group, kept_blocks, pymupdf):
                            # The text under the box is removed, not covered; the box only marks the place.
                            page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            # apply_redactions leaves an empty /Annots array; remove the key itself.
            source = document.xref_object(page.xref, compressed=True)
            cleaned = _EMPTY_ANNOTS.sub("", source)
            if cleaned != source:
                document.update_object(page.xref, cleaned)
        # Tags and catalog language hold metadata/alternatives of the original: remove them cleanly.
        catalog = document.pdf_catalog()
        for key in ("StructTreeRoot", "MarkInfo", "Lang"):
            if document.xref_get_key(catalog, key)[0] != "null":
                document.xref_set_key(catalog, key, "null")
        source = document.xref_object(catalog, compressed=True)
        cleaned = _NULL_CATALOG_KEYS.sub("", source)
        if cleaned != source:
            document.update_object(catalog, cleaned)
        for page in document:
            if document.xref_get_key(page.xref, "StructParents")[0] != "null":
                document.xref_set_key(page.xref, "StructParents", "null")
                source = document.xref_object(page.xref, compressed=True)
                cleaned = _NULL_STRUCT_PARENTS.sub("", source)
                if cleaned != source:
                    document.update_object(page.xref, cleaned)
        document.set_metadata({})
        document.del_xml_metadata()
        return document.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        document.close()
