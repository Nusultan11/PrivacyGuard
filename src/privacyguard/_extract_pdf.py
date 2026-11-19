"""Conservative PDF text profile. Native parsing runs only inside the worker."""

import re
from collections import Counter

from ._document_extract import Inventory
from .document_ir import IngestionError, Issue


_HEADER = re.compile(rb"%PDF-(?:1\.[0-7]|2\.0)(?:\r|\n)")
_TRAILER = re.compile(rb"startxref[\x00\t\r\n\f ]+([0-9]{1,10})[\x00\t\r\n\f ]+%%EOF[\t\r\n\f ]*\Z")
_BASE_FONTS = {
    "Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique",
    "Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique",
    "Times-Roman", "Times-Italic", "Times-Bold", "Times-BoldItalic", "Symbol", "ZapfDingbats",
}
_PDF_KEYS = {
    "/Catalog": "Type Pages Version Lang Info",
    "/Pages": "Type Parent Kids Count Resources MediaBox CropBox Rotate",
    "/Page": "Type Parent Resources MediaBox CropBox Rotate Contents BleedBox TrimBox ArtBox",
    "/Font": "Type Subtype BaseFont Encoding FirstChar LastChar Widths FontDescriptor ToUnicode DescendantFonts CIDSystemInfo DW W CIDToGIDMap",
    "/FontDescriptor": "Type FontName FontFamily FontStretch FontWeight Flags FontBBox ItalicAngle Ascent Descent Leading CapHeight XHeight StemV StemH AvgWidth MaxWidth MissingWidth FontFile FontFile2 FontFile3 CharSet CIDSet",
    "/XRef": "Type Length Filter DecodeParms Size Root Info ID W Index Prev",
    "/ObjStm": "Type Length Filter DecodeParms N First",
    "/Metadata": "",
}
_CONTENT_KEYS = {"Length", "Filter", "DecodeParms"}
_FONT_DATA_KEYS = _CONTENT_KEYS | {"Length1", "Length2", "Length3", "Subtype"}
_ACTIONS = {"A", "AA", "OpenAction", "JS", "JavaScript", "RichMediaContent", "Launch"}
_ATTACHMENTS = {"EF", "EmbeddedFiles", "AF"}
_INFO = {"Title", "Author", "Subject", "Keywords", "Creator", "Producer", "CreationDate", "ModDate", "Trapped"}
_TOKEN = re.compile(rb"[\x00\t\n\f\r ]+|/[^\x00\t\n\f\r ()<>\[\]{}/%]+|[^\x00\t\n\f\r ()<>\[\]{}/%]+|[\[\]()]")
_STRING_PART = re.compile(rb"[^()\\]+|\\(?:\r\n|[\s\S])|[()]")
_HEX_STRING = re.compile(rb"<[\x00\t\n\f\r 0-9a-fA-F]*>")
_NUMERIC = re.compile(rb"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")
_OPERATORS = {
    b"q": "", b"Q": "", b"cm": "nnnnnn", b"BT": "", b"ET": "",
    b"Tf": "dn", b"Tj": "s", b"TJ": "a", b"Td": "nn", b"TD": "nn", b"Tm": "nnnnnn",
    b"T*": "", b"Tc": "n", b"Tw": "n", b"Tz": "n", b"TL": "n", b"Tr": "n", b"Ts": "n",
    b"'": "s", b'"': "nns", b"g": "n", b"G": "n", b"rg": "nnn", b"RG": "nnn",
    b"k": "nnnn", b"K": "nnnn", b"w": "n", b"J": "n", b"j": "n", b"M": "n",
}


def _plain_content(content: bytes) -> bool:
    """Account for operands of every operator in the supported text-only grammar."""
    if len(content) > 16 * 1024 * 1024:
        raise IngestionError(Issue.RESOURCE_LIMIT)
    position = graphics = 0
    in_text = in_array = False
    operands: list[str] = []
    while position < len(content):
        match = _TOKEN.match(content, position)
        if match is None:
            match = _HEX_STRING.match(content, position)
            if match is None:
                return False
            token = b"()"
        else:
            token = match[0]
        position = match.end()
        if token[0] in b"\0\t\n\f\r ":
            continue
        if token == b"(":
            depth = 1
            while depth:
                part = _STRING_PART.match(content, position)
                if part is None:
                    return False
                position = part.end()
                depth += (part[0] == b"(") - (part[0] == b")")
            token = b"()"
        if token == b"[" and not in_array:
            in_array = True
        elif token == b"]" and in_array:
            in_array = False
            operands.append("a")
        elif token == b"()" or _NUMERIC.fullmatch(token):
            if not in_array:
                operands.append("s" if token == b"()" else "n")
        elif in_array:
            return False
        elif token.startswith(b"/"):
            operands.append("d")
        elif token not in _OPERATORS or "".join(operands) != _OPERATORS[token]:
            return False
        else:
            if token == b"BT":
                if in_text:
                    return False
                in_text = True
            elif token == b"ET":
                if not in_text:
                    return False
                in_text = False
            elif token.startswith(b"T") or token in {b"'", b'"'}:
                if not in_text:
                    return False
            elif token in (b"q", b"Q"):
                graphics += 1 if token == b"q" else -1
                if graphics < 0:
                    return False
            operands.clear()
        if len(operands) > 6:
            return False
    return not (operands or in_array or in_text or graphics)


def _refs(doc, xref: int, key: str) -> set[int]:
    kind, raw = doc.xref_get_key(xref, key)
    if kind not in ("xref", "array"):
        return set()
    return {int(value) for value in re.findall(r"(?<![0-9])([0-9]{1,10})\s+[0-9]+\s+R\b", raw)}


def _character_counts(value: str) -> Counter:
    return Counter(char for char in value if not char.isspace())


def _page(page, inventory: Inventory, pdf) -> None:
    path = (f"page.{page.number + 1}",)
    inventory.add(path, "page")
    has_image = False
    for index, appearance in enumerate(page.get_bboxlog(), 1):
        kind, _ = appearance
        at = (*path, f"appearance.{index}")
        if kind == "fill-image":
            has_image = True
            inventory.add(at, "image", Issue.PDF_IMAGE)
        elif kind not in {"fill-text", "stroke-text"}:
            inventory.add(at, "appearance",
                          Issue.PDF_TEXT_UNVERIFIED if kind == "ignore-text" else Issue.PDF_FEATURE_UNSUPPORTED)
        else:
            inventory.add(at, "text_appearance")
    if page.get_images(full=True):
        inventory.add((*path, "image_resources"), "images", Issue.PDF_IMAGE)
    if page.get_xobjects():
        inventory.add((*path, "form_resources"), "resources", Issue.PDF_FEATURE_UNSUPPORTED)
    for font in page.get_fonts(full=True):
        xref, _, subtype, name, _, encoding, _ = font
        if (
            subtype == "Type3" or not xref
            or (page.parent.xref_get_key(xref, "ToUnicode")[0] == "null"
                and (name not in _BASE_FONTS or encoding not in {"", "WinAnsiEncoding", "MacRomanEncoding"}))
        ):
            inventory.add((*path, "font_mapping"), "fonts", Issue.PDF_TEXT_UNVERIFIED)
            break
    trace = Counter()
    for span in page.get_texttrace():
        trace.update(_character_counts("".join(chr(item[0]) for item in span["chars"])))
        if span["type"] == 3 or span["opacity"] <= 0:
            bad_span = True
            break
    else:
        bad_span = False
    extracted = Counter()
    flags = pdf.TEXT_PRESERVE_WHITESPACE | pdf.TEXT_PRESERVE_LIGATURES
    # MuPDF coordinates are in unrotated page space, in PDF points, top-left origin.
    blocks = page.get_text("rawdict", clip=pdf.INFINITE_RECT(), flags=flags, sort=False)["blocks"]
    for index, block in enumerate(blocks, 1):
        if block["type"] != 0:
            inventory.add((*path, f"block.{index}"), "block", Issue.PDF_FEATURE_UNSUPPORTED)
            continue
        lines, ranges, position = [], [], 0
        for line_number, line in enumerate(block["lines"], 1):
            chars = "".join(char["c"] for span in line["spans"] for char in span["chars"])
            extracted.update(_character_counts(chars))
            text = chars + ("\n" if line_number < len(block["lines"]) else "")
            lines.append(text)
            ranges.append((line_number, position, position + len(text)))
            position += len(text)
        value = "".join(lines)
        inventory.value((*path, f"block.{index}"), value, bbox=tuple(block["bbox"]), fragments=tuple(ranges))
    if trace != extracted or bad_span or "\ufffd" in extracted or "\x00" in extracted:
        inventory.add((*path, "text_verification"), "text_check", Issue.PDF_TEXT_UNVERIFIED)
    if has_image:
        classification = Issue.PDF_MIXED_CONTENT if extracted else Issue.PDF_SCAN_ONLY
        inventory.add((*path, "visual_class"), "appearance", classification)


def extract_pdf(blob: bytes, inventory: Inventory) -> None:
    import pymupdf

    tail = _TRAILER.search(blob)
    if not _HEADER.match(blob) or not tail or int(tail[1]) >= tail.start():
        raise IngestionError(Issue.FORMAT_INVALID)
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    pymupdf.TOOLS.reset_mupdf_warnings()
    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        if doc.is_encrypted or doc.needs_pass or doc.xref_get_key(-1, "Encrypt")[0] != "null":
            raise IngestionError(Issue.PDF_ENCRYPTED)
        if doc.is_repaired or not doc.page_count:
            raise IngestionError(Issue.FORMAT_INVALID)
        if doc.page_count > 512 or doc.xref_length() > 40_000:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        pages = [doc.load_page(index) for index in range(doc.page_count)]
        contents = {xref for page in pages for xref in page.get_contents()}
        keys = {xref: set(doc.xref_get_keys(xref)) for xref in range(1, doc.xref_length())}
        font_data, font_arrays, resources = set(), set(), set()
        info = _refs(doc, -1, "Info")
        trailer_keys = set(doc.xref_get_keys(-1))
        if trailer_keys - {"Size", "Root", "Info", "ID", "Type", "Length", "Filter", "DecodeParms", "W", "Index"}:
            inventory.add(("document", "trailer"), "metadata", Issue.PDF_FEATURE_UNSUPPORTED)
        for xref, names in keys.items():
            document_type = doc.xref_get_key(xref, "Type")[1] if "Type" in names else ""
            if document_type in ("/Font", "/FontDescriptor"):
                for key in ("ToUnicode", "FontFile", "FontFile2", "FontFile3", "CIDToGIDMap", "CIDSet"):
                    font_data.update(_refs(doc, xref, key))
                for key in ("Widths", "W"):
                    kind, _ = doc.xref_get_key(xref, key)
                    if kind == "xref":
                        font_arrays.update(_refs(doc, xref, key))
            if document_type in ("/Page", "/Pages"):
                resources.update(_refs(doc, xref, "Resources"))

        for xref, names in keys.items():
            path = (f"object.{xref}",)
            kind = doc.xref_get_key(xref, "Type")[1] if "Type" in names else ""
            subtype = doc.xref_get_key(xref, "Subtype")[1] if "Subtype" in names else ""
            if kind in {"/Filespec", "/EmbeddedFile"} or names & _ATTACHMENTS:
                issue = Issue.PDF_ATTACHMENT
            elif "AcroForm" in names or subtype == "/Widget":
                issue = Issue.PDF_FORM
            elif kind in {"/Action", "/Annot"} or names & _ACTIONS or "Annots" in names:
                issue = Issue.PDF_FEATURE_UNSUPPORTED
            elif subtype == "/Image":
                issue = Issue.PDF_IMAGE
            elif xref in info and not doc.xref_is_stream(xref):
                issue = None
                for index, key in enumerate(sorted(names), 1):
                    value_type, value = doc.xref_get_key(xref, key)
                    if value_type == "string" and key in _INFO:
                        inventory.value((*path, f"metadata.{index}"), value)
                    else:
                        inventory.add((*path, f"metadata.{index}"), "metadata", Issue.PDF_FEATURE_UNSUPPORTED)
            else:
                allowed = (
                    _CONTENT_KEYS if xref in contents else _FONT_DATA_KEYS if xref in font_data
                    else {"Font", "ProcSet"} if xref in resources else set(_PDF_KEYS.get(kind, "").split())
                )
                raw = doc.xref_object(xref, compressed=True)
                is_free = not raw or raw == "null"
                if kind == "/Catalog":
                    if "Info" in names:
                        nested_kind, nested_value = doc.xref_get_key(xref, "Info")
                        if nested_kind == "dict" and re.fullmatch(r"<<\s*/Producer\s*\([^()\\]*\)\s*>>", nested_value):
                            value = doc.xref_get_key(xref, "Info/Producer")[1]
                            inventory.value((*path, "producer"), value)
                        else:
                            allowed = allowed - {"Info"}
                    if "Lang" in names:
                        lang_kind, lang = doc.xref_get_key(xref, "Lang")
                        if lang_kind == "string":
                            inventory.value((*path, "language"), lang)
                        else:
                            allowed = allowed - {"Lang"}
                if xref in resources and "Font" in names:
                    # An indirect font sub-dictionary must itself be accounted for below.
                    font_dict = doc.xref_get_key(xref, "Font")[1]
                    if not font_dict.startswith("<<") or not re.fullmatch(
                        r"<<(?:\s*/[^\s/<>()\[\]]+\s+[1-9][0-9]*\s+[0-9]+\s+R)*\s*>>", font_dict
                    ):
                        allowed = allowed - {"Font"}
                recognized = (
                    is_free or (xref in font_arrays and re.fullmatch(r"\[[\d.\s+\-[\]]*\]", raw))
                    or bool(allowed) and not names - allowed
                    and (not doc.xref_is_stream(xref) or (
                        xref in contents or xref in font_data or kind in {"/XRef", "/ObjStm"}
                    ))
                )
                issue = None if recognized else Issue.PDF_FEATURE_UNSUPPORTED
            inventory.add(path, "pdf_object", issue)
        for page in pages:
            content = page.read_contents()
            if not _plain_content(content):
                inventory.add((f"page.{page.number + 1}", "content_grammar"), "content",
                              Issue.PDF_FEATURE_UNSUPPORTED)
            for key in ("XObject", "ExtGState", "Pattern", "Shading", "Properties"):
                if doc.xref_get_key(page.xref, f"Resources/{key}")[0] != "null":
                    inventory.add((f"page.{page.number + 1}", f"resource_{key.lower()}"),
                                  "resources", Issue.PDF_FEATURE_UNSUPPORTED)
            _page(page, inventory, pymupdf)
        if pymupdf.TOOLS.mupdf_warnings(reset=True):
            inventory.add(("document", "parser_warning"), "text_check", Issue.PDF_TEXT_UNVERIFIED)
