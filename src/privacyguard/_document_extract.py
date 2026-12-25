"""Internal bounded extraction inventory builder."""

from .document_ir import MAX_ITEMS, MAX_VALUE, DocumentFormat, IngestionError, Issue, Path, ValueKind


class Inventory:
    def __init__(self) -> None:
        self.items: dict[Path, str] = {}
        self.done: list[Path] = []
        self.issues: list[tuple[Path, Issue]] = []
        self.records: list[tuple] = []
        self.nodes: dict[Path, object] | None = None
        self.owners: dict[int, tuple] = {}
        self.files: dict[str, bytes] = {}
        # Worker-side writer only: parts written without (previews, printer settings) and workbook calculation settings.
        self.drop: list[tuple] = []
        self.drop_attributes: list[tuple] = []
        self.calculation: tuple | None = None
        self.add(("document",), "document")

    def add(self, path: Path, kind: str, issue: Issue | None = None) -> None:
        if len(self.items) >= MAX_ITEMS or len(path) > 24:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        if path in self.items:
            raise IngestionError(Issue.FORMAT_INVALID)
        self.items[path] = kind
        if issue is None:
            self.done.append(path)
        else:
            self.issues.append((path, issue))

    def value(
        self, path: Path, text: str, kind: ValueKind = ValueKind.TEXT, *,
        lexical: str | None = None, bbox: tuple | None = None,
        source_range: tuple | None = None, fragments: tuple = (), hidden: bool = False,
        issue: Issue | None = None, node: object = None,
    ) -> None:
        if len(text) > MAX_VALUE or (lexical is not None and len(lexical) > MAX_VALUE):
            raise IngestionError(Issue.RESOURCE_LIMIT)
        self.add(path, "value", issue)
        if self.nodes is not None and node is not None:
            # The document writer edits this node. Nothing here crosses the wire.
            self.nodes[path] = node
        self.records.append((path, kind, text, lexical, bbox, source_range, fragments, hidden))

    def wire(self) -> tuple:
        return tuple(self.items.items()), self.done, self.issues, self.records


def extract_into(inventory: Inventory, blob: bytes, format: DocumentFormat, options: list) -> None:
    """Read `blob` with the extractor of its format; a worker imports only that one."""
    if format is DocumentFormat.PDF:
        from ._extract_pdf import extract_pdf

        extract_pdf(blob, inventory)
    elif format is DocumentFormat.DOCX:
        from ._extract_docx import extract_docx

        extract_docx(blob, inventory)
    elif format is DocumentFormat.XLSX:
        from ._extract_xlsx import extract_xlsx

        extract_xlsx(blob, options[2], inventory)
    elif format is DocumentFormat.PPTX:
        from ._extract_pptx import extract_pptx

        extract_pptx(blob, inventory)
    elif format is DocumentFormat.TEXT:
        from ._extract_text import extract_text

        extract_text(blob, options, inventory)
    else:
        from ._extract_csv import extract_csv

        extract_csv(blob, options, inventory)
