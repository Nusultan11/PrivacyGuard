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
from .document_ir import IngestionError, Issue, Path


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
T = "http://schemas.openxmlformats.org/package/2006/content-types"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
XML = "http://www.w3.org/XML/1998/namespace"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NAME = re.compile(r"[A-Za-z0-9_\[\]. -]+(?:/[A-Za-z0-9_\[\]. -]+)*")
_MAX_PARTS = 2048
_MAX_UNCOMPRESSED = 64 * 1024 * 1024
_MAX_PART = 16 * 1024 * 1024
_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
_REL_CONTENT = "application/vnd.openxmlformats-package.relationships+xml"
_MEDIA = "application/vnd.openxmlformats-officedocument."
_REL_ROLES = {
    "header": ("word", "wordprocessingml.header+xml"),
    "footer": ("word", "wordprocessingml.footer+xml"),
    "styles": ("office", None),
    "settings": ("word", "wordprocessingml.settings+xml"),
    "webSettings": ("word", "wordprocessingml.webSettings+xml"),
    "fontTable": ("word", "wordprocessingml.fontTable+xml"),
    "numbering": ("word", "wordprocessingml.numbering+xml"),
    "theme": ("office", "theme+xml"),
    "worksheet": ("excel", "spreadsheetml.worksheet+xml"),
    "sharedStrings": ("excel", "spreadsheetml.sharedStrings+xml"),
    "comments": ("excel", "spreadsheetml.comments+xml"),
    "table": ("excel", "spreadsheetml.table+xml"),
    "extended-properties": ("root", None),
}


def q(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def invalid() -> IngestionError:
    return IngestionError(Issue.FORMAT_INVALID)


def unsupported(inventory: Inventory, path: Path) -> None:
    inventory.add(path, "markup", Issue.OFFICE_MARKUP_UNSUPPORTED)


def attributes(node: Element, allowed: set[str], inventory: Inventory, path: Path) -> None:
    if set(node.attrib) - allowed - {q(MC, "Ignorable")}:
        unsupported(inventory, (*path, "attributes"))


def structural_text(node: Element, inventory: Inventory, path: Path) -> None:
    if (node.text or "").strip() or any((child.tail or "").strip() for child in node):
        unsupported(inventory, (*path, "unmapped_text"))


def _valid_name(name: str) -> bool:
    return _NAME.fullmatch(name) is not None and all(
        part not in {".", ".."} and not part.endswith((" ", ".")) for part in name.split("/")
    )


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
            if info.comment or info.extra or extra_size:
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
        self.paths = {name: (f"part.{i}",) for i, name in enumerate(self.files, 1)}
        self.family = family
        self.inventory = inventory
        self.handled: set[str] = set()
        self.auxiliary_markup: set[str] = set()
        self.relationships: dict[str, dict[str, Relationship]] = {}
        self.types = self._read_types()
        self._read_relationships()
        roots = self.targets("", "officeDocument")
        if len(roots) != 1:
            raise invalid()
        self.main = roots[0]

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
            if depth > 64 or count > 500_000 or len(node.attrib) > 128:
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
                    "core-properties" if type_uri == P + "/metadata/core-properties" else ""
                )
                if not self._allowed(role, source, target):
                    self.inventory.add(rel_path, "relationship", Issue.OFFICE_RELATIONSHIP_UNSUPPORTED)
                    continue
                self.inventory.add(rel_path, "relationship")
                relationships[ident] = Relationship(role, target)

    def _allowed(self, role: str, source: str, target: str) -> bool:
        media = self.types[target]
        if role == "officeDocument":
            stem = "wordprocessingml.document" if self.family == "word" else "spreadsheetml.sheet"
            return not source and media == _MEDIA + stem + ".main+xml"
        if role in {"core-properties", "extended-properties"}:
            return not source and media == (_CORE if role == "core-properties" else _APP)
        if role not in _REL_ROLES or not source:
            return False
        family, suffix = _REL_ROLES[role]
        if family not in (self.family, "office"):
            return False
        source_type = self.types[source]
        expected_source = (
            "wordprocessingml.document.main+xml" if self.family == "word" else
            "spreadsheetml.worksheet+xml" if role in {"comments", "table"} else "spreadsheetml.sheet.main+xml"
        )
        if source_type != _MEDIA + expected_source:
            return False
        if role == "styles":
            suffix = ("wordprocessingml" if self.family == "word" else "spreadsheetml") + ".styles+xml"
        return media == _MEDIA + suffix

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

    def finish(self) -> None:
        self.metadata()
        for name, path in self.paths.items():
            if name not in self.handled:
                self.inventory.add(path, "part", Issue.OFFICE_PART_UNSUPPORTED)
            if name in self.auxiliary_markup:
                unsupported(self.inventory, (*path, "auxiliary"))
            self.inventory.value((*path, "part_name"), name)
