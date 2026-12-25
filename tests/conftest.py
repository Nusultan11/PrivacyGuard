"""Shared test fixtures: reproducible synthetic document bytes (no external sources), an in-process
document worker for logic tests and the local window server."""

import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf
import pytest

from privacyguard import ingestion
from privacyguard._parser_worker import extract
from privacyguard._write_document import write_document as worker_write
from privacyguard.document_ir import DocumentFormat, IngestionError, decode_ir
from privacyguard.protection import Workspace, detect_format


@pytest.fixture(scope="session")
def sandbox():
    from privacyguard._sandbox import ParserSandbox, _docker

    image = os.environ.get("PRIVACYGUARD_TEST_IMAGE")
    if not image:
        pytest.skip("PRIVACYGUARD_TEST_IMAGE is required for real sandbox tests")
    sandbox = ParserSandbox(image)
    if os.name == "nt":
        # Desktop can answer image inspect from cache while WSL is asleep.
        # Require a live daemon before exercising the unchanged worker deadlines.
        command, env = _docker()
        subprocess.run([*command, "system", "df", "--format", "{{.Type}}"], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=25, check=True)
    return sandbox


def pytest_addoption(parser):
    parser.addoption("--require-no-skips", action="store_true", help="Fail if any selected test is skipped")


def pytest_sessionfinish(session, exitstatus):
    if exitstatus == pytest.ExitCode.OK and session.config.getoption("--require-no-skips"):
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is None or terminal.stats.get("skipped"):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
T = "http://schemas.openxmlformats.org/package/2006/content-types"
MEDIA = "application/vnd.openxmlformats-officedocument."
PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def relationships(*entries):
    body = "".join(
        f'<Relationship Id="{ident}" Type="{role if role.startswith("http") else R + "/" + role}" Target="{target}"{mode}/>'
        for ident, role, target, mode in entries
    )
    return f'<Relationships xmlns="{P}">{body}</Relationships>'


def make_package(parts, types, main, extra_rel="", root=()):
    core = "docProps/core.xml"
    types = {**types, core: "application/vnd.openxmlformats-package.core-properties+xml"}
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{mime if mime.startswith(("application/", "image/")) else MEDIA + mime}"/>'
        for name, mime in types.items()
    )
    config = f'<Types xmlns="{T}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>'
    data = {
        "[Content_Types].xml": config,
        "_rels/.rels": relationships(
            ("rId1", "officeDocument", main, extra_rel),
            ("rId2", f"{P}/metadata/core-properties", core, ""),
            *root,
        ),
        core: '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Fictional author</dc:creator></cp:coreProperties>',
        **parts,
    }
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for name, body in data.items():
            archive.writestr(name, body)
    return stream.getvalue()


@pytest.fixture
def word_bytes():
    def fixture(*, extra="", unknown=None, external=False, text=""):
        main = "word/document.xml"
        parts = {
            main: f'<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>'
                  '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
                  '<w:r><w:t xml:space="preserve">🙂 contact@</w:t></w:r>'
                  '<w:r><w:t>example.test</w:t></w:r></w:p>'
                  '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Әлия</w:t><w:tab/>'
                  '<w:t>e&#x301;</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                  f'{extra}{text}<w:sectPr><w:headerReference w:type="default" r:id="rId2"/>'
                  '<w:footerReference w:type="default" r:id="rId3"/></w:sectPr></w:body></w:document>',
            "word/header1.xml": f'<w:hdr xmlns:w="{W}"><w:p><w:r><w:t>Header example</w:t></w:r></w:p></w:hdr>',
            "word/footer1.xml": f'<w:ftr xmlns:w="{W}"><w:p><w:r><w:t>Footer example</w:t></w:r></w:p></w:ftr>',
            "word/_rels/document.xml.rels": relationships(
                ("rId2", "header", "header1.xml", ""),
                ("rId3", "footer", "footer1.xml", ""),
                # A linked picture outside the file; a link address (hyperlink) is read since 1.20.
                *([("rId4", "image", "https://example.test/picture.png", ' TargetMode="External"')] if external else []),
            ),
        }
        if unknown:
            parts.update(unknown)
        return make_package(parts, {
            main: "wordprocessingml.document.main+xml", "word/header1.xml": "wordprocessingml.header+xml",
            "word/footer1.xml": "wordprocessingml.footer+xml",
        }, main)
    return fixture


@pytest.fixture
def xlsx_bytes():
    def fixture(*, cell="", extra="", hidden=True, notes=False, defined="", default_hidden=False):
        main = "xl/workbook.xml"
        first = "xl/worksheets/sheet1.xml"
        second = "xl/worksheets/sheet2.xml"
        shared = "xl/sharedStrings.xml"
        state = "veryHidden" if hidden else "visible"
        default_format = '<sheetFormatPr zeroHeight="1"/>' if default_hidden else ""
        parts = {
            main: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
                  '<sheet name="Summary" sheetId="1" r:id="rId1"/>'
                  f'<sheet name="Private" sheetId="2" state="{state}" r:id="rId2"/>'
                  f'</sheets><definedNames>{defined}</definedNames></workbook>',
            "xl/_rels/workbook.xml.rels": relationships(
                ("rId1", "worksheet", "worksheets/sheet1.xml", ""),
                ("rId2", "worksheet", "worksheets/sheet2.xml", ""),
                ("rId3", "sharedStrings", "sharedStrings.xml", ""),
            ),
            shared: f'<sst xmlns="{S}" uniqueCount="1"><si><r><t xml:space="preserve">contact@</t></r>'
                    '<r><t>example.test</t></r></si></sst>',
            first: f'<worksheet xmlns="{S}">{default_format}<cols><col min="2" max="2" hidden="1"/></cols>'
                   '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Amount</t></is></c></row>'
                   '<row r="2" hidden="true"><c r="A2"><v>12345678901234567890.1200</v></c>'
                   '<c r="B2" t="b"><v>1</v></c><c r="C2"/><c r="D2" t="d"><v>2026-11-19</v></c>'
                   '<c r="E2" t="s"><v>0</v></c><c r="F2" t="e"><v>#N/A</v></c>'
                   '<c r="G2" t="inlineStr"><is><t>_xD83D__xDE42_ _x005F_x000A_</t></is></c>'
                   f'{cell}</row><row r="3"><c r="B3"><v>-0.00</v></c></row></sheetData>'
                   f'<headerFooter><oddHeader>&amp;CPrinted title</oddHeader></headerFooter>{extra}</worksheet>',
            second: f'<worksheet xmlns="{S}"><sheetData><row><c t="inlineStr">'
                    '<is><t>Hidden example</t></is></c></row></sheetData></worksheet>',
        }
        types = {
            main: "spreadsheetml.sheet.main+xml", first: "spreadsheetml.worksheet+xml",
            second: "spreadsheetml.worksheet+xml", shared: "spreadsheetml.sharedStrings+xml",
        }
        if notes:
            name = "xl/comments/comment1.xml"
            types[name] = "spreadsheetml.comments+xml"
            parts[name] = f'<comments xmlns="{S}"><authors><author>Example</author></authors><commentList>' \
                          '<comment ref="B2" authorId="0"><text><t>note@example.test</t></text></comment>' \
                          '</commentList></comments>'
            parts["xl/worksheets/_rels/sheet1.xml.rels"] = relationships(
                ("rId4", "comments", "../comments/comment1.xml", ""),
            )
        return make_package(parts, types, main)
    return fixture


@pytest.fixture
def pdf_bytes():
    def fixture(*, mode="text"):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            if mode != "scan":
                page.insert_text((72, 80), "Contact: contact@example.test")
            if mode in ("scan", "mixed"):
                pixmap = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 2, 2), False)
                pixmap.clear_with(255)
                page.insert_image(pymupdf.Rect(60, 100, 100, 140), pixmap=pixmap)
            if mode == "attachment":
                pdf.embfile_add("fictional.txt", b"synthetic")
            if mode == "form":
                widget = pymupdf.Widget()
                widget.field_name = "fictional widget"
                widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
                widget.rect = pymupdf.Rect(60, 100, 160, 140)
                page.add_widget(widget)
            if mode == "invisible":
                page.insert_text((72, 120), "hidden@example.test", render_mode=3)
            if mode == "vector":
                page.draw_circle((110, 120), 20)
            if mode == "graphics":
                page.draw_rect(pymupdf.Rect(60, 100, 160, 140), color=(0, 0, 0), fill=(0.9, 0.9, 1), fill_opacity=0.8)
                page.draw_line((60, 90), (300, 90))
            if mode == "diagonal":
                page.draw_line((60, 90), (300, 140))
            if mode == "concealed":
                page.draw_rect(pymupdf.Rect(60, 60, 400, 90), color=None, fill=(0, 0, 0))
            if mode == "password":
                return pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="example", owner_pw="owner")
            return pdf.tobytes()
    return fixture


def pptx_shape(ident, *paragraphs, name="TextBox", extra=""):
    body = "".join(f"<a:p>{paragraph}</a:p>" for paragraph in paragraphs)
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{ident}" name="{name}"{extra}/><p:cNvSpPr txBox="1"/><p:nvPr/>'
            f'</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>{body}</p:txBody></p:sp>')


def pptx_tree(*shapes):
    return ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr/>{"".join(shapes)}</p:spTree></p:cSld>')


def make_pptx(*, slide="", extra_parts=None, extra_types=None, slide_rels=(), root=(), hidden=True):
    ns = f'xmlns:p="{PML}" xmlns:a="{A}" xmlns:r="{R}"'
    main = "ppt/presentation.xml"
    run = "<a:r><a:rPr lang=\"ru-RU\"/><a:t>{}</a:t></a:r>".format
    table = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Table"/><p:cNvGraphicFramePr/><p:nvPr/>'
             '</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/'
             'drawingml/2006/table"><a:tbl><a:tblGrid><a:gridCol w="10"/></a:tblGrid><a:tr h="10"><a:tc><a:txBody>'
             f'<a:bodyPr/><a:p>{run("Cell example")}</a:p></a:txBody><a:tcPr/></a:tc></a:tr></a:tbl></a:graphicData>'
             '</a:graphic></p:graphicFrame>')
    slides = [("slide1", pptx_tree(
        pptx_shape(2, run("Contact: contact@") + run("example.test") + '<a:endParaRPr lang="en-US"/>',
                   run("Line one") + "<a:br><a:rPr/></a:br>" + run("line two"),
                   name="Title 1", extra=' descr="Fictional description"'),
        table, slide) + '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>', "")]
    if hidden:
        slides.append(("slide2", pptx_tree(pptx_shape(2, run("Hidden example"))), ' show="0"'))
    parts = {
        main: f'<p:presentation {ns} saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" '
              f'r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
              + "".join(f'<p:sldId id="{256 + i}" r:id="rId{2 + i}"/>' for i in range(len(slides)))
              + '</p:sldIdLst><p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
              '</p:presentation>',
        "ppt/_rels/presentation.xml.rels": relationships(
            ("rId1", "slideMaster", "slideMasters/slideMaster1.xml", ""),
            *((f"rId{2 + i}", "slide", f"slides/{name}.xml", "") for i, (name, _, _) in enumerate(slides)),
            ("rId9", "commentAuthors", "commentAuthors.xml", ""),
        ),
        "ppt/slideMasters/slideMaster1.xml": f'<p:sldMaster {ns}>'
            + pptx_tree(pptx_shape(2, run("Master footer"))) + '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" '
            'r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>',
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": relationships(
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml", "")),
        "ppt/slideLayouts/slideLayout1.xml": f'<p:sldLayout {ns}>{pptx_tree()}</p:sldLayout>',
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": relationships(
            ("rId1", "slideMaster", "../slideMasters/slideMaster1.xml", "")),
        "ppt/notesSlides/notesSlide1.xml": f'<p:notes {ns}>'
            + pptx_tree(pptx_shape(2, run("Note: note@example.test"))) + '</p:notes>',
        "ppt/notesSlides/_rels/notesSlide1.xml.rels": relationships(("rId1", "slide", "../slides/slide1.xml", "")),
        "ppt/comments/comment1.xml": f'<p:cmLst {ns}><p:cm authorId="0" dt="2026-01-01T00:00:00.000" idx="1">'
            '<p:pos x="10" y="10"/><p:text>Comment comment@example.test</p:text></p:cm></p:cmLst>',
        "ppt/commentAuthors.xml": f'<p:cmAuthorLst {ns}><p:cmAuthor id="0" name="Fictional Reviewer" initials="FR" '
            'lastIdx="1" clrIdx="0"/></p:cmAuthorLst>',
    }
    types = {
        main: "presentationml.presentation.main+xml",
        "ppt/slideMasters/slideMaster1.xml": "presentationml.slideMaster+xml",
        "ppt/slideLayouts/slideLayout1.xml": "presentationml.slideLayout+xml",
        "ppt/notesSlides/notesSlide1.xml": "presentationml.notesSlide+xml",
        "ppt/comments/comment1.xml": "presentationml.comments+xml",
        "ppt/commentAuthors.xml": "presentationml.commentAuthors+xml",
    }
    for index, (name, body, show) in enumerate(slides):
        parts[f"ppt/slides/{name}.xml"] = f'<p:sld {ns}{show}>{body}</p:sld>'
        types[f"ppt/slides/{name}.xml"] = "presentationml.slide+xml"
        rels = [("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml", "")]
        if index == 0:
            rels += [("rId2", "notesSlide", "../notesSlides/notesSlide1.xml", ""),
                     ("rId3", "comments", "../comments/comment1.xml", ""), *slide_rels]
        parts[f"ppt/slides/_rels/{name}.xml.rels"] = relationships(*rels)
    parts.update(extra_parts or {})
    types.update(extra_types or {})
    return make_package(parts, types, main, root=root)


@pytest.fixture
def pptx_bytes():
    return make_pptx


# Product scenarios: an in-process worker, memory keys and the local window API ----------------

class MemoryKeys:
    def __init__(self):
        self.values = {}

    def create(self, vault_id, version):
        return self.values.setdefault((vault_id, version), os.urandom(32))

    def load(self, vault_id, version):
        return self.values[vault_id, version]


SEALER = (lambda data: b"sealed:" + data, lambda data: data.removeprefix(b"sealed:"))
# Labels of a reversible protection carry the record's marker, [ИМЯ-1#3f2a19b027a1b8d2] (PG-QA-06).
MARKER = re.compile(r"#[0-9a-f]{16}(?=\])")


def unmarked(text):
    return MARKER.sub("", text) if isinstance(text, str) else {key: unmarked(value) for key, value in text.items()}


def marker(text: str) -> str:
    return MARKER.search(text)[0]


TEXT = ("Менеджер: Айгерим Сапарова\nТелефон: +7 701 555 01 19\nE-mail: aigerim.saparova@example.kz\n"
        "IBAN: KZ86125KZT5004100100\nКарта 4111 1111 1111 1111")


def inprocess_parse(_sandbox, header: bytes, blob: bytes) -> bytes:
    """The worker protocol without process isolation, for logic tests only."""
    request = json.loads(header)
    try:
        if request[0] == "write":
            _, raw_format, _, options, edits_length = request
            document = worker_write(blob[edits_length:], DocumentFormat(raw_format), options,
                                    json.loads(blob[:edits_length]))
            return json.dumps(["ok", len(document)]).encode() + b"\n" + document
        raw_format, _, options = request
        return json.dumps(["ok", extract(blob, DocumentFormat(raw_format), options)], ensure_ascii=False).encode()
    except IngestionError as error:
        return json.dumps(["error", error.code]).encode()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    return Workspace(tmp_path, object(), key_store=MemoryKeys(), sealer=SEALER)


def values(workspace, blob, name):
    document = ingestion.ingest_document(blob, detect_format(name, blob), sandbox=object())
    return {element.locator.path: element.segment.text for element in document.elements}


def local(blob, format, *, encoding=None, delimiter=None, header=False):
    """Exercise parser semantics using only trusted, synthetic test bytes."""
    format = DocumentFormat(format)
    wire = json.loads(json.dumps(extract(blob, format, [encoding, delimiter, header])))
    return decode_ir(wire, "fictional-doc", 2, format)


def elements_by_path(ir):
    return {element.locator.path: element for element in ir.elements}


@contextmanager
def serve(state):
    """Run the window server for `state` on a free loopback port; yield its base URL."""
    from privacyguard.app.server import make_server

    httpd = make_server(state)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        state.executor.shutdown(wait=True)


@pytest.fixture
def server(workspace):
    from privacyguard.app.server import AppState

    state = AppState(workspace, "test")
    with serve(state) as base:
        yield base, state


_DIRECT_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(base, method, path, body=None, token=None, headers=None):
    request = urllib.request.Request(base + path, method=method, data=body, headers=headers or {})
    if token:
        request.add_header("X-PrivacyGuard-Token", token)
    try:
        with _DIRECT_HTTP.open(request, timeout=20) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def wait(base, token, job):
    for _ in range(200):
        status, _, body = call(base, "GET", f"/api/jobs/{job}", token=token)
        data = json.loads(body)
        if data["state"] != "running":
            return data
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def text_document(document_id: str, *paragraphs: str):
    """A text document of fully covered paragraphs `s1`, `s2`, …, without a parser."""
    from privacyguard.document_ir import (
        CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
    )
    from privacyguard.segments import Segment

    paths = [("body", f"paragraph.{index}") for index in range(1, len(paragraphs) + 1)]
    inventory = (InventoryItem(("document",), "document"), InventoryItem(("body",), "body"),
                 *(InventoryItem(path, "value") for path in paths))
    elements = tuple(DocumentElement(Locator(path), ValueKind.TEXT, Segment(f"s{index}", text))
                     for index, (path, text) in enumerate(zip(paths, paragraphs), 1))
    return DocumentIR(document_id, 1, DocumentFormat.TEXT,
                      CoverageReport(inventory, frozenset(item.path for item in inventory), ()), elements)
