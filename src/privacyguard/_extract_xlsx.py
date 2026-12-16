"""Spreadsheet OOXML extraction without float conversion or formula evaluation."""

import re
from datetime import date, datetime
from xml.etree.ElementTree import Element

from ._document_extract import Inventory
from defusedxml import ElementTree

from ._extract_docx import _THEME_LAYOUT, custom_items, generic, layout
from . import _formula
from ._ooxml import (
    DRAWING, MC, R, S, XML, Package, attributes, extension, invalid, local, office_extension, q, structural_text,
    unsupported,
)
from .document_ir import IngestionError, Issue, Path, ValueKind, valid_number


_MAX_ROW = 1_048_576
_MAX_COL = 16_384
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")
_STYLE = frozenset("""
    styleSheet numFmts numFmt fonts font b i strike color sz name family charset scheme
    u vertAlign outline shadow condense extend fills fill patternFill fgColor bgColor
    gradientFill stop borders border left right top bottom diagonal start end vertical
    horizontal cellStyleXfs cellXfs xf alignment protection cellStyles cellStyle
    dxfs dxf tableStyles tableStyle tableStyleElement colors indexedColors rgbColor mruColors
""".split())
_SHEET_LAYOUT = frozenset("""
    sheetPr tabColor outlinePr pageSetUpPr dimension sheetViews sheetView pane selection
    sheetFormatPr pageMargins pageSetup printOptions mergeCells mergeCell sheetProtection
    rowBreaks colBreaks brk sheetCalcPr autoFilter filterColumn sortState sortCondition
    conditionalFormatting cfRule dataValidations dataValidation ignoredErrors ignoredError
    phoneticPr
""".split())
_BOOK_LAYOUT = frozenset("""
    bookViews workbookView workbookPr fileVersion workbookProtection
""".split())
_BOOLEAN = re.compile(r"[01]|true|false")
_DIGITS = re.compile(r"[0-9]{1,10}")
# Calculation settings hold only closed-type values; they are checked, not read as text.
_CALCULATION = {
    "calcId": _DIGITS, "calcMode": re.compile(r"manual|auto|autoNoTable"), "fullCalcOnLoad": _BOOLEAN,
    "refMode": re.compile(r"A1|R1C1"), "iterate": _BOOLEAN, "iterateCount": _DIGITS,
    "iterateDelta": re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,17})?(?:[Ee][+-]?[0-9]{1,3})?"),
    "fullPrecision": _BOOLEAN, "calcCompleted": _BOOLEAN, "calcOnSave": _BOOLEAN,
    "concurrentCalc": _BOOLEAN, "concurrentManualCount": _DIGITS, "forceFullCalc": _BOOLEAN,
}
_RANGE = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}(?::[A-Z]{1,3}[1-9][0-9]{0,6})?")
_ERROR_VALUES = frozenset({
    "#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA",
    "#SPILL!", "#CALC!", "#FIELD!", "#BLOCKED!", "#UNKNOWN!", "#CONNECT!", "#BUSY!",
})


def _index(raw: str, maximum: int) -> int:
    if not re.fullmatch(r"[0-9]{1,8}", raw) or int(raw) > maximum:
        raise invalid()
    return int(raw)


def _address(value: str) -> tuple[int, int]:
    match = _CELL.fullmatch(value)
    if not match:
        raise invalid()
    letters, row = match.groups()
    column = 0
    for letter in letters:
        column = column * 26 + ord(letter) - ord("A") + 1
    if column > _MAX_COL:
        raise invalid()
    return _index(row, _MAX_ROW), column


def _flag(node: Element, name: str, default: bool = False) -> bool:
    value = node.get(name)
    if value is None:
        return default
    if value not in {"1", "0", "true", "false"}:
        raise invalid()
    return value in {"1", "true"}


def _unescape(raw: str) -> str:
    value = _ESCAPE.sub(lambda match: chr(int(match[1], 16)), raw)
    return value.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "strict")


def _rich(node: Element, path: Path, inventory: Inventory) -> tuple[str, str, tuple]:
    attributes(node, set(), inventory, path)
    structural_text(node, inventory, path)
    values, lexemes, offsets = [], [], []
    position = 0
    for index, child in enumerate(node, 1):
        at = (*path, f"item.{index}")
        text_node = child
        if child.tag == q(S, "r"):
            attributes(child, set(), inventory, at)
            structural_text(child, inventory, at)
            text_nodes = child.findall(q(S, "t"))
            if len(text_nodes) != 1:
                raise invalid()
            text_node = text_nodes[0]
            for item_index, item in enumerate(child, 1):
                if item.tag == q(S, "rPr"):
                    layout(item, (*at, f"layout.{item_index}"), inventory, S, _STYLE | {"rPr", "rFont"})
                elif item is not text_node:
                    unsupported(inventory, (*at, f"item.{item_index}"))
        elif child.tag != q(S, "t"):
            unsupported(inventory, at)
            continue
        attributes(text_node, {q(XML, "space")}, inventory, (*at, "text"))
        if list(text_node):
            unsupported(inventory, (*at, "children"))
        raw = text_node.text or ""
        value = _unescape(raw)
        inventory.add(at, "text_run")
        values.append(value)
        lexemes.append(raw)
        offsets.append((index, position, position + len(value)))
        position += len(value)
    return "".join(values), "".join(lexemes), tuple(offsets)


def _shared(package: Package) -> list[tuple]:
    names = package.targets(package.main, "sharedStrings")
    if not names:
        return []
    if len(names) != 1:
        raise invalid()
    name = names[0]
    path = package.handled_part(name)
    root = package.xml(name, q(S, "sst"))
    inventory = package.inventory
    attributes(root, {"count", "uniqueCount"}, inventory, path)
    structural_text(root, inventory, path)
    strings = []
    for index, child in enumerate(root, 1):
        at = (*path, f"string.{index}")
        if child.tag != q(S, "si"):
            unsupported(inventory, at)
            continue
        if index != len(strings) + 1:
            # A skipped child must not shift any shared string index.
            raise invalid()
        value, raw, offsets = _rich(child, at, inventory)
        inventory.value(at, value, lexical=raw, fragments=offsets, node=("rich", child))
        strings.append((value, offsets))
    if "uniqueCount" in root.attrib and _index(root.get("uniqueCount"), 10_000_000) != len(strings):
        raise invalid()
    return strings


def _typed(raw: str, cell_type: str) -> tuple[str, ValueKind]:
    if cell_type == "n" and valid_number(raw):
        return raw, ValueKind.NUMBER
    if cell_type == "b" and raw in ("0", "1"):
        return raw, ValueKind.BOOLEAN
    if cell_type == "e" and raw in _ERROR_VALUES:
        return raw, ValueKind.ERROR
    if cell_type == "str":
        return _unescape(raw), ValueKind.TEXT
    if cell_type == "d":
        try:
            if "T" in raw:
                datetime.fromisoformat(raw)
            else:
                date.fromisoformat(raw)
        except ValueError:
            raise invalid() from None
        return raw, ValueKind.DATE
    raise invalid()


def _formula_cell(formula: Element, shared: set[str]) -> bool:
    """A formula is verified when its attributes are known and its text is in the closed grammar."""
    if list(formula) or set(formula.attrib) - {"t", "ref", "si", "ca", "aca", "bx"}:
        return False
    kind, ref, index = formula.get("t", "normal"), formula.get("ref"), formula.get("si")
    if (any(not _BOOLEAN.fullmatch(formula.get(flag, "0")) for flag in ("ca", "aca", "bx"))
            or (ref is not None and not _RANGE.fullmatch(ref))
            or (index is not None and not _DIGITS.fullmatch(index))):
        return False
    text = formula.text or ""
    if kind == "shared":
        if index is None:
            return False
        if ref is None:
            # A dependent cell repeats the master's expression with shifted references only.
            return not text and index in shared
        shared.add(index)
    elif kind not in ("normal", "array") or index is not None or (kind == "array") != (ref is not None):
        return False
    return bool(text) and _formula.tokens(text) is not None


def _cell(
    node: Element, path: Path, inventory: Inventory, strings: list[tuple],
    hidden: bool, style_count: int, shared: set[str],
) -> None:
    attributes(node, {"r", "s", "t", "ph"}, inventory, path)
    structural_text(node, inventory, path)
    style = node.get("s")
    if style is not None:
        if not style_count or _index(style, style_count - 1) >= style_count:
            raise invalid()
        inventory.value((*path, "style"), style)
    values = {}
    for index, child in enumerate(node, 1):
        tag = local(child.tag)
        at = (*path, f"item.{index}")
        if tag not in ("v", "is", "f") or child.tag != q(S, tag):
            unsupported(inventory, at)
            continue
        if tag in values:
            raise invalid()
        values[tag] = child
        if tag == "v":
            attributes(child, set(), inventory, at)
        if tag in ("v", "f") and list(child):
            unsupported(inventory, (*at, "children"))
    cell_type = node.get("t", "n")
    if cell_type not in {"n", "s", "inlineStr", "str", "b", "d", "e"}:
        unsupported(inventory, (*path, "cell_type"))
    v = values.get("v")
    raw = None if v is None else v.text or ""
    if "f" in values and raw == "" and cell_type == "n":
        # An empty <v/> after a formula is no stored result (openpyxl and other writers).
        raw = None
    if "f" in values:
        formula = values["f"]
        verified = _formula_cell(formula, shared)
        cache = None
        if raw is not None:
            try:
                cache = _typed(raw, cell_type)[0]
            except IngestionError:
                verified = False
        if "is" in values or cell_type not in {"n", "str", "b", "e"}:
            verified = False
        # The expression is read and protected; a stored result is never released (Core clears it).
        inventory.value(path, formula.text or "", ValueKind.FORMULA, lexical=raw, hidden=hidden,
                        issue=None if verified else Issue.FORMULA_UNVERIFIED,
                        node=("formula", formula) if verified else None)
        if raw is not None:
            inventory.value((*path, "formula_cache"), raw if cache is None else cache, hidden=hidden,
                            node=("cache", node) if verified else None)
    elif "is" in values:
        if raw is not None or cell_type != "inlineStr":
            raise invalid()
        text, lexical, offsets = _rich(values["is"], path, inventory)
        inventory.value(path, text, lexical=lexical, fragments=offsets, hidden=hidden,
                        node=("rich", values["is"]))
    elif raw is None or raw == "" and cell_type == "n":
        if raw is None and cell_type not in ("n", "inlineStr", "str"):
            raise invalid()
        inventory.value(path, "", ValueKind.EMPTY, lexical=raw, hidden=hidden)
    elif cell_type == "s":
        index = _index(raw, len(strings))
        if index >= len(strings):
            raise invalid()
        text, offsets = strings[index]
        inventory.value(path, text, lexical=raw, fragments=offsets, hidden=hidden, node=("shared", index, node))
    elif cell_type in {"n", "str", "b", "d", "e"}:
        value, kind = _typed(raw, cell_type)
        inventory.value(path, value, kind, lexical=raw, hidden=hidden,
                        node=("cell", node) if cell_type == "n" else None)
    elif cell_type != "inlineStr":
        inventory.value(path, raw, lexical=raw, hidden=hidden)
    else:
        raise invalid()


def _sheet(
    package: Package, name: str, path: Path, strings: list[tuple],
    sheet_hidden: bool, header: bool, style_count: int,
) -> None:
    inventory = package.inventory
    root = package.xml(name, q(S, "worksheet"))
    attributes(root, set(), inventory, path, hidden=sheet_hidden)
    structural_text(root, inventory, path)
    columns = bytearray(_MAX_COL + 1)
    defaults = root.findall(q(S, "sheetFormatPr"))
    if len(defaults) > 1:
        raise invalid()
    default_hidden = bool(defaults) and _flag(defaults[0], "zeroHeight")
    seen_columns = set()
    for col_group in root.findall(q(S, "cols")):
        for column in col_group.findall(q(S, "col")):
            start = _index(column.get("min", ""), _MAX_COL)
            end = _index(column.get("max", ""), _MAX_COL)
            if not 1 <= start <= end or any(index in seen_columns for index in range(start, end + 1)):
                raise invalid()
            seen_columns.update(range(start, end + 1))
            if _flag(column, "hidden"):
                columns[start:end + 1] = b"\1" * (end - start + 1)
    data = root.findall(q(S, "sheetData"))
    if len(data) != 1:
        raise invalid()
    row_number = 0
    row_visibility = {}
    shared: set[str] = set()
    for index, node in enumerate(root, 1):
        tag = local(node.tag)
        at = (*path, f"item.{index}")
        if node is data[0]:
            attributes(node, set(), inventory, at)
            structural_text(node, inventory, at)
            inventory.add(at, "sheet_data")
            for ordinal, row in enumerate(node, 1):
                if row.tag != q(S, "row"):
                    unsupported(inventory, (*at, f"item.{ordinal}"))
                    continue
                previous = row_number
                row_number = _index(row.get("r", str(previous + 1)), _MAX_ROW)
                if row_number <= previous:
                    raise invalid()
                row_path = (*path, f"row.{row_number}")
                inventory.add(row_path, "header_row" if header and previous == 0 else "row")
                row_hidden = _flag(row, "hidden", default_hidden) or sheet_hidden
                row_visibility[row_number] = row_hidden
                inventory.value((*row_path, "visibility"), "hidden" if row_hidden else "visible",
                                hidden=row_hidden)
                attributes(row, {"r", "spans", "s", "customFormat", "ht", "hidden", "customHeight",
                                 "outlineLevel", "collapsed", "thickTop", "thickBot", "ph"},
                           inventory, row_path, hidden=row_hidden)
                structural_text(row, inventory, row_path)
                column = 0
                for offset, cell in enumerate(row, 1):
                    if cell.tag != q(S, "c"):
                        unsupported(inventory, (*row_path, f"item.{offset}"))
                        continue
                    ref = cell.get("r")
                    ref_row, ref_column = _address(ref) if ref else (row_number, column + 1)
                    if ref_row != row_number or not column < ref_column <= _MAX_COL:
                        raise invalid()
                    column = ref_column
                    _cell(cell, (*row_path, f"cell.{column}"), inventory, strings,
                          row_hidden or bool(columns[column]), style_count, shared)
        elif node.tag == q(S, "headerFooter"):
            inventory.add(at, "header_footer")
            attributes(node, {"differentOddEven", "differentFirst", "scaleWithDoc", "alignWithMargins"},
                       inventory, at)
            structural_text(node, inventory, at)
            seen_headers = set()
            for ordinal, child in enumerate(node, 1):
                raw_name = local(child.tag)
                known = {"oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter"}
                item = (*at, f"item.{ordinal}")
                if child.tag != q(S, raw_name) or raw_name not in known or list(child):
                    unsupported(inventory, item)
                else:
                    if child.tag in seen_headers:
                        raise invalid()
                    seen_headers.add(child.tag)
                    attributes(child, set(), inventory, item)
                    role = "header" if raw_name.endswith("Header") else "footer"
                    # Formatting codes (&C, &P, &"Arial,Bold") stay; a found value is written like text.
                    inventory.value((*item, role), _unescape(child.text or ""), hidden=sheet_hidden,
                                    node=("text", child))
        elif node.tag == q(S, "tableParts"):
            structural_text(node, inventory, at)
            attributes(node, {"count"}, inventory, at)
            inventory.add(at, "tables")
            for ordinal, child in enumerate(node, 1):
                item = (*at, f"item.{ordinal}")
                if (
                    child.tag != q(S, "tablePart") or set(child.attrib) != {q(R, "id")}
                    or list(child) or (child.text or "").strip()
                    or not package.target(name, child.get(q(R, "id")), "table")
                ):
                    unsupported(inventory, item)
                else:
                    inventory.add(item, "table_reference")
        elif node.tag == q(S, tag) and tag in _SHEET_LAYOUT | {"cols"}:
            layout(node, at, inventory, S, _SHEET_LAYOUT | {"cols", "col"}, source=name, package=package)
        elif (node.tag == q(S, "legacyDrawing") and set(node.attrib) == {q(R, "id")} and not list(node)
                and (drawing := package.target(name, node.get(q(R, "id")), "vmlDrawing"))):
            # The shapes of cell notes (comment boxes) in legacy VML.
            structural_text(node, inventory, at)
            inventory.add(at, "relationship")
            _vml(package, drawing)
        elif node.tag == q(S, "extLst") or office_extension(node.tag) or node.tag.startswith("{" + MC + "}"):
            extension(node, at, inventory, S, hidden=sheet_hidden)
        else:
            unsupported(inventory, at)
    for target in package.targets(name, "comments"):
        _comments(package, target, path, sheet_hidden, default_hidden, columns, row_visibility)
    for target in package.targets(name, "table"):
        _table(package, target)


def _comments(
    package: Package, name: str, sheet: Path, hidden: bool, default_hidden: bool,
    columns: bytearray, row_visibility: dict[int, bool],
) -> None:
    path = package.handled_part(name)
    root = package.xml(name, q(S, "comments"))
    inventory = package.inventory
    structural_text(root, inventory, path)
    attributes(root, set(), inventory, path)
    authors, comments = root.findall(q(S, "authors")), root.findall(q(S, "commentList"))
    if len(authors) != 1 or len(comments) != 1:
        raise invalid()
    for group in (authors[0], comments[0]):
        at = (*path, "authors" if group is authors[0] else "comments")
        inventory.add(at, "comment_group")
        attributes(group, set(), inventory, at)
        structural_text(group, inventory, at)
    for ordinal, author in enumerate(authors[0], 1):
        at = (*path, f"author.{ordinal}")
        if author.tag == q(S, "author") and not list(author):
            attributes(author, set(), inventory, at)
            # A note's author is cleared from the protected copy like the document's own author (PG-QA-04).
            inventory.value(at, _unescape(author.text or ""), lexical=author.tag, hidden=hidden,
                            node=("text", author))
        else:
            unsupported(inventory, at)
    seen = set()
    for ordinal, comment in enumerate(comments[0], 1):
        if comment.tag != q(S, "comment"):
            unsupported(inventory, (*path, f"item.{ordinal}"))
            continue
        row, col = _address(comment.get("ref", ""))
        at = (*sheet, f"row.{row}", f"cell.{col}", "comment")
        author = _index(comment.get("authorId", ""), len(authors[0]))
        if author >= len(authors[0]) or at in seen:
            raise invalid()
        seen.add(at)
        attributes(comment, {"ref", "authorId", "shapeId"}, inventory, at)
        structural_text(comment, inventory, at)
        children = comment.findall(q(S, "text"))
        if len(children) != 1:
            raise invalid()
        for index, child in enumerate(comment, 1):
            if child is not children[0]:
                unsupported(inventory, (*at, f"extra.{index}"))
        text, raw, offsets = _rich(children[0], at, inventory)
        comment_node = ("rich", children[0])
        comment_hidden = row_visibility.get(row, hidden or default_hidden) or bool(columns[col])
        inventory.value(at, text, lexical=raw, fragments=offsets, hidden=comment_hidden, node=comment_node)
    for index, child in enumerate(root, 1):
        if child not in (authors[0], comments[0]):
            unsupported(inventory, (*path, f"item.{index}"))


_VML_NAMESPACES = ("urn:schemas-microsoft-com:vml", "urn:schemas-microsoft-com:office:office",
                   "urn:schemas-microsoft-com:office:excel")
# Pictures, embedded objects and ink in a VML drawing are not read.
_VML_EXCLUDED = {"{urn:schemas-microsoft-com:vml}" + name for name in ("imagedata", "image")} | {
    "{urn:schemas-microsoft-com:office:office}" + name for name in ("OLEObject", "ink", "signatureline")}


def _vml(package: Package, name: str) -> None:
    """Legacy VML shapes of cell notes: every attribute and text is scanned and written like text."""
    path = package.handled_part(name)
    if name in package.vml:
        return
    package.vml.add(name)
    try:
        root = package.xml(name)
    except ElementTree.ParseError:
        unsupported(package.inventory, (*path, "layout"))
        return
    inventory = package.inventory
    if root.tag != "xml" or any(
            node.tag in _VML_EXCLUDED or (node.tag.startswith("{") and not node.tag.startswith(
                tuple("{" + space + "}" for space in _VML_NAMESPACES)))
            for node in root.iter()):
        unsupported(inventory, (*path, "layout"))
        return
    generic(root, (*path, "layout"), inventory)


def _table(package: Package, name: str) -> None:
    path = package.handled_part(name)
    root = package.xml(name, q(S, "table"))
    layout(root, (*path, "table"), package.inventory, S, frozenset({
        "table", "tableColumns", "tableColumn", "autoFilter", "tableStyleInfo",
    }))


def _defined_names(node: Element, path: Path, inventory: Inventory) -> None:
    inventory.add(path, "defined_names")
    attributes(node, set(), inventory, path)
    structural_text(node, inventory, path)
    for index, child in enumerate(node, 1):
        at = (*path, f"item.{index}")
        if child.tag != q(S, "definedName") or list(child):
            unsupported(inventory, at)
            continue
        expression = child.text or ""
        verified = (
            not set(child.attrib) - {"name", "localSheetId", "hidden", "comment"}
            and _DIGITS.fullmatch(child.get("localSheetId", "0")) is not None
            and _BOOLEAN.fullmatch(child.get("hidden", "0")) is not None
            and bool(expression) and _formula.tokens(expression) is not None
        )
        inventory.add(at, "defined_name", None if verified else Issue.FORMULA_UNVERIFIED)
        inventory.value((*at, "name"), _unescape(child.get("name", "")))
        inventory.value((*at, "expression"), expression, node=("formula", child) if verified else None)
        for ordinal, (name, value) in enumerate(sorted(child.attrib.items()), 1):
            if name not in ("name", "localSheetId", "hidden"):
                inventory.value((*at, f"attribute.{ordinal}"), value, lexical=name)


def _calculation(node: Element, path: Path, inventory: Inventory) -> None:
    inventory.add(path, "layout")
    if (list(node) or (node.text or "").strip() or any(
            name not in _CALCULATION or not _CALCULATION[name].fullmatch(value) for name, value in node.attrib.items())):
        unsupported(inventory, (*path, "attributes"))


def _calc_chain(package: Package, name: str) -> None:
    """The calculation order lists formula cells only: addresses and flags, no text."""
    path = package.handled_part(name)
    root = package.xml(name, q(S, "calcChain"))
    inventory = package.inventory
    structural_text(root, inventory, path)
    attributes(root, set(), inventory, path)
    for index, child in enumerate(root, 1):
        at = (*path, f"item.{index}")
        if (child.tag != q(S, "c") or list(child) or (child.text or "").strip()
                or set(child.attrib) - {"r", "i", "s", "l", "t", "a"} or "r" not in child.attrib
                or not _CELL.fullmatch(child.get("r"))
                or not _DIGITS.fullmatch(child.get("i", "0"))
                or any(not _BOOLEAN.fullmatch(child.get(flag, "0")) for flag in "slta")):
            unsupported(inventory, at)
        else:
            inventory.add(at, "layout")


def extract_xlsx(blob: bytes, header: bool, inventory: Inventory) -> None:
    package = Package(blob, "excel", inventory)
    name = package.main
    path = package.handled_part(name)
    root = package.xml(name, q(S, "workbook"))
    attributes(root, set(), inventory, path)
    structural_text(root, inventory, path)
    strings = _shared(package)
    style_count = 0
    for role, tag in (("styles", "styleSheet"), ("theme", "theme")):
        targets = package.targets(name, role)
        if len(targets) > 1:
            raise invalid()
        for target in targets:
            at = (*package.handled_part(target), "layout")
            if role == "theme":
                layout(package.xml(target, q(DRAWING, tag)), at, inventory, DRAWING, _THEME_LAYOUT)
            else:
                style_sheet = package.xml(target, q(S, tag))
                groups = style_sheet.findall(q(S, "cellXfs"))
                if len(groups) > 1:
                    raise invalid()
                if groups:
                    if any(child.tag != q(S, "xf") for child in groups[0]):
                        raise invalid()
                    style_count = len(groups[0])
                layout(style_sheet, at, inventory, S, _STYLE)
    sheets = root.findall(q(S, "sheets"))
    if len(sheets) != 1 or not len(sheets[0]):
        raise invalid()
    if len(sheets[0]) > 1024:
        raise IngestionError(Issue.RESOURCE_LIMIT)
    for index, child in enumerate(root, 1):
        tag = local(child.tag)
        at = (*path, f"item.{index}")
        if child is sheets[0]:
            attributes(child, set(), inventory, at)
            structural_text(child, inventory, at)
        elif child.tag == q(S, "definedNames"):
            _defined_names(child, at, inventory)
        elif child.tag == q(S, "calcPr"):
            _calculation(child, at, inventory)
        elif child.tag == q(S, tag) and tag in _BOOK_LAYOUT:
            layout(child, at, inventory, S, _BOOK_LAYOUT)
        elif child.tag == q(S, "extLst") or office_extension(child.tag) or child.tag.startswith("{" + MC + "}"):
            extension(child, at, inventory, S)
        else:
            unsupported(inventory, at)
    calculation, extensions = root.findall(q(S, "calcPr")), root.findall(q(S, "extLst"))
    if len(calculation) > 1 or len(extensions) > 1:
        raise invalid()
    if inventory.nodes is not None:
        # The writer asks Excel to recalculate formulas whose stored results it removed.
        inventory.calculation = (root, calculation[0] if calculation else None,
                                 extensions[0] if extensions else None)
    for target in package.targets(name, "calcChain"):
        _calc_chain(package, target)
    targets, ids, names = set(), set(), set()
    for index, sheet in enumerate(sheets[0], 1):
        at = ("workbook", f"sheet.{index}")
        if sheet.tag != q(S, "sheet"):
            unsupported(inventory, at)
            continue
        target = package.target(name, sheet.get(q(R, "id")), "worksheet")
        state = sheet.get("state", "visible")
        title = sheet.get("name")
        ident = _index(sheet.get("sheetId", ""), 99_999_999)
        if (
            title is None or not title or state not in {"visible", "hidden", "veryHidden"}
            or not ident or ident in ids or title.casefold() in names
        ):
            raise invalid()
        ids.add(ident)
        names.add(title.casefold())
        if not target:
            inventory.add(at, "sheet", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
            continue
        if target in targets:
            raise invalid()
        targets.add(target)
        inventory.add(at, "sheet")
        package.handled_part(target)
        attributes(sheet, {q(R, "id"), "name", "state", "sheetId"}, inventory, at)
        if list(sheet):
            unsupported(inventory, (*at, "children"))
        structural_text(sheet, inventory, at)
        hidden = state != "visible"
        inventory.value((*at, "name"), _unescape(title), lexical=title, hidden=hidden)
        inventory.value((*at, "part_name"), target, hidden=hidden)
        inventory.value((*at, "visibility"), state, hidden=hidden)
        _sheet(package, target, at, strings, hidden, header, style_count)
    custom_items(package, name)
    package.finish()
