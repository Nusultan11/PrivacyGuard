import json
import os
import subprocess
import sys
from decimal import Decimal
from uuid import UUID

import pytest

from conftest import R, S, elements_by_path, local
from privacyguard._parser_protocol import READY
from privacyguard._parser_worker import extract
from privacyguard.detection import DetectionContext
from privacyguard.document_ir import (
    MAX_INPUT, CoverageStatus, DocumentFormat, ElementType, IngestionError, Issue, ValueKind, decode_ir,
)

P = "http://schemas.openxmlformats.org/package/2006/relationships"
from privacyguard.ingestion import ParserSandbox, analyze_document, ingest_document
from privacyguard.policies import Action


@pytest.mark.parametrize("section", [1, 2, 3])
@pytest.mark.parametrize("bad", [["row.999"], ["row.1", 1], ["row.1", ["cell.1"]], "document"])
def test_worker_references_must_be_exact_inventory_paths(section, bad):
    wire = json.loads(json.dumps(extract(b"a,b\n", DocumentFormat.CSV, [None, ",", False])))
    if section == 1:
        wire[1][-1] = bad
    elif section == 2:
        wire[1].pop()
        wire[2].append([bad, Issue.FORMULA_UNVERIFIED.value])
    else:
        wire[3][0][0] = bad
    with pytest.raises(ValueError):
        decode_ir(wire, "test", 1, DocumentFormat.CSV)


def test_worker_paths_are_canonical_only_within_one_document():
    ir = local(b"a,b\n", "csv", delimiter=",")
    paths = {item.path: item.path for item in ir.coverage.inventory}
    assert all(paths[path] is path for path in ir.coverage.processed)
    assert all(paths[e.locator.path] is e.locator.path for e in ir.elements)


def test_csv_values_and_source_offsets():
    original = 'First;Second\r\n"🙂;e\u0301";"a""b\r\n"\r\n;\r\n'
    ir = local(b"\xef\xbb\xbf" + original.encode(), "csv", header=True)
    assert ir.complete
    assert [e.segment.text for e in ir.elements] == ["First", "Second", "🙂;e\u0301", 'a"b\r\n', "", ""]
    assert ir.coverage.inventory[1].kind == "header_row"
    for element, raw in zip(ir.elements, ["First", "Second", '"🙂;e\u0301"', '"a""b\r\n"', "", ""]):
        start, end = element.locator.source_range
        assert original[start:end] == raw


@pytest.mark.parametrize(("blob", "kwargs", "issue"), [
    (b"a,b;c\n1,2;3", {}, Issue.CSV_DIALECT_AMBIGUOUS),
    (b"a\nb", {}, Issue.CSV_DIALECT_AMBIGUOUS),
    (b"a,b\r\n1", {"delimiter": ","}, Issue.CSV_STRUCTURE_INVALID),
    (b'a"b,c', {"delimiter": ","}, Issue.CSV_STRUCTURE_INVALID),
    (b'"a" b,c', {"delimiter": ","}, Issue.CSV_STRUCTURE_INVALID),
    (b'"a,b', {"delimiter": ","}, Issue.CSV_STRUCTURE_INVALID),
    (b"a,\xff", {"delimiter": ","}, Issue.ENCODING_INVALID),
    (b"a,\x00", {"delimiter": ","}, Issue.ENCODING_INVALID),
    (b"\xff\xfe\x00\x00a", {"delimiter": ","}, Issue.ENCODING_INVALID),
])
def test_csv_rejects_truncation_and_ambiguity(blob, kwargs, issue):
    with pytest.raises(IngestionError) as raised:
        local(blob, "csv", **kwargs)
    assert raised.value.code is issue


@pytest.mark.parametrize(("prefix", "encoding", "explicit"), [
    (b"\xff\xfe", "utf-16-le", None),
    (b"\xfe\xff", "utf-16-be", "utf-16-be"),
    (b"", "cp1251", "cp1251"),
])
def test_csv_encodings(prefix, encoding, explicit):
    value = "Имя;Пример;"
    ir = local(prefix + value.encode(encoding), "csv", encoding=explicit, delimiter=";")
    assert [e.segment.text for e in ir.elements] == ["Имя", "Пример", ""]


def test_word_run_coordinates_and_policy(word_bytes):
    ir = local(word_bytes(), "docx")
    assert ir.complete, ir.coverage.unsupported
    by_text = {e.segment.text: e for e in ir.elements}
    item = by_text["🙂 contact@example.test"]
    assert item.element_type is ElementType.WORD_HEADING
    assert item.locator.fragments == ((2, 0, 10), (3, 10, 22))
    assert "Header example" in by_text and "Footer example" in by_text
    assert "Әлия\te\u0301" in by_text
    # A built-in style reference is a closed value of the schema, not document text (PG-QA-01).
    assert "Heading1" not in by_text
    assert "Fictional author" in by_text
    result = analyze_document(ir, access_granted=True)
    decision = dict(result.decisions)[item.locator.path]
    finding = decision.spans[0].finding
    assert item.segment.read_span(finding.start, finding.end) == "contact@example.test"
    assert finding.segment_id == item.segment.segment_id
    assert result.action is Action.MASK
    assert result.external_action is Action.BLOCK
    assert "contact@example.test" not in repr(result)
    assert "contact@example.test" not in repr(ir)


def test_word_unknown_parts_markup_external_links(word_bytes):
    extra = '<w:p><w:ins><w:r><w:t>Revision</w:t></w:r></w:ins><w:r><w:fldChar/></w:r></w:p>'
    ir = local(word_bytes(extra=extra, unknown={"word/comments.xml": "<hidden/>"}, external=True), "docx")
    assert not ir.complete
    assert {issue for _, issue in ir.coverage.unsupported} == {
        Issue.OFFICE_PART_UNSUPPORTED, Issue.OFFICE_EXTERNAL_RELATIONSHIP, Issue.OFFICE_MARKUP_UNSUPPORTED,
    }
    assert analyze_document(ir, access_granted=True).reasons == ("COVERAGE_INCOMPLETE",)
    assert ir.coverage.omitted_by_design == frozenset()


def test_office_zip_or_xml_rejection(word_bytes):
    from defusedxml.common import DTDForbidden
    from zipfile import ZipFile
    from io import BytesIO

    with pytest.raises(IngestionError, match="FORMAT_INVALID"):
        local(word_bytes() + b"trailer", "docx")
    for name, data, error in (
        ("../outside.xml", "<x/>", Issue.FORMAT_INVALID),
        ("WORD/HEADER1.XML", "<x/>", Issue.FORMAT_INVALID),
        ("word/huge.xml", "x" * 2_000_000, Issue.RESOURCE_LIMIT),
    ):
        with pytest.raises(IngestionError) as raised:
            local(word_bytes(unknown={name: data}), "docx")
        assert raised.value.code is error

    source, result = BytesIO(word_bytes()), BytesIO()
    with ZipFile(source) as base, ZipFile(result, "w") as modified:
        for part in base.namelist():
            raw = base.read(part)
            if part == "word/document.xml":
                raw = b'<!DOCTYPE x [<!ENTITY x "fictional">]>' + raw
            modified.writestr(part, raw)
    with pytest.raises(DTDForbidden):
        local(result.getvalue(), "docx")


def test_office_processing_instructions_make_coverage_incomplete(word_bytes):
    ir = local(word_bytes(text="<?fictional unrecognized?>"), "docx")
    assert not ir.complete
    assert any(path[-1] == "auxiliary" for path, _ in ir.coverage.unsupported)


@pytest.mark.parametrize("format", ["docx", "xlsx", "pptx"])
def test_office_compound_file_requires_refusal(format):
    with pytest.raises(IngestionError, match="OFFICE_ENCRYPTED_OR_LEGACY"):
        local(bytes.fromhex("d0cf11e0a1b11ae1"), format)


def test_excel_precision_types_visibility_and_comments(xlsx_bytes):
    ir = local(xlsx_bytes(notes=True), "xlsx", header=True)
    assert ir.complete, ir.coverage.unsupported
    assert any(p.kind == "header_row" for p in ir.coverage.inventory)
    by_path = elements_by_path(ir)
    row = ("workbook", "sheet.1", "row.2")
    amount = by_path[(*row, "cell.1")]
    assert amount.segment.text == "12345678901234567890.1200"
    assert amount.decimal.as_tuple() == Decimal("12345678901234567890.1200").as_tuple()
    assert amount.kind is ValueKind.NUMBER and amount.locator.hidden
    assert by_path[(*row, "cell.2")].kind is ValueKind.BOOLEAN
    assert by_path[(*row, "cell.3")].kind is ValueKind.EMPTY
    assert by_path[(*row, "cell.4")].kind is ValueKind.DATE
    assert by_path[(*row, "cell.5")].segment.text == "contact@example.test"
    assert by_path[(*row, "cell.6")].kind is ValueKind.ERROR
    assert by_path[(*row, "cell.7")].segment.text == "🙂 _x000A_"
    comment = by_path[(*row, "cell.2", "comment")]
    assert comment.segment.text == "note@example.test" and comment.locator.hidden
    negative_zero = by_path[("workbook", "sheet.1", "row.3", "cell.2")]
    assert negative_zero.locator.hidden and negative_zero.decimal.is_signed()
    assert by_path[("workbook", "sheet.2", "row.1", "cell.1")].locator.hidden
    assert any(e.segment.text == "&CPrinted title" for e in ir.elements)


def test_excel_formulas_in_the_closed_grammar_are_covered(xlsx_bytes):
    cells = ('<c r="H2" t="str"><f>CONCATENATE("Почта: ","x@example.test")</f><v>Почта: x@example.test</v></c>'
             '<c r="I2"><f t="shared" ref="I2:J2" si="0">A2*2</f><v>4</v></c>'
             '<c r="J2"><f t="shared" si="0"/><v>6</v></c>'
             '<c r="K2" t="e"><f>Summary!$A$1/0</f><v>#DIV/0!</v></c>')
    defined = '<definedName name="Total" localSheetId="0" hidden="1">Summary!$A$2:$B$3</definedName>'
    ir = local(xlsx_bytes(cell=cells, defined=defined), "xlsx")
    assert ir.complete, ir.coverage.unsupported
    by_path = elements_by_path(ir)
    row = ("workbook", "sheet.1", "row.2")
    formula = by_path[(*row, "cell.8")]
    assert formula.kind is ValueKind.FORMULA and formula.decimal is None
    assert formula.segment.text == 'CONCATENATE("Почта: ","x@example.test")'
    assert by_path[(*row, "cell.8", "formula_cache")].segment.text == "Почта: x@example.test"
    assert by_path[(*row, "cell.10")].segment.text == ""  # A shared formula's dependent cell.
    assert by_path[(*row, "cell.11", "formula_cache")].segment.text == "#DIV/0!"
    assert any(e.segment.text == "Summary!$A$2:$B$3" for e in ir.elements)


@pytest.mark.parametrize("formula", [
    '<f>[1]Sheet1!A1</f>', "<f>'C:\\[book.xlsx]Sheet1'!A1</f>", '<f>cmd|"/c calc"!A0</f>',
    '<f>WEBSERVICE("https://example.test")</f>', '<f>_xlfn.IMAGE("https://example.test/a.png")</f>',
    '<f>HYPERLINK("https://example.test")</f>', '<f>_xll.ADDIN(1)</f>', '<f>"a_x0041_"</f>', '<f>SUM(A1</f>',
    '<f t="dataTable" ref="H2" r1="A1">1</f>', '<f t="shared" si="7"/>', '<f unknown="1">1+2</f>',
    '<f t="shared" si="0">1+2</f>',
])
def test_excel_formulas_outside_the_grammar_stay_unverified(xlsx_bytes, formula):
    ir = local(xlsx_bytes(cell=f'<c r="H2">{formula}<v>1</v></c>'), "xlsx")
    path = ("workbook", "sheet.1", "row.2", "cell.8")
    assert elements_by_path(ir)[path].kind is ValueKind.FORMULA
    assert ir.coverage.status(path) is CoverageStatus.UNSUPPORTED
    assert ir.coverage.unsupported == ((path, Issue.FORMULA_UNVERIFIED),)
    assert analyze_document(ir, access_granted=True).reasons == ("COVERAGE_INCOMPLETE",)


def test_excel_named_expression_and_default_hidden(xlsx_bytes):
    ir = local(xlsx_bytes(default_hidden=True, defined='<definedName name="Example">[1]Book!A1</definedName>'),
               "xlsx")
    assert not ir.complete
    assert {code for _, code in ir.coverage.unsupported} == {Issue.FORMULA_UNVERIFIED}
    assert any(e.segment.text == "[1]Book!A1" for e in ir.elements)
    assert elements_by_path(ir)[("workbook", "sheet.1", "row.1", "cell.1")].locator.hidden


def test_formula_grammar_allows_only_literal_changes():
    from privacyguard._formula import same_structure, tokens

    assert tokens('IF(\'My sheet\'!$A$1>1,"Да","Нет")&Table1[[#This Row],[Col]]&{1,2;3,4}') is not None
    assert same_structure('A1&"contact@example.test"', 'A1&"[ПОЧТА-1]"')
    assert same_structure('"Ива""нов"', '"[ИМЯ-1]"')
    for changed in ('A2&"x"', 'A1&"x"&B1', 'A1&"x', 'A1&[x]', 'A1&"x"&WEBSERVICE("y")'):
        assert not same_structure('A1&"x"', changed)


def test_excel_office_markup_and_calculation_chain(xlsx_bytes):
    from conftest import make_package, relationships

    guid = "{00000000-0000-0000-0000-000000000000}"
    main, sheet, chain = "xl/workbook.xml", "xl/worksheets/sheet1.xml", "xl/calcChain.xml"
    ac = "http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac"
    xr = "http://schemas.microsoft.com/office/spreadsheetml/2014/revision"
    mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    parts = {
        main: f'<workbook xmlns="{S}" xmlns:r="{R}" xmlns:mc="{mc}" xmlns:xr="{xr}" mc:Ignorable="xr">'
              f'<mc:AlternateContent><mc:Choice Requires="x15"><x15ac:absPath xmlns:x15ac="{ac}" '
              'url="C:\\Users\\Fictional\\"/></mc:Choice></mc:AlternateContent>'
              f'<xr:revisionPtr revIDLastSave="0" documentId="8_{guid}"/>'
              '<sheets><sheet name="Sheet" sheetId="1" r:id="rId1"/></sheets><calcPr calcId="191029"/>'
              f'<extLst><ext uri="{guid}"><xr:note>Fictional note</xr:note></ext></extLst></workbook>',
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", ""),
                                                     ("rId2", "calcChain", "calcChain.xml", "")),
        sheet: f'<worksheet xmlns="{S}" xmlns:xr="{xr}" xr:uid="{guid}"><sheetData><row r="1">'
               '<c r="A1"><f>1+2</f><v>3</v></c></row></sheetData></worksheet>',
        chain: f'<calcChain xmlns="{S}"><c r="A1" i="1" l="1"/></calcChain>',
    }
    blob = make_package(parts, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml",
                                chain: "spreadsheetml.calcChain+xml"}, main)
    ir = local(blob, "xlsx")
    assert ir.complete, ir.coverage.unsupported
    texts = {e.segment.text: e for e in ir.elements}
    assert texts["C:\\Users\\Fictional\\"].lexical == f"{{{ac}}}absPath@url"
    assert "Fictional note" in texts and "8_" + guid in texts
    assert guid not in texts  # An Office id is checked, not read as text.
    for bad in ('<c r="A1" i="x"/>', '<c r="A1"><extra/></c>'):
        broken = make_package({**parts, chain: f'<calcChain xmlns="{S}">{bad}</calcChain>'},
                              {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml",
                               chain: "spreadsheetml.calcChain+xml"}, main)
        assert not local(broken, "xlsx").complete
    linked = parts[main].replace('<xr:note>Fictional note</xr:note>', f'<xr:note xmlns:r="{R}" r:id="rId9"/>')
    blob = make_package({**parts, main: linked}, {main: "spreadsheetml.sheet.main+xml",
                        sheet: "spreadsheetml.worksheet+xml", chain: "spreadsheetml.calcChain+xml"}, main)
    assert Issue.OFFICE_RELATIONSHIP_UNSUPPORTED in {code for _, code in local(blob, "xlsx").coverage.unsupported}


def with_office_padding(blob, extra=None):
    """Re-pack a ZIP the way Microsoft Office writes it: growth-hint padding in each local header."""
    import struct
    import zipfile
    from io import BytesIO

    extra = extra if extra is not None else struct.pack("<HHHH", 0xA220, 8, 0xA028, 4) + b"\0" * 4
    source = zipfile.ZipFile(BytesIO(blob))
    local_part, central = BytesIO(), BytesIO()
    for info in source.infolist():
        offset = local_part.tell()
        data = blob[info.header_offset:]
        name_size, extra_size = struct.unpack_from("<HH", data, 26)
        body = data[30 + name_size + extra_size:30 + name_size + extra_size + info.compress_size]
        header = bytearray(data[:30])
        struct.pack_into("<H", header, 28, len(extra))
        local_part.write(bytes(header) + info.filename.encode() + extra + body)
        record = bytearray(blob[source.start_dir:])
        position = 0
        while record[position:position + 4] == b"PK\x01\x02":
            size = 46 + sum(struct.unpack_from("<HHH", record, position + 28))
            if record[position + 46:position + 46 + len(info.filename)] == info.filename.encode():
                entry = bytearray(record[position:position + size])
                struct.pack_into("<I", entry, 42, offset)
                central.write(bytes(entry))
            position += size
    start = local_part.tell()
    count = len(source.infolist())
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, count, count, central.tell(), start, 0)
    return local_part.getvalue() + central.getvalue() + end


def test_office_growth_hint_padding_is_accepted(xlsx_bytes):
    import struct

    ir = local(with_office_padding(xlsx_bytes(hidden=False)), "xlsx")
    assert ir.complete, ir.coverage.unsupported
    for extra in (struct.pack("<HHI", 0x0001, 4, 0), struct.pack("<HHHH", 0xA220, 4, 0xA028, 0) + b"x",
                  struct.pack("<HHHHI", 0xA220, 8, 0xA028, 4, 1)):
        with pytest.raises(IngestionError, match="FORMAT_INVALID"):
            local(with_office_padding(xlsx_bytes(hidden=False), extra), "xlsx")


@pytest.mark.parametrize("cell", [
    '<c r="A2"><v>3</v></c>', '<c r="H1"/>', '<c r="H2"><v>1e9999999999</v></c>',
    '<c r="H2" t="s"><v>8</v></c>',
])
def test_excel_invalid_coordinates_or_values(xlsx_bytes, cell):
    with pytest.raises(IngestionError, match="FORMAT_INVALID"):
        local(xlsx_bytes(cell=cell), "xlsx")


def test_pdf_clean_with_coordinates(pdf_bytes):
    doc = local(pdf_bytes(), "pdf")
    assert doc.complete, doc.coverage.unsupported
    block, = (item for item in doc.elements if item.locator.bbox is not None)
    assert block.segment.text == "Contact: contact@example.test"
    assert block.locator.path == ("page.1", "block.1")
    left, top, right, bottom = block.locator.bbox
    assert left == pytest.approx(72) and top < 80 < bottom and right > left


@pytest.mark.parametrize(("mode", "issue"), [
    ("scan", Issue.PDF_SCAN_ONLY), ("mixed", Issue.PDF_MIXED_CONTENT), ("form", Issue.PDF_FORM),
    ("attachment", Issue.PDF_ATTACHMENT), ("invisible", Issue.PDF_TEXT_UNVERIFIED),
    ("vector", Issue.PDF_FEATURE_UNSUPPORTED), ("diagonal", Issue.PDF_FEATURE_UNSUPPORTED),
])
def test_pdf_features_are_never_silently_covered(pdf_bytes, mode, issue):
    ir = local(pdf_bytes(mode=mode), "pdf")
    assert not ir.complete
    assert issue in {code for _, code in ir.coverage.unsupported}
    assert any(element.locator.bbox is not None for element in ir.elements) is (mode != "scan")


def test_pdf_password_and_corruption(pdf_bytes):
    with pytest.raises(IngestionError, match="PDF_ENCRYPTED"):
        local(pdf_bytes(mode="password"), "pdf")
    with pytest.raises(IngestionError, match="FORMAT_INVALID"):
        local(pdf_bytes()[:-12], "pdf")


def test_pdf_unhandled_content_and_blank_page():
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page()
        ir = local(pdf.tobytes(), "pdf")
        assert ir.complete
        page = pdf[0]
        page.insert_text((72, 80), "Synthetic")
        xref, = page.get_contents()
        pdf.update_stream(xref, pdf.xref_stream(xref) + b"\n/Unrecognized MP\n")
        ir = local(pdf.tobytes(), "pdf")
        assert any(path[-1] == "content_grammar" for path, _ in ir.coverage.unsupported)


def test_repeated_cells_keep_identity_context_and_checkpoints(monkeypatch):
    from privacyguard import ingestion
    from privacyguard.policies import PolicyEngine

    ir = local(("Иванов Иван\n" * 5).encode(), "csv", delimiter=",")
    paths = [element.locator.path for element in ir.elements]
    fields = {paths[1]: DetectionContext(header="ФИО")}
    calls, checks = [], []
    evaluate = PolicyEngine.evaluate

    def counted(self, segment, **kwargs):
        calls.append(segment.segment_id)
        return evaluate(self, segment, **kwargs)

    monkeypatch.setattr(PolicyEngine, "evaluate", counted)
    monkeypatch.setattr(ingestion, "_CHUNK_ELEMENTS", 3)
    options = dict(access_granted=True, profile="financial_analysis", trusted_fields=fields)
    result = analyze_document(ir, checkpoint=lambda: checks.append(True), **options)
    assert len(checks) == len(paths) == 5
    assert calls == [ir.elements[i].segment.segment_id for i in (0, 1, 3)]
    assert [choice.report.segment_id for _, choice in result.decisions] == [
        element.segment.segment_id for element in ir.elements]
    assert ["field.person.v1" in choice.report.rules_run for _, choice in result.decisions] == [
        False, True, False, False, False]
    calls.clear()
    reference = analyze_document(ir, engine=PolicyEngine(), **options)
    assert len(calls) == 5
    assert result.decisions == reference.decisions


def test_failed_cell_is_not_reused_or_hidden_by_a_successful_retry(monkeypatch):
    from privacyguard.policies import PolicyDecision, PolicyEngine

    ir = local(b"100\n100\n100\n", "csv", delimiter=",")
    evaluate = PolicyEngine.evaluate
    calls = []

    def interrupted(self, segment, **kwargs):
        calls.append(segment.segment_id)
        if len(calls) == 1:
            return PolicyDecision(Action.BLOCK, ("DETECTION_TIMEOUT",))
        return evaluate(self, segment, **kwargs)

    monkeypatch.setattr(PolicyEngine, "evaluate", interrupted)
    result = analyze_document(ir, access_granted=True)
    assert result.action is Action.BLOCK and result.reasons == ("DETECTION_TIMEOUT",)
    assert len(calls) == 2
    assert result.decisions[2][1].report.segment_id == ir.elements[2].segment.segment_id


def test_trusted_schema_does_not_come_from_header():
    ir = local("ФИО\nИванов Иван".encode(), "csv", delimiter=",", header=True)
    path = ("table", "row.2", "cell.1")
    untyped = analyze_document(ir, access_granted=True, profile="financial_analysis")
    untrusted = dict(untyped.decisions)[path]
    assert untrusted.action is Action.MASK
    assert "field.person.v1" not in untrusted.report.rules_run
    typed = analyze_document(ir, access_granted=True, profile="financial_analysis",
                             trusted_fields={path: DetectionContext(header="ФИО")})
    trusted = dict(typed.decisions)[path]
    assert trusted.action is Action.TOKENIZE
    assert "field.person.v1" in trusted.report.rules_run
    assert untyped.external_action is Action.BLOCK
    assert typed.external_action is Action.BLOCK
    assert analyze_document(ir).reasons == ("AUTH_SCOPE_INVALID",)


def test_input_checks_and_worker_response(monkeypatch):
    import privacyguard.ingestion as module

    sandbox = ParserSandbox("sha256:" + "0" * 64)
    with pytest.raises(IngestionError, match="RESOURCE_LIMIT"):
        ingest_document(b"x" * (MAX_INPUT + 1), "csv", sandbox=sandbox)
    with pytest.raises(IngestionError, match="INPUT_INVALID"):
        ingest_document(b"x", "bad-format", sandbox=sandbox)
    for forged in (
        ["ok", [[[["document"], "document"]], [], [], []]],
        ["ok", [[[["document"], "value"]], [["document"]], [], []]],
        ["error", "arbitrary private text"],
    ):
        monkeypatch.setattr(module, "parse_isolated", lambda *args: json.dumps(forged).encode())
        with pytest.raises(IngestionError, match="RESPONSE_INVALID") as raised:
            ingest_document(b"contact@example.test", "csv", sandbox=sandbox)
        assert raised.value.__context__ is None


@pytest.mark.parametrize(("behavior", "issue"), [
    ("exit", Issue.PARSER_FAILED), ("hang", Issue.PARSER_TIMEOUT), ("oversize", Issue.RESOURCE_LIMIT),
])
def test_ipc_handles_worker_failure_timeout_and_output_limit(tmp_path, monkeypatch, behavior, issue):
    from privacyguard import _sandbox

    # A synthetic process exercises the Core pipe supervisor independently of Docker.
    script = tmp_path / "worker.py"
    script.write_text(
        "import sys, time\n"
        f"sys.stdout.buffer.write({READY!r})\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stdin.buffer.read()\n"
        + {"exit": "sys.exit(7)\n", "hang": "time.sleep(60)\n",
           "oversize": "sys.stdout.write('x' * 256)\n"}[behavior],
        encoding="utf-8",
    )
    monkeypatch.setattr(_sandbox, "WALL_SECONDS", 0)
    monkeypatch.setattr(_sandbox, "MAX_OUTPUT", 128)
    with pytest.raises(IngestionError) as raised:
        _sandbox._exchange([sys.executable, str(script)], os.environ.copy(), "fictional", b"[]\n", b"x")
    assert raised.value.code is issue


def test_ipc_requires_complete_stdin_write_before_accepting_reply(tmp_path):
    from privacyguard import _sandbox

    script = tmp_path / "worker.py"
    script.write_text(
        "import sys\n"
        f"sys.stdout.buffer.write({READY!r} + b'reply')\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    with pytest.raises(IngestionError) as raised:
        _sandbox._exchange([sys.executable, str(script)], os.environ.copy(), "fixture", b"", b"x" * (2**20))
    assert raised.value.code is Issue.PARSER_FAILED


@pytest.mark.skipif(os.name != "nt", reason="Windows executable lookup")
def test_docker_lookup_uses_only_absolute_path_entries(monkeypatch):
    from privacyguard import _sandbox

    trusted = r"C:\trusted-bin\docker.exe"
    choices = []

    def locate(path):
        choices.append(path)
        return path if path == trusted else None

    monkeypatch.setattr(_sandbox.os, "get_exec_path", lambda: ["", ".", "relative", r"C:\trusted-bin"])
    monkeypatch.setattr(_sandbox.shutil, "which", locate)
    command, _ = _sandbox._docker()
    assert choices == [trusted]
    assert command[0] == trusted


@pytest.mark.docker_worker
@pytest.mark.parametrize("format", ["pdf", "docx", "xlsx", "pptx", "csv"])
def test_real_sandbox_all_formats(sandbox, request, format):
    blob = b"column,value\nemail,contact@example.test\n" if format == "csv" else request.getfixturevalue(
        {"pdf": "pdf_bytes", "xlsx": "xlsx_bytes", "docx": "word_bytes", "pptx": "pptx_bytes"}[format]
    )()
    ident = UUID(int=123)
    ir = ingest_document(blob, format, sandbox=sandbox, document_id=ident, document_version=3)
    assert ir.complete, ir.coverage.unsupported
    assert ir.document_id == str(ident) and ir.document_version == 3
    assert any("contact@example.test" in element.segment.text for element in ir.elements)


@pytest.mark.docker_worker
def test_real_sandbox_fails_closed_and_cleans_up(sandbox, word_bytes, xlsx_bytes, pdf_bytes, monkeypatch):
    from uuid import uuid4

    from privacyguard import _sandbox

    names = set()

    def tracked_uuid():
        ident = uuid4()
        names.add(f"privacyguard-worker-{ident.hex}")
        return ident

    monkeypatch.setattr(_sandbox, "uuid4", tracked_uuid)
    command, env = _sandbox._docker()
    invalid = ParserSandbox("sha256:" + "f" * 64)
    with pytest.raises(IngestionError, match="SANDBOX_UNAVAILABLE"):
        ingest_document(b"contact@example.test", "csv", sandbox=invalid, delimiter=",")
    with pytest.raises(IngestionError, match="FORMAT_INVALID"):
        ingest_document(word_bytes()[:-2], "docx", sandbox=sandbox)
    from privacyguard.document_ir import MAX_VALUE
    with pytest.raises(IngestionError, match="RESOURCE_LIMIT"):
        ingest_document(b"x" * (MAX_VALUE + 1), "csv", sandbox=sandbox, delimiter=",")
    partial = ingest_document(pdf_bytes(mode="mixed"), "pdf", sandbox=sandbox)
    assert not partial.complete
    assert any(code is Issue.PDF_MIXED_CONTENT for _, code in partial.coverage.unsupported)
    partial = ingest_document(xlsx_bytes(cell='<c r="H2"><f>[1]Book!A1</f><v>9</v></c>'), "xlsx", sandbox=sandbox)
    assert not partial.complete
    assert any(code is Issue.FORMULA_UNVERIFIED for _, code in partial.coverage.unsupported)
    remaining = _sandbox._control(
        command, env, "ps", "-a", "--filter", "name=privacyguard-worker-", "--format", "{{.Names}}",
    ).decode("ascii").splitlines()
    assert names and names.isdisjoint(remaining)


@pytest.mark.docker_worker
def test_real_worker_refuses_unverified_runtime_without_reading_input(sandbox):
    from privacyguard._sandbox import _docker

    command, env = _docker()
    result = subprocess.run(
        [*command, "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
         "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--log-driver", "none",
         sandbox.image_id],
        env=env, input=b"", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
    )
    assert result.returncode == 2 and result.stdout == b""


# PowerPoint ---------------------------------------------------------------------

def test_presentation_slides_notes_comments_masters_and_hidden(pptx_bytes):
    ir = local(pptx_bytes(), "pptx")
    assert ir.complete, ir.coverage.unsupported
    by_text = {e.segment.text: e for e in ir.elements}
    title = by_text["Contact: contact@example.test"]
    assert title.locator.path[0] == "slide.1" and title.locator.path[-1] == "paragraph"
    assert title.locator.fragments == ((1, 0, 17), (2, 17, 29))
    assert by_text["Line one\nline two"].locator.fragments == ((1, 0, 8), (2, 8, 9), (3, 9, 17))
    assert by_text["Cell example"].locator.path[0] == "slide.1"
    assert by_text["Note: note@example.test"].locator.path[:2] == ("slide.1", "notes")
    assert by_text["Comment comment@example.test"].element_type is ElementType.COMMENT
    assert by_text["Hidden example"].locator.hidden and not title.locator.hidden
    assert by_text["Master footer"].locator.path[0] == "slide_master.1"
    assert by_text["Fictional description"].lexical.endswith("cNvPr@descr")
    assert by_text["Fictional Reviewer"].lexical.endswith("cmAuthor@name")
    result = analyze_document(ir, access_granted=True)
    assert result.action is Action.MASK and result.external_action is Action.BLOCK


def test_presentation_hidden_shape_and_unsupported_content(pptx_bytes):
    from conftest import pptx_shape

    hidden = pptx_shape(7, "<a:r><a:t>Hidden shape</a:t></a:r>", extra=' hidden="1"')
    ir = local(pptx_bytes(slide=hidden), "pptx")
    assert ir.complete and elements_by_path(ir)  # noqa: PT018
    assert next(e for e in ir.elements if e.segment.text == "Hidden shape").locator.hidden
    picture = ('<p:pic><p:nvPicPr><p:cNvPr id="8" name="Picture"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
               '<p:blipFill><a:blip r:embed="rId7"/></p:blipFill><p:spPr/></p:pic>')
    chart = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="9" name="Chart"/><p:cNvGraphicFramePr/><p:nvPr/>'
             '</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/'
             'drawingml/2006/chart"><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
             'r:id="rId8"/></a:graphicData></a:graphic></p:graphicFrame>')
    link = '<p:sp><p:nvSpPr><p:cNvPr id="10" name="Link"><a:hlinkClick r:id="rId6"/></p:cNvPr></p:nvSpPr></p:sp>'
    blob = pptx_bytes(
        slide=picture + chart + link,
        extra_parts={"ppt/media/image1.png": b"\x89PNG fictional"},
        extra_types={"ppt/media/image1.png": "image/png"},
        slide_rels=[("rId7", "image", "../media/image1.png", ""),
                    ("rId6", "hyperlink", "https://example.test", ' TargetMode="External"')],
    )
    ir = local(blob, "pptx")
    assert not ir.complete
    assert {code for _, code in ir.coverage.unsupported} >= {
        Issue.OFFICE_MARKUP_UNSUPPORTED, Issue.OFFICE_RELATIONSHIP_UNSUPPORTED, Issue.OFFICE_EXTERNAL_RELATIONSHIP,
        Issue.OFFICE_PART_UNSUPPORTED,
    }


def test_presentation_thumbnail_is_covered_and_dropped_on_write(pptx_bytes):
    from privacyguard._write_document import write_document

    blob = pptx_bytes(extra_parts={"docProps/thumbnail.jpeg": b"\xff\xd8fictional"},
                      extra_types={"docProps/thumbnail.jpeg": "image/jpeg"},
                      root=[("rId3", f"{P}/metadata/thumbnail", "docProps/thumbnail.jpeg", "")])
    ir = local(blob, "pptx")
    assert ir.complete, ir.coverage.unsupported
    assert [item.path for item in ir.coverage.inventory if item.kind == "thumbnail"] == [("thumbnail.1",)]
    path = next(e.locator.path for e in ir.elements if e.segment.text == "Contact: contact@example.test")
    written = write_document(blob, DocumentFormat.PPTX, [None, None, False], [[list(path), [[9, 29, "[ПОЧТА-1]"]]]])
    after = local(written, "pptx")
    assert after.complete and not any(item.kind == "thumbnail" for item in after.coverage.inventory)
    assert elements_by_path(after)[path].segment.text == "Contact: [ПОЧТА-1]"
    assert {e.locator.path for e in after.elements} == {e.locator.path for e in ir.elements}
    assert b"thumbnail" not in written


@pytest.mark.parametrize("bad", [
    lambda blob: blob.replace(b'show="0"', b'show="maybe"'),
    lambda blob: blob.replace(b"<a:t>Hidden example</a:t>", b"<a:t>Hidden</a:t><a:t>example</a:t>"),
])
def test_presentation_malformed_markup_is_refused(pptx_bytes, bad):
    import zipfile
    from io import BytesIO

    source, result = zipfile.ZipFile(BytesIO(pptx_bytes())), BytesIO()
    with zipfile.ZipFile(result, "w") as target:
        for info in source.infolist():
            target.writestr(info, bad(source.read(info.filename)))
    with pytest.raises(IngestionError, match="FORMAT_INVALID"):
        local(result.getvalue(), "pptx")


# PDF graphics -------------------------------------------------------------------

def test_pdf_rectangles_lines_and_states_are_covered(pdf_bytes):
    ir = local(pdf_bytes(mode="graphics"), "pdf")
    assert ir.complete, ir.coverage.unsupported
    assert not any(e.locator.hidden for e in ir.elements)


def test_pdf_text_under_a_filled_shape_is_shown_as_hidden(pdf_bytes):
    ir = local(pdf_bytes(mode="concealed"), "pdf")
    assert ir.complete, ir.coverage.unsupported
    block, = (e for e in ir.elements if e.locator.bbox is not None)
    assert block.segment.text == "Contact: contact@example.test" and block.locator.hidden


@pytest.mark.parametrize("operators", [
    b"/Span <</ActualText (Fictional)>> BDC EMC", b"/P <</MCID 0>> BDC", b"/Pattern cs", b"10 10 m 20 20 30 10 40 40 c S",
])
def test_pdf_content_outside_the_profile_is_partial(operators):
    import pymupdf

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 80), "Synthetic")
        xref, = page.get_contents()
        pdf.update_stream(xref, pdf.xref_stream(xref) + b"\n" + operators + b"\n")
        ir = local(pdf.tobytes(), "pdf")
    assert any(path[-1] == "content_grammar" for path, _ in ir.coverage.unsupported)


def test_pdf_structure_tree_is_covered_and_removed_on_write():
    import pymupdf

    from privacyguard._write_document import write_document

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 80), "Contact: contact@example.test")
        element = pdf.get_new_xref()
        pdf.update_object(element, f"<</Type/StructElem/S/P/Pg {page.xref} 0 R/ActualText(contact@example.test)>>")
        root = pdf.get_new_xref()
        pdf.update_object(root, f"<</Type/StructTreeRoot/K[{element} 0 R]>>")
        pdf.xref_set_key(pdf.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
        pdf.xref_set_key(pdf.pdf_catalog(), "MarkInfo", "<</Marked true>>")
        blob = pdf.tobytes()
    ir = local(blob, "pdf")
    assert ir.complete, ir.coverage.unsupported
    assert sum(item.kind == "structure" for item in ir.coverage.inventory) == 2
    block = next(e for e in ir.elements if e.locator.bbox is not None)
    written = write_document(blob, DocumentFormat.PDF, [None, None, False],
                             [[list(block.locator.path), [[9, 29, "[ПОЧТА-1]"]]]])
    after = local(written, "pdf")
    assert after.complete and not any(item.kind == "structure" for item in after.coverage.inventory)
    assert b"ActualText" not in written and b"contact@example.test" not in written
    assert len(pymupdf.open(stream=written)[0].get_drawings()) == 1  # The redaction box.


def test_pdf_catalog_lang_and_kazakh_unicode_are_removed_cleanly_on_write():
    import pymupdf

    from privacyguard._write_document import write_document

    font_buf = pymupdf.Font("helv").buffer
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_font(fontname="F0", fontbuffer=font_buf)
        page.insert_text((72, 80), "Қазақстан: «Береке» ЖШС және «Береке» ЖШС", fontname="F0", fontsize=11)
        page.insert_text((72, 96), "Байланыс: +7 701 555 01 19", fontname="F0", fontsize=11)
        pdf.xref_set_key(pdf.pdf_catalog(), "Lang", "(kk-KZ)")
        pdf.set_metadata({"author": "Жалғас Нұржанұлы", "title": "Жария шарт"})
        blob = pdf.tobytes()
    ir = local(blob, "pdf")
    assert ir.complete, ir.coverage.unsupported
    assert any(e.locator.path[-1] == "language" and e.segment.text == "kk-KZ" for e in ir.elements)
    block = next(e for e in ir.elements if e.locator.bbox is not None)
    text = block.segment.text
    first = text.index("«Береке» ЖШС")
    phone = text.index("+7 701 555 01 19")
    written = write_document(
        blob, DocumentFormat.PDF, [None, None, False],
        [[list(block.locator.path), [[first, first + len("«Береке» ЖШС"), "[ОРГ-1]"],
                                     [phone, phone + len("+7 701 555 01 19"), "[ТЕЛЕФОН-1]"]]]],
    )
    after = local(written, "pdf")
    assert after.complete, after.coverage.unsupported
    assert not any(e.locator.path[-1] == "language" for e in after.elements)
    assert not any(part.startswith("metadata.") for e in after.elements for part in e.locator.path)
    out_text = " ".join(e.segment.text for e in after.elements if e.locator.bbox is not None)
    assert "+7 701 555 01 19" not in out_text
    assert out_text.count("«Береке» ЖШС") == 1  # Only the targeted first occurrence was redacted.
    assert "Қазақстан:" in out_text and "Байланыс:" in out_text
    with pymupdf.open(stream=written, filetype="pdf") as checked:
        assert "/Lang" not in checked.xref_object(checked.pdf_catalog(), compressed=True)


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_pdf_rotated_pages_redact_by_exact_character_coordinates(rotation):
    import pymupdf

    from privacyguard._write_document import write_document

    font_buf = pymupdf.Font("helv").buffer
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_font(fontname="F0", fontbuffer=font_buf)
        page.insert_text((72, 100), "Өтініш беруші: Әйгерім Сапарова, info@example.kz", fontname="F0", fontsize=11)
        page.set_rotation(rotation)
        blob = pdf.tobytes()
    ir = local(blob, "pdf")
    assert ir.complete, ir.coverage.unsupported
    block = next(e for e in ir.elements if e.locator.bbox is not None)
    start = block.segment.text.index("info@example.kz")
    written = write_document(
        blob, DocumentFormat.PDF, [None, None, False],
        [[list(block.locator.path), [[start, start + len("info@example.kz"), "[ПОЧТА-1]"]]]],
    )
    after = local(written, "pdf")
    assert after.complete, after.coverage.unsupported
    out_text = "".join(e.segment.text for e in after.elements if e.locator.bbox is not None)
    assert "info@example.kz" not in out_text and "Өтініш беруші:" in out_text


@pytest.mark.parametrize("font_name", ["helv", "tiit", "cour"])
def test_pdf_tight_line_spacing_and_adjacent_spans_preserve_all_unmodified_text(font_name):
    import pymupdf

    from privacyguard._write_document import write_document

    font_buf = pymupdf.Font(font_name).buffer
    lines = [
        "Line1: (Әйгерім), [info@example.kz]+77015550119.",
        "Line2: Unmodified adjacent clause directly below with tight spacing.",
        "Line3: (900101300123) end.",
    ]
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_font(fontname="F0", fontbuffer=font_buf)
        for index, line in enumerate(lines):
            page.insert_text((72, 80 + index * 10.0), line, fontname="F0", fontsize=10)
        blob = pdf.tobytes()
    ir = local(blob, "pdf")
    assert ir.complete, ir.coverage.unsupported
    edits, expected_parts = [], []
    for element in ir.elements:
        if element.locator.bbox is None:
            continue
        text = element.segment.text
        spans = []
        for target in ("Әйгерім", "info@example.kz", "+77015550119", "900101300123"):
            pos = text.find(target)
            if pos >= 0:
                spans.append([pos, pos + len(target), "[X]"])
        spans.sort()
        if spans:
            edits.append([list(element.locator.path), spans])
        cursor, kept = 0, []
        for start, end, _ in spans:
            kept.append(text[cursor:start])
            cursor = end
        kept.append(text[cursor:])
        expected_parts.append("".join("".join(kept).split()))
    written = write_document(blob, DocumentFormat.PDF, [None, None, False], edits)
    after = local(written, "pdf")
    assert after.complete, after.coverage.unsupported
    actual = "".join("".join(e.segment.text.split()) for e in after.elements if e.locator.bbox is not None)
    assert actual == "".join(expected_parts)


def test_quoted_organization_name_is_propagated_without_its_legal_form():
    # detection.v12 (D-25): later mentions of «ТОО «Береке Агро»» usually drop the legal form.
    # Use rules-only engine so propagation is tested even when ner-org does not fire on the repeat.
    from privacyguard.detection import Detector
    from privacyguard.policies import PolicyEngine

    text = "Поставщик ТОО «Береке Агро» обязуется поставить товар.\nОплату Береке Агро получает в срок.\nберекет агро"
    ir = local(text.encode("utf-8"), "txt")
    result = analyze_document(ir, access_granted=True, engine=PolicyEngine(Detector(ner_model=None)))
    found = {(element.segment.text[span.finding.start:span.finding.end], span.finding.rule_id)
             for element, (_, decision) in zip(ir.elements, result.decisions) for span in decision.spans}
    assert ("Береке Агро", "doc.repeat.v1") in found
    assert not any(value.casefold().startswith("берекет") for value, _ in found)


def test_defined_short_form_is_propagated_only_when_it_abbreviates_the_name():
    # detection.v21: a short form defined in parentheses after a found name is protected wherever
    # it recurs; a role word or a form unrelated to the name is not.
    from privacyguard.detection import Detector
    from privacyguard.policies import PolicyEngine

    text = ("Plaintiff sued the Immigration and Naturalization Service (INS) and ТОО «Береке Агро» "
            "(далее — «Береке»).\nThe INS replied; Береке paid. INSIDE and INSURANCE stay.\n"
            "Acme Holdings, Inc. (the \"Company\") and Zeta Trading, Inc. (\"Omega\") signed; the Company "
            "and Omega agreed.")
    ir = local(text.encode("utf-8"), "txt")
    result = analyze_document(ir, access_granted=True, engine=PolicyEngine(Detector(ner_model=None)))
    found = [(element.segment.text[span.finding.start:span.finding.end], span.finding.rule_id)
             for element, (_, decision) in zip(ir.elements, result.decisions) for span in decision.spans]
    # detection.v33: an acronym defined after an organization head word is a document-level
    # organization of its own (`doc.acronym.v1`), so both "INS" occurrences may carry that rule.
    repeats = [value for value, rule in found if rule in {"doc.repeat.v1", "doc.acronym.v1"}]
    assert repeats.count("INS") == 2 and repeats.count("Береке") == 2
    assert not {"Company", "Omega", "INSIDE", "INSURANCE"} & {value for value, _ in found}


def test_short_form_check_needs_the_name_words_or_initials():
    from privacyguard.document_names import _short_form

    assert _short_form("United States Army Corps of Engineers", "Corps")
    assert _short_form("Great Lakes Dredge & Dock Company", "GLDD")
    assert _short_form("Joseph Marcello", "Marcello")
    assert not _short_form("Joseph Marcello", "Joseph Marcello")
    assert not _short_form("Acme Holdings, Inc.", "Company")
    assert not _short_form("Acme Holdings, Inc.", "AH Inc")
    assert not _short_form("Great Lakes Dredge & Dock Company", "gldd")


def test_worker_envelope_mutations_fail_without_content(monkeypatch):
    """Every inventory group must be a list even when all the other fields are well formed."""
    import privacyguard.ingestion as module

    sandbox = ParserSandbox("sha256:" + "0" * 64)
    wire = json.loads(json.dumps(extract(b"a,b\n", DocumentFormat.CSV, [None, ",", False])))
    for position in range(4):
        for bad in (None, True, 0, -1, 0.25, {}, {"private": 42}, "private", ["private"]):
            mutated = wire.copy()
            mutated[position] = bad
            raw = json.dumps(["ok", mutated]).encode()
            monkeypatch.setattr(module, "parse_isolated", lambda *args: raw)
            with pytest.raises(IngestionError, match="RESPONSE_INVALID") as failure:
                ingest_document(b"a,b\n", "csv", sandbox=sandbox)
            assert failure.value.__context__ is None and "private" not in str(failure.value)


def test_quoted_core_naming_a_place_is_not_propagated_onto_the_place():
    # detection.v34: «"Қарқаралы" ЖШС» repeats as «Қарқаралы» the company, but «Қарқаралы ауданының»
    # names the district.
    from privacyguard.detection import Detector
    from privacyguard.policies import PolicyEngine

    text = ("Жеткізуші \"Қарқаралы\" ЖШС тауар жеткізеді.\nТөлемді Қарқаралы уақтылы алады.\n"
            "Қарқаралы ауданының аумағында орналасқан.")
    ir = local(text.encode("utf-8"), "txt")
    result = analyze_document(ir, access_granted=True, engine=PolicyEngine(Detector(ner_model=None)))
    found = {(element.segment.text, element.segment.text[span.finding.start:span.finding.end], span.finding.rule_id)
             for element, (_, decision) in zip(ir.elements, result.decisions) for span in decision.spans}
    assert ("Төлемді Қарқаралы уақтылы алады.", "Қарқаралы", "doc.repeat.v1") in found
    assert not any(line.startswith("Қарқаралы ауданының") for line, _, _ in found)


def test_worker_escapes_xml_like_the_standard_library_without_network_modules():
    import subprocess
    import sys
    from xml.sax.saxutils import escape as standard

    from privacyguard._write_document import escape

    entities = {'"': "&quot;", "'": "&apos;", "\t": "&#9;", "\n": "&#10;", "\r": "&#13;"}
    for text in ("", "a & b < c > d", "&amp;\"'\t\r\n", "Әлия «🙂» &#10;", "]]>"):
        assert escape(text) == standard(text) and escape(text, entities) == standard(text, entities)
    loaded = subprocess.run([sys.executable, "-c", "import sys, privacyguard._parser_worker, privacyguard._write_document;"
                             "print(*sorted({'socket', 'ssl', 'http.client', 'zipfile'} & sys.modules.keys()))"],
                            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
                            capture_output=True, text=True, check=True)
    assert loaded.stdout.split() == []
