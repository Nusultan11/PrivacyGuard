import json
import os
import subprocess
import sys
from decimal import Decimal
from uuid import UUID

import pytest

from privacyguard._parser_worker import extract
from privacyguard.detection import DetectionContext
from privacyguard.document_ir import (
    MAX_INPUT, CoverageStatus, DocumentFormat, ElementType, IngestionError, Issue, ValueKind, decode_ir,
)
from privacyguard.ingestion import ParserSandbox, analyze_document, ingest_document
from privacyguard.policies import Action


def local(blob, format, *, encoding=None, delimiter=None, header=False):
    """Exercise parser semantics using only trusted, synthetic test bytes."""
    format = DocumentFormat(format)
    wire = json.loads(json.dumps(extract(blob, format, [encoding, delimiter, header])))
    return decode_ir(wire, "fictional-doc", 2, format)


def elements_by_path(ir):
    return {element.locator.path: element for element in ir.elements}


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
    assert "Heading1" in by_text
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


@pytest.mark.parametrize("format", ["docx", "xlsx"])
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


def test_excel_formula_cache_is_unverified(xlsx_bytes):
    ir = local(xlsx_bytes(cell='<c r="H2"><f t="shared" si="0">1+2</f><v>999</v></c>'), "xlsx")
    path = ("workbook", "sheet.1", "row.2", "cell.8")
    formula = elements_by_path(ir)[path]
    assert formula.kind is ValueKind.FORMULA and formula.decimal is None
    assert formula.segment.text == "1+2" and formula.lexical == "999"
    assert ir.coverage.status(path) is CoverageStatus.UNSUPPORTED
    assert ir.coverage.unsupported == ((path, Issue.FORMULA_UNVERIFIED),)
    assert not ir.complete


def test_excel_named_expression_and_default_hidden(xlsx_bytes):
    ir = local(xlsx_bytes(default_hidden=True, defined='<definedName name="Example">1+2</definedName>'), "xlsx")
    assert not ir.complete
    assert {code for _, code in ir.coverage.unsupported} == {Issue.FORMULA_UNVERIFIED}
    assert any(e.segment.text == "1+2" for e in ir.elements)
    assert elements_by_path(ir)[("workbook", "sheet.1", "row.1", "cell.1")].locator.hidden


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
    ("vector", Issue.PDF_FEATURE_UNSUPPORTED),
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
        f"sys.stdout.buffer.write({_sandbox.READY!r})\n"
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
        f"sys.stdout.buffer.write({_sandbox.READY!r} + b'reply')\n"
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


@pytest.fixture
def sandbox():
    config = os.environ.get("PRIVACYGUARD_TEST_IMAGE")
    if not config:
        pytest.skip("PRIVACYGUARD_TEST_IMAGE is required for real sandbox tests")
    return ParserSandbox(config)


@pytest.mark.parametrize("format", ["pdf", "docx", "xlsx", "csv"])
def test_real_sandbox_all_formats(sandbox, request, format):
    blob = b"column,value\nemail,contact@example.test\n" if format == "csv" else request.getfixturevalue(
        {"pdf": "pdf_bytes", "xlsx": "xlsx_bytes", "docx": "word_bytes"}[format]
    )()
    ident = UUID(int=123)
    ir = ingest_document(blob, format, sandbox=sandbox, document_id=ident, document_version=3)
    assert ir.complete, ir.coverage.unsupported
    assert ir.document_id == str(ident) and ir.document_version == 3
    assert any("contact@example.test" in element.segment.text for element in ir.elements)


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
    with pytest.raises(IngestionError, match="RESOURCE_LIMIT"):
        ingest_document(b"x" * 250_001, "csv", sandbox=sandbox, delimiter=",")
    partial = ingest_document(pdf_bytes(mode="mixed"), "pdf", sandbox=sandbox)
    assert not partial.complete
    assert any(code is Issue.PDF_MIXED_CONTENT for _, code in partial.coverage.unsupported)
    partial = ingest_document(xlsx_bytes(cell='<c r="H2"><f>1+2</f><v>9</v></c>'), "xlsx", sandbox=sandbox)
    assert not partial.complete
    assert any(code is Issue.FORMULA_UNVERIFIED for _, code in partial.coverage.unsupported)
    remaining = _sandbox._control(
        command, env, "ps", "-a", "--filter", "name=privacyguard-worker-", "--format", "{{.Names}}",
    ).decode("ascii").splitlines()
    assert names and names.isdisjoint(remaining)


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
