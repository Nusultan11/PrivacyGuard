"""Closed OPC inventory for transitional Word and Excel packages."""

import io
import posixpath
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass
from xml.etree.ElementTree import Element, TreeBuilder

from defusedxml import ElementTree

from ._document_extract import Inventory
from ._office_vocabulary import FONT_ATTRIBUTES, structural
from .document_ir import IngestionError, Issue, Path


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
T = "http://schemas.openxmlformats.org/package/2006/content-types"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
XML = "http://www.w3.org/XML/1998/namespace"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
# Microsoft Office extension namespaces (x14ac, xr, a16, p14, p188 and others) share this prefix.
OFFICE_EXTENSION = "http://schemas.microsoft.com/office/"
_NAME = re.compile(r"[A-Za-z0-9_\[\]. -]+(?:/[A-Za-z0-9_\[\]. -]+)*")
_MAX_PARTS = 4096
_MAX_UNCOMPRESSED = 256 * 1024 * 1024
_MAX_PART = 64 * 1024 * 1024
_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
_REL_CONTENT = "application/vnd.openxmlformats-package.relationships+xml"
_MEDIA = "application/vnd.openxmlformats-officedocument."
# Microsoft relationship types: http://schemas.microsoft.com/office/2011/relationships/people,
# …/office/2018/10/relationships/comments and similar; the role is "ms-" and the last name.
_MS_RELATIONSHIPS = re.compile(r"http://schemas\.microsoft\.com/office/[0-9]{4}(?:/[0-9]{2})?/relationships/([A-Za-z]{1,40})")
_PACKAGE_ROLES = {P + "/metadata/core-properties", P + "/metadata/thumbnail"}
_THUMBNAILS = {"image/jpeg", "image/png", "image/x-wmf", "image/x-emf", "image/gif", "image/bmp", "image/tiff"}
_MAIN = {
    "word": "wordprocessingml.document.main+xml",
    "excel": "spreadsheetml.sheet.main+xml",
    "presentation": "presentationml.presentation.main+xml",
}
_WORD, _BOOK, _SHEET, _DECK = (_MEDIA + _MAIN["word"], _MEDIA + _MAIN["excel"],
                               _MEDIA + "spreadsheetml.worksheet+xml", _MEDIA + _MAIN["presentation"])
_SLIDE, _LAYOUT_PART, _MASTER = (_MEDIA + "presentationml." + name + "+xml"
                                 for name in ("slide", "slideLayout", "slideMaster"))
_NOTES, _NOTES_MASTER, _HANDOUT = (_MEDIA + "presentationml." + name + "+xml"
                                   for name in ("notesSlide", "notesMaster", "handoutMaster"))
# (family, relationship role) -> (allowed source part types, target part type).
_ROLES = {
    **{("word", role): ({_WORD}, _MEDIA + "wordprocessingml." + suffix) for role, suffix in (
        ("header", "header+xml"), ("footer", "footer+xml"), ("styles", "styles+xml"),
        ("settings", "settings+xml"), ("webSettings", "webSettings+xml"),
        ("fontTable", "fontTable+xml"), ("numbering", "numbering+xml"),
    )},
    ("word", "theme"): ({_WORD}, _MEDIA + "theme+xml"),
    **{("word", role): ({_WORD}, _MEDIA + "wordprocessingml." + role + "+xml") for role in (
        "footnotes", "endnotes", "comments",
    )},
    **{("word", "ms-" + role): ({_WORD}, _MEDIA + "wordprocessingml." + role + "+xml") for role in (
        "commentsExtended", "commentsIds", "commentsExtensible", "people",
    )},
    ("word", "ms-stylesWithEffects"): ({_WORD}, "application/vnd.ms-word.stylesWithEffects+xml"),
    **{(family, "customXml"): ({main}, "application/xml") for family, main in (
        ("word", _WORD), ("excel", _BOOK), ("presentation", _DECK),
    )},
    **{(family, "customXmlProps"): ({"application/xml"}, _MEDIA + "customXmlProperties+xml")
       for family in ("word", "excel", "presentation")},
    **{("excel", role): ({_BOOK}, _MEDIA + "spreadsheetml." + suffix) for role, suffix in (
        ("worksheet", "worksheet+xml"), ("sharedStrings", "sharedStrings+xml"),
        ("styles", "styles+xml"), ("calcChain", "calcChain+xml"),
    )},
    ("excel", "theme"): ({_BOOK}, _MEDIA + "theme+xml"),
    ("excel", "comments"): ({_SHEET}, _MEDIA + "spreadsheetml.comments+xml"),
    ("excel", "table"): ({_SHEET}, _MEDIA + "spreadsheetml.table+xml"),
    ("excel", "vmlDrawing"): ({_SHEET}, _MEDIA + "vmlDrawing"),
    ("excel", "printerSettings"): ({_SHEET}, _MEDIA + "spreadsheetml.printerSettings"),
    ("word", "printerSettings"): ({_WORD}, _MEDIA + "wordprocessingml.printerSettings"),
    ("presentation", "printerSettings"): ({_DECK}, _MEDIA + "presentationml.printerSettings"),
    **{("presentation", role): ({_DECK}, _MEDIA + "presentationml." + suffix) for role, suffix in (
        ("presProps", "presProps+xml"), ("viewProps", "viewProps+xml"),
        ("tableStyles", "tableStyles+xml"), ("commentAuthors", "commentAuthors+xml"),
        ("handoutMaster", "handoutMaster+xml"),
    )},
    ("presentation", "slideMaster"): ({_DECK, _LAYOUT_PART}, _MASTER),
    ("presentation", "slide"): ({_DECK, _NOTES}, _SLIDE),
    ("presentation", "notesMaster"): ({_DECK, _NOTES}, _NOTES_MASTER),
    ("presentation", "slideLayout"): ({_SLIDE, _MASTER}, _LAYOUT_PART),
    ("presentation", "notesSlide"): ({_SLIDE}, _NOTES),
    ("presentation", "theme"): ({_DECK, _MASTER, _NOTES_MASTER, _HANDOUT}, _MEDIA + "theme+xml"),
    ("presentation", "comments"): ({_SLIDE}, _MEDIA + "presentationml.comments+xml"),
    ("presentation", "ms-comments"): ({_SLIDE}, "application/vnd.ms-powerpoint.comments+xml"),
    ("presentation", "ms-authors"): ({_DECK}, "application/vnd.ms-powerpoint.authors+xml"),
}


def q(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def invalid() -> IngestionError:
    return IngestionError(Issue.FORMAT_INVALID)


def unsupported(inventory: Inventory, path: Path) -> None:
    inventory.add(path, "markup", Issue.OFFICE_MARKUP_UNSUPPORTED)


def office_extension(name: str) -> bool:
    return name.startswith("{" + OFFICE_EXTENSION)


# (element, attribute) pairs whose value is free text in the schema (style, font and theme names, list
# labels): a finding in one is written like text, so the original format stays available.
TEXT_ATTRIBUTES = frozenset({
    ("comment", "author"), ("comment", "initials"), ("person", "author"), ("presenceInfo", "userId"),
    ("presenceInfo", "providerId"), ("tblCaption", "val"), ("tblDescription", "val"),
    # A style id and every reference to it hold the same text, so they receive the same label.
    ("style", "styleId"), *((tag, "val") for tag in ("pStyle", "rStyle", "tblStyle", "basedOn", "next", "link",
                                                     "numStyleLink", "styleLink")),
    ("name", "val"), ("aliases", "val"), ("font", "name"), ("altName", "val"), ("lvlText", "val"),
    ("rFont", "val"), ("mathFont", "val"),
    *((tag, "typeface") for tag in ("latin", "ea", "cs", "sym", "font", "buFont")),
    *((tag, "name") for tag in ("theme", "fontScheme", "clrScheme", "fmtScheme", "cellStyle")),
    *(("rFonts", name) for name in FONT_ATTRIBUTES),
})


def markup_value(inventory: Inventory, path: Path, value: str, *, lexical: str | None = None,
                 hidden: bool = False, element: str = "", attribute: str | None = None,
                 node: object = None) -> None:
    """Record a markup attribute or text: closed values structurally, the rest as scanned text."""
    if structural(element, attribute if attribute is not None else lexical or "", value):
        inventory.add(path, "layout")
    else:
        inventory.value(path, value, lexical=lexical, hidden=hidden, node=node)


def attribute_value(inventory: Inventory, path: Path, node: Element, name: str, *, hidden: bool = False) -> None:
    """One attribute of a markup element; free-text attributes can be written."""
    writable = (local(node.tag), local(name)) in TEXT_ATTRIBUTES
    markup_value(inventory, path, node.get(name), lexical=f"{node.tag}@{name}" if writable else name,
                 hidden=hidden, element=node.tag, attribute=name,
                 node=("attribute", node, name) if writable else None)


def attributes(node: Element, allowed: set[str], inventory: Inventory, path: Path, *, hidden: bool = False) -> None:
    """Office extension attributes (revision ids, layout hints) are read as text values, never interpreted."""
    extra = set(node.attrib) - allowed - {q(MC, "Ignorable")}
    if any(not office_extension(name) for name in extra):
        unsupported(inventory, (*path, "attributes"))
        return
    for index, name in enumerate(sorted(extra), 1):
        attribute_value(inventory, (*path, f"attribute.{index}"), node, name, hidden=hidden)


ABSOLUTE_PATH = "{http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac}absPath"


def extension(node: Element, path: Path, inventory: Inventory, main: str, *, hidden: bool = False,
              depth: int = 0) -> None:
    """Inventory extension markup (extLst, mc:AlternateContent) without interpreting it.

    Every attribute and text becomes a scanned value that is not writable; a reference to
    another part, a foreign namespace, or deep nesting makes coverage partial.
    """
    tag = local(node.tag)
    if depth > 12 or len(path) > 22 or not (
            office_extension(node.tag) or node.tag.startswith("{" + MC + "}")
            or node.tag in (q(main, "extLst"), q(main, "ext"))):
        unsupported(inventory, path)
        return
    inventory.add(path, "layout")
    for index, (name, value) in enumerate(sorted(node.attrib.items()), 1):
        at = (*path, f"attribute.{index}")
        if name.startswith("{" + R + "}"):
            inventory.add(at, "markup", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
        elif node.tag == ABSOLUTE_PATH and name == "url":
            # The folder the file was saved from (it may name the Windows account); cleared on write.
            inventory.value(at, value, lexical=f"{node.tag}@url", hidden=hidden, node=("attribute", node, name))
        else:
            attribute_value(inventory, at, node, name, hidden=hidden)
    if (node.text or "").strip():
        markup_value(inventory, (*path, "text"), node.text, lexical=tag, hidden=hidden, element=node.tag)
    for index, child in enumerate(node, 1):
        extension(child, (*path, f"item.{index}"), inventory, main, hidden=hidden, depth=depth + 1)
        if (child.tail or "").strip():
            inventory.value((*path, f"tail.{index}"), child.tail, hidden=hidden)


def structural_text(node: Element, inventory: Inventory, path: Path) -> None:
    if (node.text or "").strip() or any((child.tail or "").strip() for child in node):
        unsupported(inventory, (*path, "unmapped_text"))


def _valid_name(name: str) -> bool:
    return _NAME.fullmatch(name) is not None and all(
        part not in {".", ".."} and not part.endswith((" ", ".")) for part in name.split("/")
    )


def _allowed_extra(extra: bytes) -> bool:
    """Accept only benign standard ZIP extra headers: MS Office growth-hint padding (0xA220),
    Extended Timestamp (0x5455), and Info-ZIP Unix UID/GID (0x7875)."""
    position = 0
    while position < len(extra):
        if len(extra) - position < 4:
            return False
        ident, size = struct.unpack_from("<HH", extra, position)
        data = extra[position + 4:position + 4 + size]
        if len(data) != size:
            return False
        if ident == 0xA220:
            if size < 4 or data[:2] != b"\x28\xa0" or data[4:].strip(b"\0"):
                return False
        elif ident not in (0x5455, 0x7875):
            return False
        position += 4 + size
    return True


def _contents(blob: bytes) -> dict[str, bytes]:
    if blob.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise IngestionError(Issue.OFFICE_ENCRYPTED_OR_LEGACY)
    if not blob.startswith(b"PK\x03\x04"):
        raise invalid()
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        infos = archive.infolist()
        if len(infos) > _MAX_PARTS or sum(i.file_size for i in infos) > _MAX_UNCOMPRESSED:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        files: dict[str, bytes] = {}
        casefolded = set()
        boundary = archive.start_dir
        for info in sorted(infos, key=lambda item: item.header_offset, reverse=True):
            name = info.orig_filename.removesuffix("/")
            if (
                not _valid_name(name) or name.casefold() in casefolded
                or info.flag_bits & ~0x80E
                or info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                or (info.external_attr >> 16) & 0o170000 not in (0, 0o040000, 0o100000)
            ):
                raise invalid()
            if info.file_size > _MAX_PART or info.file_size > 500 * max(1, info.compress_size):
                raise IngestionError(Issue.RESOURCE_LIMIT)
            casefolded.add(name.casefold())
            offset = info.header_offset
            if offset < 0 or blob[offset:offset + 4] != b"PK\x03\x04" or offset + 30 > boundary:
                raise invalid()
            flags, compression = struct.unpack_from("<HH", blob, offset + 6)
            name_size, extra_size = struct.unpack_from("<HH", blob, offset + 26)
            end = offset + 30 + name_size + extra_size + info.compress_size
            if flags != info.flag_bits or compression != info.compress_type or end > boundary:
                raise invalid()
            expected = struct.pack("<III", info.CRC, info.compress_size, info.file_size)
            if blob[end:boundary] not in (
                (b"PK\x07\x08" + expected, expected) if flags & 8 else (b"",)
            ):
                raise invalid()
            if not flags & 8 and blob[offset + 14:offset + 26] != expected:
                raise invalid()
            boundary = offset
            if info.comment or not _allowed_extra(info.extra) or not _allowed_extra(blob[offset + 30 + name_size:offset + 30 + name_size + extra_size]):
                raise invalid()
            body = blob[end - info.compress_size:end]
            if info.compress_type == zipfile.ZIP_DEFLATED:
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
                expanded = decoder.decompress(body, info.file_size + 1)
                if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                    raise invalid()
                body = expanded
            if len(body) != info.file_size or zlib.crc32(body) != info.CRC:
                raise invalid()
            # Opening also checks the local filename against the central directory.
            with archive.open(info):
                pass
            if info.is_dir():
                if body:
                    raise invalid()
            else:
                files[name] = body
        # EOCD must be the ordinary, single-disk, non-ZIP64 record with no overlay.
        eocd = len(blob) - 22 - len(archive.comment)
        if (
            boundary != 0 or eocd < archive.start_dir or archive.comment
            or blob[eocd:eocd + 4] != b"PK\x05\x06"
        ):
            raise invalid()
        disk, directory_disk, disk_items, items, size, offset, comment = struct.unpack_from(
            "<HHHHIIH", blob, eocd + 4,
        )
        if (disk, directory_disk, disk_items, items, size, offset, comment) != (
            0, 0, len(infos), len(infos), eocd - archive.start_dir, archive.start_dir, 0,
        ):
            raise invalid()
        return dict(reversed(tuple(files.items())))


@dataclass(frozen=True)
class Relationship:
    role: str
    target: str


class _MarkupBuilder(TreeBuilder):
    auxiliary_markup = False

    def comment(self, text: str) -> None:
        self.auxiliary_markup = True

    def pi(self, target: str, text: str | None = None) -> None:
        self.auxiliary_markup = True


class Package:
    def __init__(self, blob: bytes, family: str, inventory: Inventory) -> None:
        self.files = _contents(blob)
        if inventory.nodes is not None:
            inventory.files = self.files
        # Preview pictures are numbered apart, so the parts after them keep their paths once they are dropped.
        previews = self._previews()
        self.paths = {name: (f"part.{i}",) for i, name in enumerate(
            (name for name in self.files if name not in previews), 1)}
        self.paths.update((name, (f"thumbnail.{i}",)) for i, name in enumerate(sorted(previews), 1))
        self.family = family
        self.inventory = inventory
        self.handled: set[str] = set()
        self.auxiliary_markup: set[str] = set()
        self.vml: set[str] = set()
        self.relationships: dict[str, dict[str, Relationship]] = {}
        self.relationship_nodes: dict[tuple[str, str], Element] = {}
        self.overrides: dict[str, Element] = {}
        self.types = self._read_types()
        self._read_relationships()
        roots = self.targets("", "officeDocument")
        if len(roots) != 1:
            raise invalid()
        self.main = roots[0]

    def _previews(self) -> set[str]:
        """Parts never released: preview pictures and printer settings (binary printer data). They are
        numbered apart, so the parts after them keep their paths once they are dropped. The full
        relationship check follows."""
        dropped = set()
        for name, data in self.files.items():
            parent, file = posixpath.split(name)
            if name == "_rels/.rels":
                source, role = "", P + "/metadata/thumbnail"
            elif posixpath.basename(parent) == "_rels" and file.endswith(".rels"):
                source, role = posixpath.join(posixpath.dirname(parent), file[:-5]), R + "/printerSettings"
            else:
                continue
            try:
                root = ElementTree.fromstring(data, forbid_dtd=True)
            except ElementTree.ParseError:
                raise invalid() from None
            for child in root:
                target = child.get("Target", "")
                if child.get("Type") != role or child.get("TargetMode", "Internal") != "Internal":
                    continue
                dropped.add(posixpath.normpath(
                    target[1:] if target.startswith("/") else posixpath.join(posixpath.dirname(source), target)))
        return dropped & self.files.keys()

    def xml(self, name: str, expected: str | None = None) -> Element:
        if name not in self.files:
            raise invalid()
        builder = _MarkupBuilder()
        parser = ElementTree.DefusedXMLParser(target=builder, forbid_dtd=True)
        parser.feed(self.files[name])
        root = parser.close()
        if builder.auxiliary_markup:
            self.auxiliary_markup.add(name)
        if expected is not None and root.tag != expected:
            raise invalid()
        if self.inventory.nodes is not None:
            for order, element in enumerate(root.iter()):
                self.inventory.owners[id(element)] = (name, order, element)
        nodes = [(root, 0)]
        count = 0
        while nodes:
            node, depth = nodes.pop()
            count += 1
            if depth > 64 or count > 2_000_000 or len(node.attrib) > 128:
                raise IngestionError(Issue.RESOURCE_LIMIT)
            nodes.extend((child, depth + 1) for child in node)
        return root

    def handled_part(self, name: str) -> Path:
        path = self.paths[name]
        if name not in self.handled:
            self.inventory.add(path, "part")
            self.handled.add(name)
        return path

    def _read_types(self) -> dict[str, str]:
        name = "[Content_Types].xml"
        root = self.xml(name, q(T, "Types"))
        path = self.handled_part(name)
        if root.attrib or (root.text or "").strip():
            raise invalid()
        defaults, overrides = {}, {}
        for index, child in enumerate(root, 1):
            content_type = child.get("ContentType")
            if not content_type or len(content_type) > 200 or list(child) or (child.text or "").strip() or (child.tail or "").strip():
                raise invalid()
            if child.tag == q(T, "Default") and set(child.attrib) == {"Extension", "ContentType"}:
                extension = child.get("Extension").lower()
                if extension in defaults or not re.fullmatch("[a-z0-9]{1,24}", extension):
                    raise invalid()
                defaults[extension] = content_type
            elif child.tag == q(T, "Override") and set(child.attrib) == {"PartName", "ContentType"}:
                part = child.get("PartName")
                if not part.startswith("/") or part[1:] not in self.files or part[1:] in overrides:
                    raise invalid()
                overrides[part[1:]] = content_type
                self.overrides[part[1:]] = child
            else:
                unsupported(self.inventory, (*path, f"item.{index}"))
        types = {
            part: overrides.get(part, defaults.get(part.rsplit(".", 1)[-1].lower(), ""))
            for part in self.files if part != name
        }
        if not all(types.values()):
            raise invalid()
        return types

    def _read_relationships(self) -> None:
        for name, media in self.types.items():
            if not (name.endswith(".rels") or media == _REL_CONTENT):
                continue
            if media != _REL_CONTENT:
                raise invalid()
            parent, file = posixpath.split(name)
            if name == "_rels/.rels":
                source = ""
            elif posixpath.basename(parent) == "_rels" and file.endswith(".rels"):
                source = posixpath.join(posixpath.dirname(parent), file[:-5])
                if source not in self.files or source.endswith(".rels"):
                    raise invalid()
            else:
                raise invalid()
            root = self.xml(name, q(P, "Relationships"))
            if source in self.relationships or root.attrib or (root.text or "").strip():
                raise invalid()
            relationships = self.relationships[source] = {}
            ids = set()
            path = self.handled_part(name)
            for index, child in enumerate(root, 1):
                if (
                    child.tag != q(P, "Relationship") or list(child)
                    or (child.text or "").strip() or (child.tail or "").strip()
                    or set(child.attrib) - {"Id", "Type", "Target", "TargetMode"}
                ):
                    raise invalid()
                ident, type_uri, raw = (child.get(key) for key in ("Id", "Type", "Target"))
                if not ident or not type_uri or not raw or ident in ids:
                    raise invalid()
                ids.add(ident)
                rel_path = (*path, f"relationship.{index}")
                mode = child.get("TargetMode", "Internal")
                if mode == "External" and type_uri == R + "/hyperlink" and self.family == "word" and source:
                    # A link address of a Word part (https://…, mailto:…): a scanned value, written like
                    # text, so an address found in the linked text never stays in the target.
                    self.inventory.value(rel_path, raw, lexical=f"{child.tag}@Target",
                                         node=("attribute", child, "Target"))
                    relationships[ident] = Relationship("hyperlink", "")
                    continue
                if mode == "External":
                    self.inventory.add(rel_path, "relationship", Issue.OFFICE_EXTERNAL_RELATIONSHIP)
                    continue
                if mode != "Internal" or any(c in raw for c in "\\:?%#"):
                    raise invalid()
                target = posixpath.normpath(
                    raw[1:] if raw.startswith("/") else posixpath.join(posixpath.dirname(source), raw)
                )
                if not _valid_name(target) or target not in self.types or target.endswith(".rels"):
                    raise invalid()
                role = (
                    type_uri.removeprefix(R + "/") if type_uri.startswith(R + "/") else
                    "ms-" + microsoft[1] if (microsoft := _MS_RELATIONSHIPS.fullmatch(type_uri)) else
                    type_uri.removeprefix(P + "/metadata/") if type_uri in _PACKAGE_ROLES else ""
                )
                if not self._allowed(role, source, target):
                    self.inventory.add(rel_path, "relationship", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
                    continue
                self.inventory.add(rel_path, "relationship")
                relationships[ident] = Relationship(role, target)
                self.relationship_nodes[(source, target)] = child

    def _allowed(self, role: str, source: str, target: str) -> bool:
        media = self.types[target]
        if role == "officeDocument":
            return not source and media == _MEDIA + _MAIN[self.family]
        if role in {"core-properties", "extended-properties"}:
            return not source and media == (_CORE if role == "core-properties" else _APP)
        if role == "thumbnail":
            return not source and media in _THUMBNAILS
        sources, expected = _ROLES.get((self.family, role), ((), None))
        return bool(source) and self.types[source] in sources and media == expected

    def targets(self, source: str, role: str) -> list[str]:
        targets = [rel.target for rel in self.relationships.get(source, {}).values() if rel.role == role]
        if len(set(targets)) != len(targets):
            raise invalid()
        return targets

    def target(self, source: str, ident: str | None, role: str) -> str | None:
        rel = self.relationships.get(source, {}).get(ident)
        return rel.target if rel and rel.role == role else None

    def metadata(self) -> None:
        for role, root_tag in (
            ("core-properties", q(P.rsplit("/", 1)[0] + "/metadata/core-properties", "coreProperties")),
            ("extended-properties", q(R.rsplit("/", 1)[0] + "/extended-properties", "Properties")),
        ):
            for name in self.targets("", role):
                path = self.handled_part(name)
                root = self.xml(name, root_tag)
                for index, node in enumerate(root.iter(), 1):
                    at = (*path, f"metadata.{index}")
                    if node.text is not None and (not len(node) or node.text.strip()):
                        self.inventory.value(at, node.text, lexical=node.tag,
                                             node=("text", node) if not len(node) else None)
                    for attr_index, (key, value) in enumerate(sorted(node.attrib.items()), 1):
                        self.inventory.value((*at, f"attribute.{attr_index}"), value, lexical=key)
                    if node.tail is not None and node.tail.strip():
                        self.inventory.value((*at, "tail"), node.tail)

    def thumbnails(self) -> None:
        """A preview picture or printer settings are never verified: the protected copy is written without
        them (verified by Core)."""
        for source, role in [("", "thumbnail"), *((name, "printerSettings") for name in self.relationships)]:
            for name in self.targets(source, role):
                if name in self.handled:
                    raise invalid()
                self.inventory.add(self.paths[name], "thumbnail")
                self.handled.add(name)
                if self.inventory.nodes is not None:
                    self.inventory.drop.append(
                        (name, self.relationship_nodes[(source, name)], self.overrides.get(name)))

    def printer_reference(self, source: str, node: Element, name: str, path: Path) -> bool:
        """`r:id` of a page setup that names the printer settings dropped from the protected copy."""
        if name != q(R, "id") or not self.target(source, node.get(name), "printerSettings"):
            return False
        self.inventory.add(path, "relationship")
        if self.inventory.nodes is not None:
            self.inventory.drop_attributes.append((node, name))
        return True

    def finish(self) -> None:
        self.metadata()
        self.thumbnails()
        for name, path in self.paths.items():
            if name not in self.handled:
                self.inventory.add(path, "part", Issue.OFFICE_PART_UNSUPPORTED)
            if name in self.auxiliary_markup:
                unsupported(self.inventory, (*path, "auxiliary"))
            if path[0].startswith("part."):
                self.inventory.value((*path, "part_name"), name)
