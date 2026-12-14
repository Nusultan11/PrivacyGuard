"""Word paragraphs and tables, with run-to-segment offsets.

The body, headers, footers, footnotes, endnotes and comments are read as paragraphs. Styles,
settings, numbering, fonts and the theme are walked as layout: closed values (enumerations, numbers,
script codes, known fonts and built-in style names) are structural, every other attribute is a
scanned value. Generic data parts (customXml) are scanned whole.
"""

from xml.etree.ElementTree import Element

from ._document_extract import Inventory
from ._ooxml import (
    DRAWING, MC, R, W, XML, Package, attribute_value, attributes, extension, invalid, local, markup_value,
    office_extension, q, structural_text, unsupported,
)
from .document_ir import Issue, Path


_TEXT = q(W, "t")
_RUN_SPECIAL = {
    q(W, "tab"): "\t", q(W, "br"): "\n", q(W, "cr"): "\n",
    q(W, "noBreakHyphen"): "‑", q(W, "softHyphen"): "­",
}
_REVISION_ATTRIBUTES = {q(W, name) for name in (
    "rsidR", "rsidRPr", "rsidRDefault", "rsidP", "rsidDel", "rsidSect", "rsidTr",
)} | {q("http://schemas.microsoft.com/office/word/2010/wordml", name)
     for name in ("paraId", "textId")}
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_VML_OFFICE = "urn:schemas-microsoft-com:office:office"
_VML = "urn:schemas-microsoft-com:vml"
_LAYOUT = frozenset("""
    pPr rPr tblPr trPr tcPr tblGrid gridCol tblPrEx pStyle rStyle tblStyle jc spacing ind
    tabs tab keepNext keepLines pageBreakBefore widowControl contextualSpacing mirrorIndents
    suppressAutoHyphens outlineLvl numPr ilvl numId lvlStart lvlRestart lvlText lvlJc lvl
    sz szCs b bCs i iCs u color highlight rFonts lang vertAlign vanish webHidden specVanish
    caps smallCaps strike dstrike shadow outline emboss imprint position kern w fitText
    shd bdr pBdr tblBorders tcBorders top left bottom right start end insideH insideV
    tl2br tr2bl tblW tcW tblCellMar tcMar tblInd tblLook tblLayout tblpPr tblOverlap
    gridSpan vMerge hMerge vAlign textDirection noWrap trHeight cantSplit tblHeader
    gridBefore gridAfter wBefore wAfter cnfStyle sectPr pgSz pgMar cols col docGrid
    titlePg type pgNumType lnNumType formProt vAlign pgBorders textAlignment bidi rtl
    framePr snapToGrid suppressLineNumbers overflowPunct wordWrap adjustRightInd
    docDefaults rPrDefault pPrDefault latentStyles lsdException style name aliases
    basedOn next link uiPriority qFormat semiHidden unhideWhenUsed hidden autoRedefine
    locked personal personalCompose personalReply tblStylePr
    fonts font altName panose1 charset family notTrueType pitch sig
    abstractNum num multiLevelType nsid tmpl startOverride lvlOverride numPicBullet
    zoom proofState defaultTabStop characterSpacingControl compat compatSetting
    evenAndOddHeaders updateFields doNotHyphenateCaps autoHyphenation hyphenationZone
    displayBackgroundShape decimalSymbol listSeparator themeFontLang clrSchemeMapping
    rsids rsidRoot rsid mathPr
    optimizeForBrowser allowPNG doNotRelyOnCSS divs div webSettings
    styles settings numbering abstractNumId numFmt start suff isLgl legacy numIdMacAtCleanup
    tblStyleRowBandSize tblStyleColBandSize tblCellSpacing tblCaption tblDescription bidiVisual
    doNotAutoCompressPictures useFELayout savePreviewPicture doNotSaveAsSingleFile
    footnotePr endnotePr footnote endnote numRestart pos noEndnote rtlGutter paperSrc
    shapeDefaults doNotDisplayPageBoundaries bordersDoNotSurroundHeader bordersDoNotSurroundFooter
    mirrorMargins gutterAtTop defaultTableStyle drawingGridHorizontalSpacing
    drawingGridVerticalSpacing displayHorizontalDrawingGridEvery displayVerticalDrawingGridEvery
    doNotUseMarginsForDrawingGridOrigin noPunctuationKerning printTwoOnOne strictFirstAndLastChars
    doNotShadeFormData doNotValidateAgainstSchema saveSubsetFonts embedTrueTypeFonts
    embedSystemFonts hideSpellingErrors hideGrammaticalErrors activeWritingStyle view
    removePersonalInformation removeDateAndTime doNotTrackMoves doNotTrackFormatting
    alwaysShowPlaceholderText bookFoldPrinting autoFormatOverride styleLockTheme styleLockQFSet
    stylePaneFormatFilter stylePaneSortMethod printFractionalCharacterWidth printFormsData
    printPostScriptOverText doNotEmbedSmartTags doNotIncludeSubdocsInStats linkStyles
    consecutiveHyphenLimit doNotAutofitConstrainedTables clickAndTypeStyle forceUpgrade
    uiCompat97To2003 revisionView alwaysMergeEmptyNamespace trackRevisions doNotPromptForConvert
    em eastAsianLayout effect cs oMath noProof kinsoku topLinePunct autoSpaceDE autoSpaceDN
    textboxTightWrap divId marLeft marRight marTop marBottom divBdr blockQuote bodyDiv
    readModeInkLockDown documentProtection writeProtection printerSettings
""".split())
# Settings carry the equation defaults and the legacy drawing defaults of the document.
_FOREIGN = {
    MATH: frozenset("""
        mathPr mathFont brkBin brkBinSub smallFrac dispDef lMargin rMargin defJc preSp postSp
        interSp intraSp wrapIndent wrapRight intLim naryLim
    """.split()),
    _VML_OFFICE: frozenset({"shapedefaults", "shapelayout", "idmap", "rules", "r", "proxy", "colormru",
                            "colormenu"}),
}
_FOREIGN_ATTRIBUTES = (MATH, _VML_OFFICE, _VML)
_THEME_LAYOUT = frozenset("""
    theme themeElements clrScheme dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5
    accent6 hlink folHlink sysClr srgbClr fontScheme majorFont minorFont latin ea cs font
    fmtScheme fillStyleLst lnStyleLst effectStyleLst bgFillStyleLst solidFill gradFill gsLst
    gs schemeClr tint shade satMod lumMod lumOff alpha alphaMod lin path fillToRect ln
    prstDash miter round bevel headEnd tailEnd noFill effectStyle effectLst outerShdw
    innerShdw scene3d camera lightRig rot sp3d bevelT objectDefaults extraClrSchemeLst
    spDef lnDef txDef spPr bodyPr lstStyle style lnRef fillRef effectRef fontRef
    satOff hueMod hueOff sym prstGeom avLst
""".split())
# Zero-width markers inside a paragraph or a run: spelling marks, bookmarks, comment ranges and
# references to notes and comments, rendered page breaks, field boundaries.
_PARAGRAPH_MARKERS = {q(W, name) for name in (
    "proofErr", "bookmarkStart", "bookmarkEnd", "lastRenderedPageBreak", "commentRangeStart",
    "commentRangeEnd", "permStart", "permEnd",
)}
_RUN_MARKERS = {q(W, name) for name in (
    "lastRenderedPageBreak", "footnoteReference", "endnoteReference", "commentReference",
    "footnoteRef", "endnoteRef", "annotationRef", "separator", "continuationSeparator", "fldChar",
)}
# Notes and comments: part role, root tag, child tag, path component of each entry.
_NOTES = (("footnotes", "footnotes", "footnote"), ("endnotes", "endnotes", "endnote"),
          ("comments", "comments", "comment"))
_NOTE_ATTRIBUTES = {q(W, name) for name in ("id", "type", "author", "date", "initials")}
_MAX_GENERIC = 50_000


def layout(
    node: Element, path: Path, inventory: Inventory, ns: str, allowed: frozenset[str],
    *, source: str = "", package: Package | None = None, depth: int = 0,
) -> None:
    """Inventory formatting values while treating extension markup conservatively."""
    if depth > 15:
        unsupported(inventory, path)
        return
    tag = local(node.tag)
    if node.tag == q(ns, "extLst") or node.tag.startswith("{" + MC + "}") or office_extension(node.tag):
        extension(node, path, inventory, ns)
        return
    foreign = ns == W and any(node.tag == q(space, tag) and tag in tags for space, tags in _FOREIGN.items())
    if ns == W and tag in {"headerReference", "footerReference"} and node.tag == q(W, tag):
        role = "header" if tag == "headerReference" else "footer"
        if package is None or not package.target(source, node.get(q(R, "id")), role):
            inventory.add(path, "markup", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
            return
    elif not foreign and (node.tag != q(ns, tag) or tag not in allowed):
        unsupported(inventory, path)
        return
    inventory.add(path, "layout")
    structural_text(node, inventory, path)
    for index, name in enumerate(sorted(node.attrib), 1):
        if name in _REVISION_ATTRIBUTES:
            continue
        at = (*path, f"attribute.{index}")
        # Names, literal formats, numbering labels and similar strings can be sensitive.
        if (not name.startswith("{") or name.startswith("{" + ns + "}") or office_extension(name)
                or (foreign and name.startswith(tuple("{" + space + "}" for space in _FOREIGN_ATTRIBUTES)))):
            attribute_value(inventory, at, node, name)
        elif name == q(R, "id") and tag in {"headerReference", "footerReference"}:
            inventory.add(at, "relationship")
        elif package is not None and package.printer_reference(source, node, name, at):
            pass
        elif name != q(MC, "Ignorable"):
            unsupported(inventory, at)
    for index, child in enumerate(node, 1):
        layout(child, (*path, f"layout.{index}"), inventory, ns, allowed,
               source=source, package=package, depth=depth + 1)


def generic(node: Element, path: Path, inventory: Inventory, depth: int = 0) -> None:
    """A data part without a reader of its own: every attribute and text is a scanned value, written
    like text when something is found in it."""
    if depth > 24 or len(path) > 22:
        unsupported(inventory, path)
        return
    inventory.add(path, "layout")
    for index, name in enumerate(sorted(node.attrib), 1):
        markup_value(inventory, (*path, f"attribute.{index}"), node.get(name), lexical=name,
                     element=node.tag, attribute=name, node=("attribute", node, name))
    if (node.text or "").strip():
        markup_value(inventory, (*path, "text"), node.text, lexical=node.tag, element=node.tag,
                     node=None if len(node) else ("text", node))
    for index, child in enumerate(node, 1):
        generic(child, (*path, f"item.{index}"), inventory, depth + 1)
        if (child.tail or "").strip():
            inventory.value((*path, f"tail.{index}"), child.tail)


class Word:
    def __init__(self, package: Package, name: str) -> None:
        self.package = package
        self.name = name
        self.inventory = package.inventory

    def layout(self, node: Element, path: Path) -> None:
        layout(node, path, self.inventory, W, _LAYOUT, source=self.name, package=self.package)

    def marker(self, node: Element, path: Path) -> None:
        """A zero-width marker; a bookmark name is a scanned value."""
        if list(node) or (node.text or "").strip():
            unsupported(self.inventory, path)
            return
        self.inventory.add(path, "layout")
        for index, name in enumerate(sorted(node.attrib), 1):
            at = (*path, f"attribute.{index}")
            if name.startswith("{" + W + "}") or office_extension(name):
                attribute_value(self.inventory, at, node, name)
            else:
                unsupported(self.inventory, at)

    def run(self, node: Element, path: Path) -> str:
        """One run: its text, tabs and breaks; formatting and zero-width markers are layout."""
        attributes(node, _REVISION_ATTRIBUTES, self.inventory, path)
        structural_text(node, self.inventory, path)
        fragments = []
        for item_index, item in enumerate(node, 1):
            item_path = (*path, f"item.{item_index}")
            if item.tag == _TEXT:
                if list(item):
                    unsupported(self.inventory, (*item_path, "children"))
                attributes(item, {q(XML, "space")}, self.inventory, item_path)
                fragments.append(item.text or "")
                self.inventory.add(item_path, "text_run")
            elif item.tag in _RUN_SPECIAL:
                attributes(item, {q(W, "type"), q(W, "clear")} if item.tag == q(W, "br") else set(),
                           self.inventory, item_path)
                if list(item):
                    unsupported(self.inventory, (*item_path, "children"))
                structural_text(item, self.inventory, item_path)
                self.inventory.add(item_path, "text_control")
                fragments.append(_RUN_SPECIAL[item.tag])
            elif item.tag == q(W, "rPr"):
                self.layout(item, item_path)
            elif item.tag in _RUN_MARKERS:
                self.marker(item, item_path)
            elif item.tag == q(W, "instrText") and not list(item):
                # A field code (PAGE, DATE, HYPERLINK "…"): scanned, never written.
                attributes(item, {q(XML, "space")}, self.inventory, item_path)
                self.inventory.value(item_path, item.text or "", lexical=item.tag)
            else:
                unsupported(self.inventory, item_path)
        return "".join(fragments)

    def hyperlink(self, node: Element, path: Path) -> str:
        """A link around runs: the runs are paragraph text; its target address is a scanned value of the
        relationship part, written like text (an e-mail found in the text is found in mailto: too)."""
        for ordinal, name in enumerate(sorted(node.attrib), 1):
            at = (*path, f"attribute.{ordinal}")
            if name == q(R, "id"):
                if self.package.target(self.name, node.get(name), "hyperlink") is None:
                    self.inventory.add(at, "markup", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
                else:
                    self.inventory.add(at, "relationship")
            elif name in {q(W, key) for key in ("anchor", "tooltip", "history", "docLocation", "tgtFrame")}:
                attribute_value(self.inventory, at, node, name)
            elif office_extension(name):
                attribute_value(self.inventory, at, node, name)
            else:
                unsupported(self.inventory, at)
        structural_text(node, self.inventory, path)
        self.inventory.add(path, "layout")
        chunks = []
        for index, child in enumerate(node, 1):
            at = (*path, f"item.{index}")
            if child.tag == q(W, "r"):
                chunks.append(self.run(child, at))
            elif child.tag in _PARAGRAPH_MARKERS:
                self.marker(child, at)
            else:
                unsupported(self.inventory, at)
        return "".join(chunks)

    def paragraph(self, node: Element, path: Path) -> None:
        attributes(node, _REVISION_ATTRIBUTES, self.inventory, path)
        structural_text(node, self.inventory, path)
        chunks = []
        offsets = []
        position = 0
        for index, child in enumerate(node, 1):
            at = (*path, f"item.{index}")
            if child.tag == q(W, "pPr"):
                self.layout(child, at)
                continue
            if child.tag in _PARAGRAPH_MARKERS:
                self.marker(child, at)
                continue
            if child.tag == q(W, "r"):
                chunk = self.run(child, at)
            elif child.tag == q(W, "hyperlink"):
                chunk = self.hyperlink(child, at)
            else:
                unsupported(self.inventory, at)
                continue
            chunks.append(chunk)
            offsets.append((index, position, position + len(chunk)))
            position += len(chunk)
        self.inventory.value(path, "".join(chunks), fragments=tuple(offsets), node=("paragraph", node))

    def blocks(self, node: Element, path: Path, depth: int = 0, *, own_attributes: bool = True) -> None:
        if depth >= 6:
            unsupported(self.inventory, (*path, "nested_content"))
            return
        structural_text(node, self.inventory, path)
        if own_attributes:
            attributes(node, _REVISION_ATTRIBUTES, self.inventory, path)
        for index, child in enumerate(node, 1):
            at = (*path, f"item.{index}")
            if child.tag == q(W, "p"):
                style = child.find(f"{q(W, 'pPr')}/{q(W, 'pStyle')}")
                style_name = "" if style is None else style.get(q(W, "val"), "")
                level = child.find(f"{q(W, 'pPr')}/{q(W, 'outlineLvl')}")
                role = "heading" if style_name.startswith("Heading") or level is not None else "paragraph"
                self.paragraph(child, (*at, role))
            elif child.tag == q(W, "tbl"):
                self.table(child, (*at, "table"), depth)
            elif child.tag in {q(W, "sectPr"), q(W, "tcPr")}:
                self.layout(child, at)
            elif child.tag in _PARAGRAPH_MARKERS:
                self.marker(child, at)
            else:
                unsupported(self.inventory, at)

    def table(self, node: Element, path: Path, depth: int) -> None:
        self.inventory.add(path, "table")
        attributes(node, _REVISION_ATTRIBUTES, self.inventory, path)
        structural_text(node, self.inventory, path)
        row_number = 0
        for index, child in enumerate(node, 1):
            if child.tag in {q(W, "tblPr"), q(W, "tblGrid")}:
                self.layout(child, (*path, f"layout.{index}"))
            elif child.tag in _PARAGRAPH_MARKERS:
                self.marker(child, (*path, f"item.{index}"))
            elif child.tag != q(W, "tr"):
                unsupported(self.inventory, (*path, f"item.{index}"))
            else:
                row_number += 1
                row = (*path, f"row.{row_number}")
                self.inventory.add(row, "row")
                attributes(child, _REVISION_ATTRIBUTES, self.inventory, row)
                structural_text(child, self.inventory, row)
                column = 0
                for child_index, item in enumerate(child, 1):
                    if item.tag == q(W, "tc"):
                        column += 1
                        cell = (*row, f"cell.{column}")
                        self.inventory.add(cell, "cell")
                        self.blocks(item, cell, depth + 1)
                    elif item.tag in {q(W, "trPr"), q(W, "tblPrEx")}:
                        self.layout(item, (*row, f"layout.{child_index}"))
                    elif item.tag in _PARAGRAPH_MARKERS:
                        self.marker(item, (*row, f"item.{child_index}"))
                    else:
                        unsupported(self.inventory, (*row, f"item.{child_index}"))

    def notes(self, root: Element, path: Path, entry: str) -> None:
        """Footnotes, endnotes or comments: each entry holds paragraphs and tables."""
        attributes(root, set(), self.inventory, path)
        structural_text(root, self.inventory, path)
        for index, child in enumerate(root, 1):
            at = (*path, f"item.{index}")
            if child.tag != q(W, entry):
                unsupported(self.inventory, at)
                continue
            self.inventory.add(at, "block")
            # A comment's author and initials are cleared by Core; its date and ids are scanned.
            for ordinal, name in enumerate(sorted(child.attrib), 1):
                if name in _NOTE_ATTRIBUTES or name in _REVISION_ATTRIBUTES or office_extension(name):
                    attribute_value(self.inventory, (*at, f"attribute.{ordinal}"), child, name)
                else:
                    unsupported(self.inventory, (*at, f"attribute.{ordinal}"))
            self.blocks(child, at, own_attributes=False)


def extract_docx(blob: bytes, inventory: Inventory) -> None:
    package = Package(blob, "word", inventory)
    name = package.main
    path = package.handled_part(name)
    root = package.xml(name, q(W, "document"))
    attributes(root, set(), inventory, path)
    structural_text(root, inventory, path)
    if len(root.findall(q(W, "body"))) != 1:
        raise invalid()
    for index, child in enumerate(root, 1):
        if child.tag == q(W, "body"):
            inventory.add((*path, "body"), "body")
            Word(package, name).blocks(child, (*path, "body"))
        elif child.tag == q(W, "background") and not list(child):
            layout(child, (*path, f"item.{index}"), inventory, W, frozenset({"background"}))
        else:
            unsupported(inventory, (*path, f"item.{index}"))
    for role, tag in (("header", "hdr"), ("footer", "ftr")):
        for target in package.targets(name, role):
            at = package.handled_part(target)
            inventory.add((*at, role), role)
            Word(package, target).blocks(package.xml(target, q(W, tag)), (*at, role))
    for role, tag, entry in _NOTES:
        for target in package.targets(name, role):
            Word(package, target).notes(package.xml(target, q(W, tag)), package.handled_part(target), entry)
    for role, tag in (
        ("styles", "styles"), ("settings", "settings"), ("numbering", "numbering"),
        ("fontTable", "fonts"), ("webSettings", "webSettings"), ("theme", "theme"),
        ("ms-stylesWithEffects", "styles"),
    ):
        for target in package.targets(name, role):
            at = (*package.handled_part(target), "layout")
            if role == "theme":
                layout(package.xml(target, q(DRAWING, tag)), at, inventory, DRAWING, _THEME_LAYOUT)
            else:
                Word(package, target).layout(package.xml(target, q(W, tag)), at)
    # Comment threads, their people and identifiers (Office extension markup).
    for role in ("ms-commentsExtended", "ms-commentsIds", "ms-commentsExtensible", "ms-people"):
        for target in package.targets(name, role):
            root = package.xml(target)
            if not office_extension(root.tag):
                raise invalid()
            extension(root, (*package.handled_part(target), "layout"), inventory, W)
    custom_items(package, name)
    package.finish()


def custom_items(package: Package, source: str) -> None:
    """Custom XML data (bibliography, server properties) and its properties are scanned whole."""
    for target in package.targets(source, "customXml"):
        root = package.xml(target)
        generic(root, (*package.handled_part(target), "layout"), package.inventory)
        for properties in package.targets(target, "customXmlProps"):
            root = package.xml(properties)
            generic(root, (*package.handled_part(properties), "layout"), package.inventory)
