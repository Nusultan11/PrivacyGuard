"""Reproducible synthetic document bytes. No external sources."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf
import pytest


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/package/2006/relationships"
T = "http://schemas.openxmlformats.org/package/2006/content-types"
MEDIA = "application/vnd.openxmlformats-officedocument."


def relationships(*entries):
    body = "".join(
        f'<Relationship Id="{ident}" Type="{role if role.startswith("http") else R + "/" + role}" Target="{target}"{mode}/>'
        for ident, role, target, mode in entries
    )
    return f'<Relationships xmlns="{P}">{body}</Relationships>'


def make_package(parts, types, main, extra_rel=""):
    core = "docProps/core.xml"
    types = {**types, core: "application/vnd.openxmlformats-package.core-properties+xml"}
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{mime if mime.startswith("application/") else MEDIA + mime}"/>'
        for name, mime in types.items()
    )
    config = f'<Types xmlns="{T}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>'
    data = {
        "[Content_Types].xml": config,
        "_rels/.rels": relationships(
            ("rId1", "officeDocument", main, extra_rel),
            ("rId2", f"{P}/metadata/core-properties", core, ""),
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
                *([("rId4", "hyperlink", "https://example.test", ' TargetMode="External"')] if external else []),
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
                page.draw_rect(pymupdf.Rect(60, 100, 160, 140))
            if mode == "password":
                return pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="example", owner_pw="owner")
            return pdf.tobytes()
    return fixture
