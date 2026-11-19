"""Release acceptance with synthetic canaries and the production worker boundary."""

import getpass
import json
import os
import warnings
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pymupdf
import pytest

from conftest import R, S, W, make_package, relationships
from privacyguard import cli, llm_gateway
from privacyguard.computation import Operation, TableSpec
from privacyguard.document_ir import DocumentFormat
from privacyguard.ingestion import ParserSandbox
from privacyguard.llm_gate import RIGHTS
from privacyguard.llm_gateway import ComputePlan, JobState, JobStatus, LLMGateway, ProviderGateway, Upload
from privacyguard.vault import Permission
from test_vault import TestKeyStore, enroll, make_scope, store


CONTACT = "boundary-marker@fixture.test"
PRIVATE = "Unapproved current draft"
NUMBERS = ("18317.125", "29326.375")
TOTAL = Decimal("47643.500")


@pytest.fixture
def offline_images():
    parser = os.environ.get("PRIVACYGUARD_TEST_IMAGE")
    provider = os.environ.get("PRIVACYGUARD_TEST_PROVIDER_IMAGE")
    if not parser or not provider:
        pytest.skip("Both immutable Docker image IDs are required")
    return ParserSandbox(parser), ProviderGateway(provider)


def fixture(kind, *, private=PRIVATE, contact=CONTACT):
    if kind is DocumentFormat.CSV:
        return f"{contact},{private}\nrecord A,{NUMBERS[0]}\nrecord B,{NUMBERS[1]}\n".encode(), (
            ("table", "row.2", "cell.2"), ("table", "row.3", "cell.2"),
        )
    if kind is DocumentFormat.PDF:
        with pymupdf.open() as document:
            page = document.new_page()
            embedded = not contact.isascii()
            if embedded:
                page.insert_font(fontname="pgembedded", fontbuffer=pymupdf.Font("cjk").buffer)
            page.insert_text((72, 80), contact, fontname="pgembedded" if embedded else "helv")
            for index, value in enumerate((private, *NUMBERS), 1):
                page.insert_text((72, 80 + 55 * index), value)
            if embedded:
                document.subset_fonts()
            return document.tobytes(), (("page.1", "block.3"), ("page.1", "block.4"))
    if kind is DocumentFormat.DOCX:
        name = "word/document.xml"
        paragraph = "<w:p><w:r><w:t>{}</w:t></w:r></w:p>"
        rows = "".join(f"<w:tr><w:tc>{paragraph.format(number)}</w:tc></w:tr>" for number in NUMBERS)
        blob = make_package({
            name: f'<w:document xmlns:w="{W}"><w:body>{paragraph.format(contact)}{paragraph.format(private)}'
                  f'<w:tbl>{rows}</w:tbl></w:body></w:document>',
        }, {name: "wordprocessingml.document.main+xml"}, name)
        return blob, tuple(
            ("part.4", "body", "item.3", "table", f"row.{row}", "cell.1", "item.1", "paragraph")
            for row in (1, 2)
        )
    main, sheet = "xl/workbook.xml", "xl/worksheets/sheet1.xml"
    blob = make_package({
        main: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
              '<sheet name="Fixture" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", "")),
        sheet: f'<worksheet xmlns="{S}"><sheetData>'
               f'<row r="1"><c r="A1" t="inlineStr"><is><t>{contact}</t></is></c>'
               f'<c r="B1" t="inlineStr"><is><t>{private}</t></is></c></row>'
               f'<row r="2"><c r="B2"><v>{NUMBERS[0]}</v></c></row>'
               f'<row r="3"><c r="B3"><v>{NUMBERS[1]}</v></c></row>'
               '</sheetData></worksheet>',
    }, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml"}, main)
    return blob, tuple(("workbook", "sheet.1", f"row.{row}", "cell.2") for row in (2, 3))


@pytest.mark.parametrize(("kind", "question", "public"), [
    (DocumentFormat.PDF, "Summarize the document", True),
    (DocumentFormat.DOCX, "Кратко опиши документ", True),
    (DocumentFormat.XLSX, "Құжатты қысқаша сипатта", True),
    (DocumentFormat.CSV, "A private question with no approved intent", False),
])
def test_closed_projection_and_local_oracle_across_formats(
    store, offline_images, monkeypatch, caplog, kind, question, public,
):
    authority, vault, _, keys = store
    scope = make_scope()
    context = enroll(authority, scope, RIGHTS | Permission.RESTORE | Permission.COMPUTE)
    sandbox, provider = offline_images
    gateway = LLMGateway(vault, sandbox, provider)
    captures = []
    real_worker = llm_gateway.run_isolated

    def capture(image, header, body, **options):
        captures.append((image, header, body, options["networked"]))
        return real_worker(image, header, body, **options)

    monkeypatch.setattr(llm_gateway, "run_isolated", capture)
    blob, paths = fixture(kind)
    table = TableSpec(paths, frozenset({Operation.SUM}), release_approved=True)
    job = uuid4().hex
    upload = Upload(blob, kind, question, compute=ComputePlan(table, Operation.SUM))
    assert gateway.submit(job, scope, context, upload).state is JobState.RECEIVED
    outcome = gateway.run(job, scope, context)
    assert outcome == JobStatus(JobState.SUCCEEDED)
    assert len(captures) == 2
    for index, (image, header, body, networked) in enumerate(captures, 1):
        assert (image, header, networked) == (provider.image_id, b"", False)
        request = json.loads(body)
        assert set(request) == {"purpose", "round", "question", "document", "tool", "tool_receipt"}
        assert request["purpose"] == "document_qa"
        assert request["round"] == index
        assert request["question"] == (question if public else None)
        assert request["tool"] == ("sum" if index == 1 else None)
        assert request["tool_receipt"] == (None if index == 1 else "accepted")
        assert request["document"].count([{"ref": 1}]) == 1
        assert all(field in ([{"ref": 1}], [{"mask": True}]) for field in request["document"])
        for secret in (CONTACT, PRIVATE, *NUMBERS, str(TOTAL), scope.document_id, scope.session_id):
            assert secret.encode() not in body
            assert secret not in caplog.text
        assert all(key not in body and key.hex().encode() not in body for key in keys.values.values())
    masked = gateway.result(job, scope, context)
    plain = gateway.result(job, scope, context, restore=True)
    prefix = "Approved document summary: " if public else "Available document values: "
    assert masked.text == f"{prefix}[REF]"
    assert masked.computation is None
    assert plain.text == f"{prefix}{CONTACT}"
    assert plain.computation.value == TOTAL


@pytest.mark.parametrize("kind", list(DocumentFormat))
def test_normalized_contact_round_trips_original_across_formats(store, offline_images, kind):
    authority, vault, _, _ = store
    scope = make_scope()
    context = enroll(authority, scope, RIGHTS | Permission.RESTORE)
    gateway = LLMGateway(vault, *offline_images)
    contact = "local-part＠fixture.test"
    blob, _ = fixture(kind, contact=contact)
    job = uuid4().hex
    gateway.submit(job, scope, context, Upload(blob, kind, "Summarize the document"))
    assert gateway.run(job, scope, context) == JobStatus(JobState.SUCCEEDED)
    assert gateway.result(job, scope, context).text == "Approved document summary: [REF]"
    assert gateway.result(job, scope, context, restore=True).text == f"Approved document summary: {contact}"


@pytest.mark.parametrize("kind", list(DocumentFormat))
def test_canonical_contacts_restore_original_but_spaced_contacts_are_masked(
    store, offline_images, monkeypatch, kind,
):
    authority, vault, _, _ = store
    scope = make_scope()
    context = enroll(authority, scope, RIGHTS | Permission.RESTORE)
    gateway = LLMGateway(vault, *offline_images)
    canonical = "re\u0301sume\u0301@fixture.test"
    spaced = "draft . notes @ fixture . test"
    blob, _ = fixture(kind, contact=canonical, private=spaced)
    captures = []
    real_worker = llm_gateway.run_isolated

    def capture(image, header, body, **options):
        captures.append(body)
        return real_worker(image, header, body, **options)

    monkeypatch.setattr(llm_gateway, "run_isolated", capture)
    job = uuid4().hex
    gateway.submit(job, scope, context, Upload(blob, kind, "Summarize the document"))
    assert gateway.run(job, scope, context) == JobStatus(JobState.SUCCEEDED)
    payload, = captures
    request = json.loads(payload)
    assert request["question"] == "Summarize the document"
    assert request["document"].count([{"ref": 1}]) == 1
    assert request["document"].count([{"mask": True}]) >= 1
    assert all(value.encode() not in payload for value in (canonical, spaced, *NUMBERS))
    assert gateway.result(job, scope, context, restore=True).text == f"Approved document summary: {canonical}"


@pytest.mark.parametrize(("kind", "code"), [
    (DocumentFormat.PDF, "COVERAGE_INCOMPLETE"),
    (DocumentFormat.DOCX, "COVERAGE_INCOMPLETE"),
    (DocumentFormat.XLSX, "COVERAGE_INCOMPLETE"),
    (DocumentFormat.CSV, "ENCODING_INVALID"),
])
def test_unverified_inputs_stop_before_provider(
    store, offline_images, monkeypatch, pdf_bytes, word_bytes, xlsx_bytes, kind, code,
):
    authority, vault, _, _ = store
    scope = make_scope()
    context = enroll(authority, scope, RIGHTS)
    blobs = {
        DocumentFormat.PDF: lambda: pdf_bytes(mode="scan"),
        DocumentFormat.DOCX: lambda: word_bytes(unknown={"word/comments.xml": "<hidden/>"}),
        DocumentFormat.XLSX: lambda: xlsx_bytes(cell='<c r="H2"><f>1+2</f><v>9</v></c>'),
        DocumentFormat.CSV: lambda: b"sample,\xff",
    }

    def unexpected_exchange(*args):
        pytest.fail("Provider invoked for an unverified document")

    monkeypatch.setattr(ProviderGateway, "_exchange", unexpected_exchange)
    gateway = LLMGateway(vault, *offline_images)
    job = uuid4().hex
    upload = Upload(blobs[kind](), kind, "Summarize the document")
    assert gateway.submit(job, scope, context, upload).state is JobState.RECEIVED
    assert gateway.run(job, scope, context) == JobStatus(JobState.BLOCKED, code)
    assert not gateway._gate.verify_reservation(scope, context, job, 1)


@pytest.mark.parametrize("failure", ["echo", "worker"])
def test_cli_fails_without_echo_or_raw_worker_errors(tmp_path, monkeypatch, capsys, failure):
    image = "sha256:" + "1" * 64
    source = tmp_path / "synthetic.csv"
    source.write_text(f"{CONTACT},fixture\n", encoding="utf-8")
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(cli.sys, "argv", [
        "privacyguard-chat", str(source), "--format", "csv", "--vault", str(tmp_path),
        "--parser-image", image, "--provider-image", image,
    ])
    monkeypatch.setattr(cli, "WindowsKeyStore", lambda _: TestKeyStore())

    def read_question(prompt):
        if failure == "echo":
            warnings.warn(CONTACT, getpass.GetPassWarning)
        return CONTACT

    def fail_worker(*args):
        raise RuntimeError(CONTACT)

    monkeypatch.setattr(cli.getpass, "getpass", read_question)
    monkeypatch.setattr(cli.LLMGateway, "run", fail_worker)
    assert cli.main() == 1
    captured = capsys.readouterr()
    expected = "INTERACTIVE_SESSION_REQUIRED" if failure == "echo" else "LOCAL_OPERATION_FAILED"
    assert captured.err.strip() == expected
    assert CONTACT not in captured.out + captured.err


def test_cli_refuses_unqualified_https_before_opening_local_inputs(tmp_path, monkeypatch, capsys):
    image = "sha256:" + "1" * 64
    paths = [tmp_path / name for name in ("document.csv", "vault", "policy.json")]
    monkeypatch.setattr(cli.sys, "argv", [
        "privacyguard-chat", str(paths[0]), "--format", "csv", "--vault", str(paths[1]),
        "--parser-image", image, "--provider-image", image, "--https", "--policy", str(paths[2]),
    ])
    assert cli.main() == 1
    assert capsys.readouterr().err.strip() == "ROUTE_UNQUALIFIED"
