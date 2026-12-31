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
    "/Catalog": "Type Pages Version Lang Info StructTreeRoot MarkInfo Metadata ViewerPreferences PageLayout PageMode",
    "/Pages": "Type Parent Kids Count Resources MediaBox CropBox Rotate",
    "/Page": "Type Parent Resources MediaBox CropBox Rotate Contents BleedBox TrimBox ArtBox StructParents Tabs Group Trans",
    "/Font": "Type Subtype BaseFont Name Encoding FirstChar LastChar Widths FontDescriptor ToUnicode DescendantFonts CIDSystemInfo DW W CIDToGIDMap",
    "/Encoding": "Type BaseEncoding Differences",
    "/ExtGState": "Type CA ca BM LW LC LJ ML D RI OP op OPM SA SM FL AIS SMask TK",
    "/FontDescriptor": "Type FontName FontFamily FontStretch FontWeight Flags FontBBox ItalicAngle Ascent Descent Leading CapHeight XHeight StemV StemH AvgWidth MaxWidth MissingWidth FontFile FontFile2 FontFile3 CharSet CIDSet",
    "/XRef": "Type Length Filter DecodeParms Size Root Info ID W Index Prev",
    "/ObjStm": "Type Length Filter DecodeParms N First",
    "/Metadata": "",
}
_CONTENT_KEYS = {"Length", "Filter", "DecodeParms"}
_FONT_DATA_KEYS = _CONTENT_KEYS | {"Length1", "Length2", "Length3", "Subtype"}
_ACTIONS = {"A", "AA", "OpenAction", "JS", "JavaScript", "RichMediaContent", "Launch"}
# A graphics state may not hide or blend content in ways the text trace cannot see.
_STATE_VALUES = {"BM": {"/Normal", "/Compatible"}, "SMask": {"/None"}, "AIS": {"false"}}
_VIEWER = {"HideToolbar", "HideMenubar", "HideWindowUI", "FitWindow", "CenterWindow", "DisplayDocTitle",
           "NonFullScreenPageMode", "Direction", "PrintScaling", "Duplex", "PickTrayByPDFSize", "NumCopies"}
_DEVICE_SPACES = {b"/DeviceGray", b"/DeviceRGB", b"/DeviceCMYK"}
_REFERENCE_ARRAY = re.compile(r"\[(?:\s*[0-9]{1,10}\s+[0-9]+\s+R)+\s*\]")
_NAMED_REFERENCES = re.compile(r"<<(?:\s*/[^\s/<>()\[\]]+\s+[1-9][0-9]*\s+[0-9]+\s+R)*\s*>>")
# Graphics states by reference, or inline with opacity, line and overprint values only.
_STATES = re.compile(
    r"<<(?:\s*/[^\s/<>()\[\]]+\s*(?:[1-9][0-9]*\s+[0-9]+\s+R|<<(?:"
    r"\s*/(?:CA|ca|LW|LC|LJ|ML|OPM|SM|FL)\s*[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)"
    r"|\s*/(?:OP|op|SA|AIS)\s*(?:true|false)|\s*/BM\s*/(?:Normal|Compatible)|\s*/Type\s*/ExtGState"
    r")*\s*>>))*\s*>>"
)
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
    # Straight paths, rectangles, painting and clipping. Curves (c, v, y) are not in the profile:
    # glyph outlines and logos drawn as curves would be readable without being text.
    b"m": "nn", b"l": "nn", b"re": "nnnn", b"h": "", b"S": "", b"s": "", b"f": "", b"F": "", b"f*": "",
    b"B": "", b"B*": "", b"b": "", b"b*": "", b"n": "", b"W": "", b"W*": "", b"d": "an", b"i": "n",
    b"ri": "d", b"gs": "d", b"cs": "d", b"CS": "d", b"BMC": "d", b"BDC": "dD", b"EMC": "",
}
_COLOR = {b"sc", b"SC", b"scn", b"SCN"}
# Marked-content properties: an id, a language, and the closed descriptors of a pagination artifact
# (Word writes headers and footers as /Artifact <</Type/Pagination/Subtype/Header/Attached[/Top]>>).
# Text alternatives (ActualText, Alt, E) are not in the profile.
_NUMBER = rb"[+-]?(?:[0-9]{1,9}(?:\.[0-9]{0,9})?|\.[0-9]{1,9})"
_PROPERTIES = re.compile(
    rb"<<\s*(?:/MCID\s*[0-9]{1,9}\s*|/Lang\s*\([A-Za-z0-9-]{0,35}\)\s*"
    rb"|/Type\s*/(?:Pagination|Layout|Page|Background)\s*"
    rb"|/Subtype\s*/(?:Header|Footer|Watermark|PageNum|Bates|LineNum)\s*"
    rb"|/Attached\s*\[(?:\s*/(?:Top|Bottom|Left|Right))*\s*\]\s*"
    rb"|/BBox\s*\[(?:\s*" + _NUMBER + rb"){4}\s*\]\s*)*>>"
)


def _plain_content(content: bytes) -> bool:
    """Account for operands of every operator in the supported text-only grammar."""
    if len(content) > 32 * 1024 * 1024:
        raise IngestionError(Issue.RESOURCE_LIMIT)
    position = graphics = marked = 0
    in_text = in_array = False
    operands: list[str] = []
    names: list[bytes] = []
    while position < len(content):
        if content.startswith(b"<<", position):
            # Marked-content properties: an id and a language only (no ActualText, Alt or E).
            match = _PROPERTIES.match(content, position)
            if match is None or in_array:
                return False
            position = match.end()
            operands.append("D")
            continue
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
            names.append(token)
        elif token in _COLOR and 1 <= len(operands) <= 4 and set(operands) == {"n"}:
            operands.clear()
        elif token not in _OPERATORS or "".join(operands) != _OPERATORS[token]:
            return False
        elif token in (b"cs", b"CS") and names[-1] not in _DEVICE_SPACES:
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
            elif token in (b"BMC", b"BDC", b"EMC"):
                marked += -1 if token == b"EMC" else 1
                if marked < 0:
                    return False
            operands.clear()
        if len(operands) > 6:
            return False
    return not (operands or in_array or in_text or graphics or marked)


def _refs(doc, xref: int, key: str) -> set[int]:
    kind, raw = doc.xref_get_key(xref, key)
    if kind not in ("xref", "array"):
        return set()
    return {int(value) for value in re.findall(r"(?<![0-9])([0-9]{1,10})\s+[0-9]+\s+R\b", raw)}


def _character_counts(value: str) -> Counter:
    return Counter(char for char in value if not char.isspace())


def _standard_encoding(doc, xref: int, subtype: str) -> bool:
    """A non-symbolic simple font with a predefined Latin encoding maps codes to text by name."""
    kind, encoding = doc.xref_get_key(xref, "Encoding")
    flags = doc.xref_get_key(xref, "FontDescriptor/Flags")
    return (subtype in ("TrueType", "Type1") and kind == "name"
            and encoding in ("/WinAnsiEncoding", "/MacRomanEncoding") and flags[0] == "int"
            and int(flags[1]) & 32 and not int(flags[1]) & 4)


def _reachable(doc) -> set[int]:
    """Objects a viewer can reach from the trailer; the rest is dropped from every written copy."""
    found: set[int] = set()
    pending = [*_refs(doc, -1, "Root"), *_refs(doc, -1, "Info")]
    while pending:
        xref = pending.pop()
        if xref in found or not 0 < xref < doc.xref_length():
            continue
        found.add(xref)
        pending.extend(int(value) for value in re.findall(
            r"(?<![0-9])([0-9]{1,10})\s+[0-9]+\s+R\b", doc.xref_object(xref, compressed=True)))
    return found


def _straight(items) -> bool:
    """Only rectangles and horizontal or vertical lines (rules, borders, fills, redaction bars)."""
    for item in items:
        if item[0] == "re":
            continue
        if item[0] == "l":
            start, end = item[1], item[2]
            if abs(start.x - end.x) <= 0.01 or abs(start.y - end.y) <= 0.01:
                continue
        if item[0] == "qu" and item[1].is_rectangular and abs(item[1].ul.y - item[1].ur.y) <= 0.01:
            continue
        return False
    return True


def _page(page, inventory: Inventory, pdf) -> None:
    path = (f"page.{page.number + 1}",)
    inventory.add(path, "page")
    has_image = False
    log = page.get_bboxlog()
    for index, appearance in enumerate(log, 1):
        kind, _ = appearance
        at = (*path, f"appearance.{index}")
        if kind == "fill-image":
            has_image = True
            inventory.add(at, "image", Issue.PDF_IMAGE)
        elif kind in {"fill-path", "stroke-path"}:
            inventory.add(at, "appearance")  # Checked shape by shape below.
        elif kind not in {"fill-text", "stroke-text"}:
            inventory.add(at, "appearance",
                          Issue.PDF_TEXT_UNVERIFIED if kind == "ignore-text" else Issue.PDF_FEATURE_UNSUPPORTED)
        else:
            inventory.add(at, "text_appearance")
    overlays = []
    for index, drawing in enumerate(page.get_drawings(), 1):
        if not _straight(drawing["items"]):
            inventory.add((*path, f"appearance.{len(log) + index}"), "appearance",
                          Issue.PDF_FEATURE_UNSUPPORTED)
        elif drawing["type"] in ("f", "fs") and (drawing.get("fill_opacity") or 0) > 0:
            overlays.append((drawing["seqno"], drawing["rect"]))
    if page.get_images(full=True):
        inventory.add((*path, "image_resources"), "images", Issue.PDF_IMAGE)
    if page.get_xobjects():
        inventory.add((*path, "form_resources"), "resources", Issue.PDF_FEATURE_UNSUPPORTED)
    for font in page.get_fonts(full=True):
        xref, _, subtype, name, _, encoding, _ = font
        if (
            subtype == "Type3" or not xref
            or (page.parent.xref_get_key(xref, "ToUnicode")[0] == "null"
                and not (name in _BASE_FONTS and encoding in {"", "WinAnsiEncoding", "MacRomanEncoding"})
                and not _standard_encoding(page.parent, xref, subtype))
        ):
            inventory.add((*path, "font_mapping"), "fonts", Issue.PDF_TEXT_UNVERIFIED)
            break
    trace = Counter()
    concealed = []
    for span in page.get_texttrace():
        trace.update(_character_counts("".join(chr(item[0]) for item in span["chars"])))
        if span["type"] == 3 or span["opacity"] <= 0:
            bad_span = True
            break
        box = pdf.Rect(span["bbox"])
        # Text painted over later by a filled shape is still in the file: it is shown as hidden.
        if any(seqno > span["seqno"] and (box & rect).get_area() >= 0.5 * box.get_area() > 0
               for seqno, rect in overlays):
            concealed.append(box)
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
        area = pdf.Rect(block["bbox"])
        inventory.value((*path, f"block.{index}"), value, bbox=tuple(block["bbox"]), fragments=tuple(ranges),
                        hidden=any(area.intersects(box) for box in concealed))
    if trace != extracted or bad_span or "\ufffd" in extracted or "\x00" in extracted:
        inventory.add((*path, "text_verification"), "text_check", Issue.PDF_TEXT_UNVERIFIED)
    if has_image:
        classification = Issue.PDF_MIXED_CONTENT if extracted else Issue.PDF_SCAN_ONLY
        inventory.add((*path, "visual_class"), "appearance", classification)


def _removed(doc, catalog: int) -> dict[int, bool]:
    """Objects reachable from the structure tree or XMP metadata; True if they are plain dictionaries."""
    found: dict[int, bool] = {}
    pending = [*_refs(doc, catalog, "StructTreeRoot"), *_refs(doc, catalog, "Metadata")]
    while pending:
        xref = pending.pop()
        if xref in found or not 0 < xref < doc.xref_length():
            continue
        kind = doc.xref_get_key(xref, "Type")[1]
        if kind not in ("null", "/StructTreeRoot", "/StructElem", "/MCR", "/OBJR", "/Metadata"):
            continue  # Pages, annotations, fonts and others are accounted for on their own.
        stream = doc.xref_is_stream(xref)
        found[xref] = kind == "/Metadata" or not stream
        if not stream:
            source = doc.xref_object(xref, compressed=True)
            pending.extend(int(value) for value in re.findall(r"(?<![0-9])([0-9]{1,10})\s+[0-9]+\s+R\b", source))
    return found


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
        if doc.page_count > 2048 or doc.xref_length() > 120_000:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        pages = [doc.load_page(index) for index in range(doc.page_count)]
        contents = {xref for page in pages for xref in page.get_contents()}
        keys = {xref: set(doc.xref_get_keys(xref)) for xref in range(1, doc.xref_length())}
        font_data, font_arrays, resources, font_dicts, descendants, states = set(), set(), set(), set(), set(), set()
        font_maps: set[int] = set()
        info = _refs(doc, -1, "Info")
        catalog = doc.pdf_catalog()
        viewer = _refs(doc, catalog, "ViewerPreferences")
        removed = _removed(doc, catalog)
        reachable = _reachable(doc)
        trailer_keys = set(doc.xref_get_keys(-1))
        # Earlier revisions (Prev, XRefStm) are never released: the protected copy is written anew.
        if trailer_keys - {"Size", "Root", "Info", "ID", "Type", "Length", "Filter", "DecodeParms", "W", "Index",
                           "Prev", "XRefStm"}:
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
                if doc.xref_get_key(xref, "CIDSystemInfo")[0] == "xref":
                    font_dicts.update(_refs(doc, xref, "CIDSystemInfo"))
                if doc.xref_get_key(xref, "DescendantFonts")[0] == "xref":
                    descendants.update(_refs(doc, xref, "DescendantFonts"))
            if document_type in ("/Page", "/Pages"):
                resources.update(_refs(doc, xref, "Resources"))
                # A font name map referenced from inline resources (ReportLab: /Font 1 0 R).
                if doc.xref_get_key(xref, "Resources/Font")[0] == "xref":
                    font_maps.update(_refs(doc, xref, "Resources/Font"))
            # Graphics states named in a resource dictionary (inline or indirect).
            for key in ("Resources/ExtGState", "ExtGState"):
                kind, value = doc.xref_get_key(xref, key)
                if kind == "dict":
                    states.update(int(found) for found in re.findall(r"(?<![0-9])([0-9]{1,10})\s+[0-9]+\s+R\b", value))

        for xref, names in keys.items():
            path = (f"object.{xref}",)
            kind = doc.xref_get_key(xref, "Type")[1] if "Type" in names else ""
            subtype = doc.xref_get_key(xref, "Subtype")[1] if "Subtype" in names else ""
            if xref not in reachable and kind not in ("/XRef", "/ObjStm"):
                # An unreferenced leftover: never shown, dropped by the writer (garbage collection).
                inventory.add(path, "pdf_object")
                continue
            if xref in removed:
                # The structure tree (tags, alternative and replacement texts) and XMP metadata are
                # removed from every protected copy; Core checks that they are gone.
                issue = None if removed[xref] else Issue.PDF_FEATURE_UNSUPPORTED
                inventory.add(path, "structure", issue)
                continue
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
                    elif key == "Trapped" and value_type == "name" and value in ("/True", "/False", "/Unknown"):
                        # A closed name; the protected copy is written without the information dictionary.
                        inventory.add((*path, f"metadata.{index}"), "metadata")
                    else:
                        inventory.add((*path, f"metadata.{index}"), "metadata", Issue.PDF_FEATURE_UNSUPPORTED)
            else:
                allowed = (
                    _CONTENT_KEYS if xref in contents else _FONT_DATA_KEYS if xref in font_data
                    else {"Font", "ProcSet", "ExtGState"} if xref in resources
                    else {"Registry", "Ordering", "Supplement"} if xref in font_dicts
                    else _VIEWER if xref in viewer
                    else set(_PDF_KEYS["/ExtGState"].split()) if xref in states and kind in ("", "/ExtGState")
                    else set(_PDF_KEYS.get(kind, "").split())
                )
                if xref in states and any(
                        key in names and doc.xref_get_key(xref, key)[1] not in values
                        for key, values in _STATE_VALUES.items()):
                    allowed = set()
                if kind == "/Page" and "Group" in names and not re.fullmatch(
                        r"<<(?:/Type/Group|/S/Transparency|/CS/Device(?:RGB|Gray|CMYK)|/[IK] (?:true|false))*>>",
                        doc.xref_get_key(xref, "Group")[1].replace(" /", "/")):
                    allowed = allowed - {"Group"}
                if kind == "/Page" and "Trans" in names and doc.xref_get_key(xref, "Trans")[1].replace(" ", "") != "<<>>":
                    # Only an empty page transition (ReportLab writes /Trans << >>).
                    allowed = allowed - {"Trans"}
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
                        elif lang_kind != "null":
                            allowed = allowed - {"Lang"}
                for key, pattern in (("Font", _NAMED_REFERENCES), ("ExtGState", _STATES)):
                    # An indirect sub-dictionary must itself be accounted for below.
                    if xref in resources and key in names and not pattern.fullmatch(doc.xref_get_key(xref, key)[1]):
                        allowed = allowed - {key}
                recognized = (
                    is_free or (xref in font_arrays and re.fullmatch(r"\[[\d.\s+\-[\]]*\]", raw))
                    or (xref in descendants and _REFERENCE_ARRAY.fullmatch(raw))
                    or (xref in font_maps and not doc.xref_is_stream(xref) and _NAMED_REFERENCES.fullmatch(raw))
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
                kind, value = doc.xref_get_key(page.xref, f"Resources/{key}")
                if kind != "null" and not (key == "ExtGState" and kind == "dict" and _STATES.fullmatch(value)):
                    inventory.add((f"page.{page.number + 1}", f"resource_{key.lower()}"),
                                  "resources", Issue.PDF_FEATURE_UNSUPPORTED)
            _page(page, inventory, pymupdf)
        if pymupdf.TOOLS.mupdf_warnings(reset=True):
            inventory.add(("document", "parser_warning"), "text_check", Issue.PDF_TEXT_UNVERIFIED)
