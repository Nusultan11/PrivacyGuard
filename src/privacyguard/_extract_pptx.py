"""PowerPoint slides, notes, comments, masters and layouts as DrawingML paragraphs with run offsets.

Every element of PresentationML and DrawingML is walked; its attributes and stray texts are
inventoried as scanned values. Pictures, media, charts, diagrams, embedded objects, links and
foreign markup make coverage partial.
"""

from xml.etree.ElementTree import Element

from ._document_extract import Inventory
from ._extract_docx import custom_items
from ._ooxml import (
    DRAWING, MC, PML, R, XML, Package, attribute_value, attributes, invalid, markup_value, office_extension, q,
    structural_text, unsupported,
)
from .document_ir import Issue, Path


A = DRAWING
MODERN = "http://schemas.microsoft.com/office/powerpoint/2018/8/main"
_TABLE = "http://schemas.openxmlformats.org/drawingml/2006/table"
_SHAPES = {q(PML, name) for name in ("sp", "grpSp", "graphicFrame", "cxnSp", "pic", "contentPart")}
_EXCLUDED = {q(PML, name) for name in ("pic", "contentPart", "oleObj", "controls", "control", "custData")}
# Relationship references that point to parts this extractor reads.
_REFERENCES = {
    q(PML, "sldId"): "slide", q(PML, "sldMasterId"): "slideMaster", q(PML, "notesMasterId"): "notesMaster",
    q(PML, "handoutMasterId"): "handoutMaster", q(PML, "sldLayoutId"): "slideLayout",
}
# Shape names and alternative texts are written like text; comment authors are cleared by Core.
_WRITABLE = {
    q(PML, "cNvPr"): ("name", "descr", "title"),
    q(PML, "cmAuthor"): ("name", "initials"),
    q(MODERN, "author"): ("name", "initials", "userId", "providerId"),
}


def _flag(value: str | None) -> bool:
    if value not in (None, "0", "1", "true", "false"):
        raise invalid()
    return value in ("1", "true")


class Deck:
    def __init__(self, package: Package) -> None:
        self.package = package
        self.inventory = package.inventory
        self.source = ""

    def walk(self, node: Element, path: Path, hidden: bool, *, kind: str = "layout", depth: int = 0) -> None:
        inventory = self.inventory
        tag = node.tag
        if tag == q(A, "p"):
            self.paragraph(node, path, hidden)
            return
        if depth > 16 or len(path) > 20:
            unsupported(inventory, path)
            return
        namespace = tag[1:].split("}", 1)[0] if tag.startswith("{") else ""
        if (namespace not in (PML, A, MC) and not office_extension(tag)) or tag in _EXCLUDED or (
                tag == q(A, "graphicData") and node.get("uri") != _TABLE):
            # Pictures, media, charts, diagrams, ink, controls and embedded objects are not read.
            unsupported(inventory, path)
            return
        if tag in _SHAPES:
            properties = node.find(f"./*/{q(PML, 'cNvPr')}")
            hidden = hidden or (properties is not None and _flag(properties.get("hidden")))
        if tag == q(PML, "text"):
            # A legacy comment: plain text.
            if node.attrib or list(node):
                unsupported(inventory, path)
                return
            inventory.value((*path, "comment"), node.text or "", hidden=hidden, node=("text", node))
            return
        inventory.add(path, kind)
        writable = _WRITABLE.get(tag, ())
        for index, (name, value) in enumerate(sorted(node.attrib.items()), 1):
            at = (*path, f"attribute.{index}")
            if name == q(R, "id") and tag in _REFERENCES and self.package.target(self.source, value, _REFERENCES[tag]):
                inventory.add(at, "relationship")
            elif name.startswith("{" + R + "}"):
                inventory.add(at, "markup", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
            elif name in writable:
                inventory.value(at, value, lexical=f"{tag}@{name}", hidden=hidden, node=("attribute", node, name))
            else:
                attribute_value(inventory, at, node, name, hidden=hidden)
        if (node.text or "").strip():
            markup_value(inventory, (*path, "text"), node.text, lexical=tag, hidden=hidden, element=tag)
        for index, child in enumerate(node, 1):
            self.walk(child, (*path, f"item.{index}"), hidden, depth=depth + 1)
            if (child.tail or "").strip():
                inventory.value((*path, f"tail.{index}"), child.tail, hidden=hidden)

    def paragraph(self, node: Element, path: Path, hidden: bool) -> None:
        inventory = self.inventory
        attributes(node, set(), inventory, path, hidden=hidden)
        structural_text(node, inventory, path)
        chunks, offsets, position = [], [], 0
        for index, child in enumerate(node, 1):
            at = (*path, f"item.{index}")
            if child.tag in (q(A, "pPr"), q(A, "endParaRPr")):
                self.walk(child, at, hidden)
                continue
            if child.tag not in (q(A, "r"), q(A, "fld"), q(A, "br")):
                unsupported(inventory, at)
                continue
            structural_text(child, inventory, at)
            if child.tag == q(A, "fld"):
                # A field (slide number, date) keeps its last displayed text in a:t.
                if set(child.attrib) - {"id", "type"}:
                    unsupported(inventory, (*at, "attributes"))
                for ordinal, name in enumerate(sorted(child.attrib), 1):
                    attribute_value(inventory, (*at, f"attribute.{ordinal}"), child, name, hidden=hidden)
            else:
                attributes(child, set(), inventory, at, hidden=hidden)
            texts = [item for item in child if item.tag == q(A, "t")]
            if child.tag == q(A, "br") and texts or len(texts) > 1 or child.tag == q(A, "r") and not texts:
                raise invalid()
            for item_index, item in enumerate(child, 1):
                item_path = (*at, f"item.{item_index}")
                if item.tag == q(A, "t"):
                    if set(item.attrib) - {q(XML, "space")} or list(item):
                        unsupported(inventory, item_path)
                    inventory.add(item_path, "text_run")
                elif item.tag in (q(A, "rPr"), q(A, "pPr")):
                    self.walk(item, item_path, hidden)
                else:
                    unsupported(inventory, item_path)
            if child.tag == q(A, "br"):
                inventory.add((*at, "text"), "text_control")
                text = "\n"
            else:
                text = texts[0].text or ""
            chunks.append(text)
            offsets.append((index, position, position + len(text)))
            position += len(text)
        inventory.value((*path, "paragraph"), "".join(chunks), fragments=tuple(offsets), hidden=hidden,
                        node=("drawing", node))

    def part(self, name: str, root_tag: str, path: Path, *, hidden: bool = False, kind: str = "layout") -> bool:
        """Walk one part; a slide hidden from the show hides everything in it. Returns that state."""
        self.package.handled_part(name)
        root = self.package.xml(name, root_tag)
        self.source = name
        hidden = hidden or (kind == "slide" and not _flag(root.get("show", "1")))
        self.walk(root, path, hidden, kind=kind)
        return hidden


def extract_pptx(blob: bytes, inventory: Inventory) -> None:
    package = Package(blob, "presentation", inventory)
    deck = Deck(package)
    main = package.main
    root = package.xml(main, q(PML, "presentation"))
    masters = package.targets(main, "slideMaster")
    layouts: dict[str, int] = {}
    for master in masters:
        for target in package.targets(master, "slideLayout"):
            layouts.setdefault(target, len(layouts) + 1)
    # Slides with their notes and comments come first, in show order; templates follow.
    lists = root.findall(q(PML, "sldIdLst"))
    if len(lists) > 1:
        raise invalid()
    slides = set()
    for number, entry in enumerate(lists[0] if lists else (), 1):
        target = package.target(main, entry.get(q(R, "id")), "slide")
        if entry.tag != q(PML, "sldId") or target is None or target in slides:
            raise invalid()
        slides.add(target)
        hidden = deck.part(target, q(PML, "sld"), (f"slide.{number}",), kind="slide")
        layout_parts = package.targets(target, "slideLayout")
        if len(layout_parts) != 1 or layout_parts[0] not in layouts:
            raise invalid()
        for notes in package.targets(target, "notesSlide"):
            deck.part(notes, q(PML, "notes"), (f"slide.{number}", "notes"), hidden=hidden, kind="notes")
        for role, namespace in (("comments", PML), ("ms-comments", MODERN)):
            for index, comments in enumerate(package.targets(target, role), 1):
                deck.part(comments, q(namespace, "cmLst"), (f"slide.{number}", f"comments.{index}"),
                          kind="comment_group")
    if not slides:
        inventory.add(("slide.1",), "slide")
    deck.part(main, q(PML, "presentation"), (*package.paths[main], "layout"))
    themes = set()

    def theme(source: str) -> None:
        for target in package.targets(source, "theme"):
            if target not in themes:
                themes.add(target)
                deck.part(target, q(A, "theme"), (*package.paths[target], "layout"))

    theme(main)
    for role, tag in (("presProps", "presentationPr"), ("viewProps", "viewPr"), ("tableStyles", "tblStyleLst"),
                      ("commentAuthors", "cmAuthorLst"), ("ms-authors", "authorLst")):
        namespace = A if role == "tableStyles" else MODERN if role == "ms-authors" else PML
        for target in package.targets(main, role):
            deck.part(target, q(namespace, tag), (*package.paths[target], "layout"))
    for index, master in enumerate(masters, 1):
        deck.part(master, q(PML, "sldMaster"), (f"slide_master.{index}",))
        theme(master)
    for target, index in layouts.items():
        deck.part(target, q(PML, "sldLayout"), (f"slide_layout.{index}",))
    for role, tag, prefix in (("notesMaster", "notesMaster", "notes_master"),
                              ("handoutMaster", "handoutMaster", "handout_master")):
        for index, target in enumerate(package.targets(main, role), 1):
            deck.part(target, q(PML, tag), (f"{prefix}.{index}",))
            theme(target)
    custom_items(package, main)
    package.finish()
