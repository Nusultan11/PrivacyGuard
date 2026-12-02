"""Word paragraphs and tables, with run-to-segment offsets."""

from xml.etree.ElementTree import Element

from ._document_extract import Inventory
from ._ooxml import (
    DRAWING, MC, R, W, XML, Package, attributes, extension, invalid, local, office_extension, q, structural_text,
    unsupported,
)
from .document_ir import Issue, Path


_TEXT = q(W, "t")
_RUN_SPECIAL = {
    q(W, "tab"): "\t", q(W, "br"): "\n", q(W, "cr"): "\n",
    q(W, "noBreakHyphen"): "\u2011", q(W, "softHyphen"): "\u00ad",
}
_REVISION_ATTRIBUTES = {q(W, name) for name in (
    "rsidR", "rsidRPr", "rsidRDefault", "rsidP", "rsidDel", "rsidSect", "rsidTr",
)} | {q("http://schemas.microsoft.com/office/word/2010/wordml", name)
     for name in ("paraId", "textId")}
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
    optimizeForBrowser allowPNG doNotRelyOnCSS divs webSettings
""".split())
_THEME_LAYOUT = frozenset("""
    theme themeElements clrScheme dk1 lt1 dk2 lt2 accent1 accent2 accent3 accent4 accent5
    accent6 hlink folHlink sysClr srgbClr fontScheme majorFont minorFont latin ea cs font
    fmtScheme fillStyleLst lnStyleLst effectStyleLst bgFillStyleLst solidFill gradFill gsLst
    gs schemeClr tint shade satMod lumMod lumOff alpha alphaMod lin path fillToRect ln
    prstDash miter round bevel headEnd tailEnd noFill effectStyle effectLst outerShdw
    innerShdw scene3d camera lightRig rot sp3d bevelT objectDefaults extraClrSchemeLst
    spDef lnDef txDef spPr bodyPr lstStyle style lnRef fillRef effectRef fontRef
""".split())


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
    if ns == W and tag in {"headerReference", "footerReference"} and node.tag == q(W, tag):
        role = "header" if tag == "headerReference" else "footer"
        if package is None or not package.target(source, node.get(q(R, "id")), role):
            inventory.add(path, "markup", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
            return
    elif node.tag != q(ns, tag) or tag not in allowed:
        unsupported(inventory, path)
        return
    inventory.add(path, "layout")
    structural_text(node, inventory, path)
    for index, (name, value) in enumerate(sorted(node.attrib.items()), 1):
        if name in _REVISION_ATTRIBUTES:
            continue
        # Names, literal formats, numbering labels and similar strings can be sensitive.
        if not name.startswith("{") or name.startswith("{" + ns + "}") or office_extension(name):
            inventory.value((*path, f"attribute.{index}"), value, lexical=name)
        elif name == q(R, "id") and tag in {"headerReference", "footerReference"}:
            inventory.value((*path, f"attribute.{index}"), value, lexical=name)
        elif name != q("http://schemas.openxmlformats.org/markup-compatibility/2006", "Ignorable"):
            unsupported(inventory, (*path, f"attribute.{index}"))
    for index, child in enumerate(node, 1):
        layout(child, (*path, f"layout.{index}"), inventory, ns, allowed,
               source=source, package=package, depth=depth + 1)


class Word:
    def __init__(self, package: Package, name: str) -> None:
        self.package = package
        self.name = name
        self.inventory = package.inventory

    def layout(self, node: Element, path: Path) -> None:
        layout(node, path, self.inventory, W, _LAYOUT, source=self.name, package=self.package)

    def paragraph(self, node: Element, path: Path) -> None:
        attributes(node, _REVISION_ATTRIBUTES, self.inventory, path)
        structural_text(node, self.inventory, path)
        chunks = []
        offsets = []
        position = 0
        _BENIGN_P_MARKERS = {
            q(W, "proofErr"), q(W, "bookmarkStart"), q(W, "bookmarkEnd"),
            q(W, "lastRenderedPageBreak"),
        }
        for index, child in enumerate(node, 1):
            at = (*path, f"item.{index}")
            if child.tag == q(W, "pPr"):
                self.layout(child, at)
                continue
            if child.tag in _BENIGN_P_MARKERS:
                if list(child) or (child.text and child.text.strip()):
                    unsupported(self.inventory, at)
                else:
                    self.inventory.add(at, "word_marker")
                continue
            if child.tag != q(W, "r"):
                unsupported(self.inventory, at)
                continue
            attributes(child, _REVISION_ATTRIBUTES, self.inventory, at)
            structural_text(child, self.inventory, at)
            fragments = []
            for item_index, item in enumerate(child, 1):
                item_path = (*at, f"item.{item_index}")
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
                else:
                    unsupported(self.inventory, item_path)
            chunk = "".join(fragments)
            chunks.append(chunk)
            offsets.append((index, position, position + len(chunk)))
            position += len(chunk)
        self.inventory.value(path, "".join(chunks), fragments=tuple(offsets), node=("paragraph", node))

    def blocks(self, node: Element, path: Path, depth: int = 0) -> None:
        if depth >= 6:
            unsupported(self.inventory, (*path, "nested_content"))
            return
        structural_text(node, self.inventory, path)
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
                    else:
                        unsupported(self.inventory, (*row, f"item.{child_index}"))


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
        else:
            unsupported(inventory, (*path, f"item.{index}"))
    for role, tag in (("header", "hdr"), ("footer", "ftr")):
        for target in package.targets(name, role):
            at = package.handled_part(target)
            inventory.add((*at, role), role)
            Word(package, target).blocks(package.xml(target, q(W, tag)), (*at, role))
    for role, tag in (
        ("styles", "styles"), ("settings", "settings"), ("numbering", "numbering"),
        ("fontTable", "fonts"), ("webSettings", "webSettings"), ("theme", "theme"),
    ):
        for target in package.targets(name, role):
            at = (*package.handled_part(target), "layout")
            if role == "theme":
                layout(package.xml(target, q(DRAWING, tag)), at, inventory, DRAWING, _THEME_LAYOUT)
            else:
                Word(package, target).layout(package.xml(target, q(W, tag)), at)
    package.finish()
