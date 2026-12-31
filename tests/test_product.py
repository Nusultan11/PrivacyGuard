"""Product scenarios: analyse, review, protect, verify, restore, history, local window API.

Document bytes are synthetic fixtures for functional checks only. Quality is measured
separately on real datasets (evaluation/real_data.py).
"""

import http.client
import io
import json
import os
import re
import socket
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pymupdf
import pytest

from conftest import (
    R, S, SEALER, TEXT, W, MemoryKeys, call, inprocess_parse, make_package, make_pptx, marker, relationships, serve, unmarked, values,
    wait,
)
from privacyguard import ingestion
from privacyguard._write_document import write_document as worker_write
from privacyguard.categories import CATEGORIES
from privacyguard.detection import Detector
from privacyguard.document_ir import DocumentFormat, IngestionError, Issue
from privacyguard.protection import LABEL, ProtectionError, Workspace
from privacyguard.segments import Segment


def docx_bytes(paragraphs, *, core_author="Автор Документа"):
    main = "word/document.xml"
    body = "".join(paragraphs)
    parts = {main: f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>'}
    blob = make_package(parts, {main: "wordprocessingml.document.main+xml"}, main)
    if core_author is None:
        return blob
    source = zipfile.ZipFile(io.BytesIO(blob))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "docProps/core.xml":
                data = data.replace(b"</cp:coreProperties>",
                                    f'<dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">{core_author}'
                                    "</dc:creator></cp:coreProperties>".encode())
            target.writestr(info, data)
    return output.getvalue()


def run(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def xlsx_bytes():
    main, sheet, shared = "xl/workbook.xml", "xl/worksheets/sheet1.xml", "xl/sharedStrings.xml"
    parts = {
        main: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="Клиенты" sheetId="1" r:id="rId1"/>'
              "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", ""),
                                                     ("rId3", "sharedStrings", "sharedStrings.xml", "")),
        shared: f'<sst xmlns="{S}"><si><t>ФИО</t></si><si><t>Телефон</t></si>'
                "<si><t>Почта: aigerim.saparova@example.kz</t></si><si><t>Карта</t></si></sst>",
        sheet: f'<worksheet xmlns="{S}"><sheetData>'
               '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>3</v></c></row>'
               '<row r="2"><c r="A2" t="inlineStr"><is><t>Сапарова Айгерим</t></is></c>'
               '<c r="B2" t="inlineStr"><is><t>+7 701 555 01 19</t></is></c><c r="C2"><v>4111111111111111</v></c></row>'
               '<row r="3"><c r="A3" t="s"><v>2</v></c><c r="E3"><v>123.45</v></c></row>'
               '<row r="4"><c r="A4" t="s"><v>2</v></c></row></sheetData></worksheet>',
    }
    return make_package(parts, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml",
                                shared: "spreadsheetml.sharedStrings+xml"}, main)


def formula_xlsx(*, calculation='<calcPr calcId="191029"/>', formula='CONCATENATE("Почта: ","aigerim.saparova@example.kz")'):
    """A workbook shaped like Excel's own: shared strings, cached results, calculation chain, saved-from folder."""
    main, sheet, shared, chain = ("xl/workbook.xml", "xl/worksheets/sheet1.xml", "xl/sharedStrings.xml",
                                  "xl/calcChain.xml")
    ac = "http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac"
    mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
    parts = {
        main: f'<workbook xmlns="{S}" xmlns:r="{R}" xmlns:mc="{mc}"><mc:AlternateContent><mc:Choice Requires="x15">'
              f'<x15ac:absPath xmlns:x15ac="{ac}" url="C:\\Users\\Айгерим\\Documents\\"/></mc:Choice>'
              '</mc:AlternateContent><sheets><sheet name="Клиенты" sheetId="1" r:id="rId1"/></sheets>'
              f'<definedNames><definedName name="Итого">Клиенты!$C$2</definedName></definedNames>{calculation}'
              '</workbook>',
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", ""),
                                                     ("rId2", "sharedStrings", "sharedStrings.xml", ""),
                                                     ("rId3", "calcChain", "calcChain.xml", "")),
        shared: f'<sst xmlns="{S}"><si><t>ФИО</t></si><si><t>Сапарова Айгерим</t></si><si><t>Итог</t></si></sst>',
        sheet: f'<worksheet xmlns="{S}"><sheetData>'
               '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>2</v></c></row>'
               '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>1500.25</v></c>'
               f'<c r="C2"><f>B2*2</f><v>3000.5</v></c><c r="D2" t="str"><f>{formula}</f>'
               '<v>Почта: aigerim.saparova@example.kz</v></c>'
               '<c r="E2" t="str"><f>A2&amp;" (клиент)"</f><v>Сапарова Айгерим (клиент)</v></c></row>'
               '</sheetData></worksheet>',
        chain: f'<calcChain xmlns="{S}"><c r="C2" i="1"/><c r="D2"/><c r="E2"/></calcChain>',
    }
    return make_package(parts, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml",
                                shared: "spreadsheetml.sharedStrings+xml", chain: "spreadsheetml.calcChain+xml"}, main)


def pdf_bytes(*lines):
    with pymupdf.open() as document:
        page = document.new_page()
        for index, line in enumerate(lines):
            page.insert_text((72, 80 + 30 * index), line)
        return document.tobytes()


# Detection through Presidio -----------------------------------------------------

def test_presidio_predefined_recognizers_validate_checksums():
    detector = Detector()
    found = {(f.entity_type, f.validation.value) for f in detector.detect(Segment("s", (
        "Карта 4111 1111 1111 1111, неверная 4111 1111 1111 1112, счёт DE89 3704 0044 0532 0130 00, "
        "BTC 1BoatSLRHtKNngkdXEeobR76b53LETtpyT, сервер 192.168.1.10")))}
    assert ("CREDIT_CARD", "checksum_valid") in found
    assert ("IBAN_CODE", "checksum_valid") in found
    assert ("CRYPTO", "checksum_valid") in found
    assert ("IP_ADDRESS", "format_only") in found
    cards = [f for f in detector.detect(Segment("s", "4111 1111 1111 1112")) if f.entity_type == "CREDIT_CARD"]
    assert not cards
    report = detector.scan(Segment("s", "нет данных"))
    assert {"presidio.credit_card.v1", "presidio.iban.v1", "presidio.crypto.v1", "presidio.ip.v1"} <= report.rules_run


def test_every_detected_category_has_a_plain_name():
    from privacyguard.detection import PRESIDIO_RULES
    from privacyguard.detection_context import CONTEXT_RULES
    from privacyguard.detection_prose import PROSE_RULES
    from privacyguard.detection_rules import BASE_RULES

    for rule in BASE_RULES + CONTEXT_RULES + PROSE_RULES + PRESIDIO_RULES:
        assert rule.entity_type in CATEGORIES
    assert all(item.label and item.tag for item in CATEGORIES.values())


# Protection end to end ---------------------------------------------------------

def test_text_protect_and_restore_round_trip(workspace):
    session = workspace.analyze("NUL.Құпия-Секрет-only.TXT", TEXT.encode())
    categories = {item.entity_type for item in session.items.values()}
    assert {"PHONE_NUMBER", "EMAIL_ADDRESS", "IBAN_CODE", "CREDIT_CARD"} <= categories
    output = workspace.protect(session.session_id, reversible=True)
    protected = output.content.decode()
    for secret in ("+7 701 555 01 19", "aigerim.saparova@example.kz", "KZ86125KZT5004100100", "4111 1111 1111 1111"):
        assert secret not in protected
    assert "[ТЕЛЕФОН-1]" in unmarked(protected) and output.record_id
    restored = workspace.restore(output.name, output.content)
    assert restored.content == TEXT.encode()
    assert re.fullmatch(r"PG-[0-9a-f]{32} \(защищено\)\.txt", output.name)
    assert re.fullmatch(r"PG-[0-9a-f]{32} \(восстановлено\)\.txt", restored.name)
    assert output.name[:35] != restored.name[:35]
    mark = marker(protected)
    # The record is found from the labels' own marker; no record has to be chosen.
    text, count = workspace.restore_text(f"Звоните [ТЕЛЕФОН-1{mark}], пишите [ПОЧТА-1{mark}]")
    assert text == "Звоните +7 701 555 01 19, пишите aigerim.saparova@example.kz" and count == 2


def test_irreversible_mode_stores_nothing(workspace):
    session = workspace.analyze("note.txt", TEXT.encode())
    output = workspace.protect(session.session_id, reversible=False)
    assert output.record_id is None and workspace.history() == []
    # The copy carries a marker of its own, listed as protected without return (BUG-008).
    assert "[КАРТА-1]" in unmarked(output.content.decode()) and marker(output.content.decode())


def test_nothing_to_protect_keeps_no_restore_record(workspace):
    session = workspace.analyze("plain.txt", "Отчёт о погоде на завтра.".encode())
    output = workspace.protect(session.session_id, reversible=True)
    assert output.content == "Отчёт о погоде на завтра.".encode()
    assert output.record_id is None and workspace.history() == []
    assert output.summary["total"] == 0 and not output.summary["reversible"]
    assert not output.summary["metadata_cleared"]


def test_review_keep_add_and_locked(workspace):
    session = workspace.analyze("note.txt", TEXT.encode())
    phone = next(item for item in session.items.values() if item.entity_type == "PHONE_NUMBER")
    card = next(item for item in session.items.values() if item.entity_type == "CREDIT_CARD")
    with pytest.raises(ProtectionError) as locked:
        workspace.protect(session.session_id, kept=frozenset({card.item_id}))
    assert locked.value.code == "REVIEW_LOCKED"
    manual = workspace.add_manual(session.session_id, "Менеджер", "SENSITIVE_OTHER")
    with pytest.raises(ProtectionError) as overlap:
        workspace.add_manual(session.session_id, "example.kz", "SENSITIVE_OTHER")
    assert overlap.value.code == "REVIEW_OVERLAP"
    with pytest.raises(ProtectionError) as missing:
        workspace.add_manual(session.session_id, "нет такого текста", "PERSON")
    assert missing.value.code == "MANUAL_NOT_FOUND"
    output = workspace.protect(session.session_id, kept=frozenset({phone.item_id}), reversible=True)
    text = output.content.decode()
    assert "+7 701 555 01 19" in text and "Айгерим Сапарова" not in text and "[ИМЯ-1]" in unmarked(text)
    assert "Менеджер" not in text and "[СКРЫТО-1]" in unmarked(text)
    assert output.summary["kept"] == 1 and manual.item_id
    assert workspace.restore(output.name, output.content).content == TEXT.encode()


def test_manual_mark_limit_leaves_review_intact(workspace, monkeypatch):
    from privacyguard import protection

    monkeypatch.setattr(protection, "MAX_ITEMS", 2)
    session = workspace.analyze_text("alpha alpha beta")
    mark = workspace.add_manual(session.session_id, "alpha", "SENSITIVE_OTHER")
    assert len(mark.occurrences) == 2
    with pytest.raises(ProtectionError, match="RESOURCE_LIMIT"):
        workspace.add_manual(session.session_id, "beta", "SENSITIVE_OTHER")
    assert tuple(item for item in workspace.review_items(session) if item.manual) == (mark,)


def _long_label_round_trip(workspace, length):
    value = "ә" * length
    text = f"({value}) / ({value})"
    session = workspace.analyze_text(text)
    workspace.add_manual(session.session_id, value, "ORGANIZATION")
    output = workspace.protect(session.session_id)
    assert value not in output.content.decode()
    restored = workspace.restore(output.name, output.content)
    assert restored.content == text.encode()
    assert restored.summary["restored"] == 2


@pytest.mark.parametrize("length", [200, 201, 216, 400, 500])
def test_long_label_counts_occurrences_not_writer_edits(workspace, length):
    _long_label_round_trip(workspace, length)


def test_oversized_restoration_is_rejected_before_history_commit(workspace, monkeypatch):
    from privacyguard import protection

    value = "ә" * 216
    session = workspace.analyze_text(value)
    workspace.add_manual(session.session_id, value, "ORGANIZATION")
    monkeypatch.setattr(protection, "MAX_REPLACEMENT", 1)
    with pytest.raises(ProtectionError, match="RESOURCE_LIMIT") as error:
        workspace.protect(session.session_id)
    assert value not in str(error.value)
    with pytest.raises(ProtectionError, match="RESOURCE_LIMIT"):
        list(protection._restore_edits(0, 2, value))


@pytest.mark.docker_worker
def test_long_label_docker_round_trip(tmp_path, sandbox):
    _long_label_round_trip(Workspace(tmp_path, sandbox, key_store=MemoryKeys(), sealer=SEALER), 216)


def test_csv_preserves_quoting_and_encoding(workspace):
    blob = ("name;phone\r\nАйгерим Сапарова;+7 701 555 01 19\r\n\"Жанна; Ли\";a.b@example.kz\r\n").encode("cp1251")
    session = workspace.analyze("table.csv", blob)
    assert session.notes == ("ENCODING_CP1251",)
    output = workspace.protect(session.session_id)
    assert unmarked(output.content.decode("cp1251")) == "name;phone\r\n[ИМЯ-1];[ТЕЛЕФОН-1]\r\n\"[ИМЯ-2]\";[ПОЧТА-1]\r\n"
    assert workspace.restore(output.name, output.content).content == blob


def test_kazakh_names_from_the_model_are_reviewed_protected_and_restored(workspace):
    text = "Келісімшартқа директор Ерлан Сапаров қол қойды.\nАйгерім Сейітованың өтініші қаралды.\n"
    session = workspace.analyze_text(text)
    people = {item.value: item for item in session.items.values() if item.entity_type == "PERSON"}
    assert {"Ерлан Сапаров", "Айгерім Сейітованың"} <= people.keys()
    assert all(item.source == "detector" and item.confidence == "medium" for item in people.values())
    kept = people["Айгерім Сейітованың"].item_id
    output = workspace.protect(session.session_id, kept=frozenset({kept}))
    protected = output.content.decode()
    assert "Ерлан Сапаров" not in protected and "[ИМЯ-1]" in unmarked(protected)
    assert "Айгерім Сейітованың" in protected
    assert workspace.restore(output.name, output.content).content == text.encode()


def test_column_header_suggests_cells_for_review(workspace):
    blob = "ФИО;Город\r\nКлиент-42;Алматы\r\n".encode("utf-8")
    session = workspace.analyze("people.csv", blob)
    suggested = [item for item in session.items.values() if item.source == "column"]
    assert [(item.entity_type, item.value) for item in suggested] == [("PERSON", "Клиент-42")]
    kept = workspace.protect(session.session_id, kept=frozenset({suggested[0].item_id})).content.decode()
    assert "Клиент-42" in kept
    session = workspace.analyze("people.csv", blob)
    assert "[ИМЯ-1]" in unmarked(workspace.protect(session.session_id).content.decode())


def test_docx_keeps_markup_and_clears_author(workspace):
    blob = docx_bytes([
        run("Телефон: +7 701 555 01 19"),
        '<w:p><w:r><w:t xml:space="preserve">Почта: aigerim.</w:t></w:r>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>saparova@example.kz</w:t></w:r></w:p>',
    ])
    session = workspace.analyze("letter.docx", blob)
    output = workspace.protect(session.session_id)
    result = unmarked(values(workspace, output.content, "letter.docx"))
    assert "Телефон: [ТЕЛЕФОН-1]" in result.values() and "Почта: [ПОЧТА-1]" in result.values()
    assert "Автор Документа" not in output.content.decode("latin-1") and output.summary["metadata_cleared"]
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        document = archive.read("word/document.xml").decode()
    assert "<w:b/>" in document and "saparova" not in document
    restored = values(workspace, workspace.restore(output.name, output.content).content, "letter.docx")
    assert "Почта: aigerim.saparova@example.kz" in restored.values()


def test_repeated_column_suggestions_keep_order_and_expand_each_shared_value_once():
    from types import SimpleNamespace
    from privacyguard.document_ir import DocumentElement, Locator, ValueKind
    from privacyguard.protection import _column_hints

    def cell(path, text):
        return DocumentElement(Locator(path), ValueKind.TEXT, Segment("s", text))

    shared = ("workbook", "string.1")
    rows = [("workbook", "sheet.1", f"row.{i}", "cell.1") for i in range(1, 1002)]
    extra = ("workbook", "sheet.1", "row.2", "cell.2")
    elements = [cell(shared, "Sample"), cell(rows[0], "ФИО"),
                *(cell(path, "Sample") for path in rows[1:]), cell(extra, "Sample")]
    items = {}
    _column_hints(SimpleNamespace(elements=elements), items)
    assert items["c1"].occurrences == [(path, 0, 6) for path in [*rows[1:], shared, extra]]


def test_xlsx_shared_strings_numbers_and_header_hints(workspace):
    session = workspace.analyze("book.xlsx", xlsx_bytes())
    email = next(item for item in session.items.values() if item.entity_type == "EMAIL_ADDRESS")
    assert len(email.occurrences) == 3  # The shared string and both cells that use it.
    output = workspace.protect(session.session_id)
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        joined = b"".join(archive.read(name) for name in archive.namelist()).decode()
    for secret in ("aigerim.saparova", "4111111111111111", "+7 701 555 01 19", "Сапарова Айгерим"):
        assert secret not in joined
    assert "123.45" in joined
    restored = values(workspace, workspace.restore(output.name, output.content).content, "book.xlsx")
    assert "4111111111111111" in restored.values() and "Сапарова Айгерим" in restored.values()


def test_pdf_redaction_removes_text_and_is_final(workspace):
    blob = pdf_bytes("Contact: contact@example.test", "Card 4111 1111 1111 1111")
    session = workspace.analyze("scan.pdf", blob)
    output = workspace.protect(session.session_id, reversible=True)
    assert output.record_id is None and output.summary["reversible"] is False
    text = "".join(pymupdf.open(stream=output.content)[0].get_text().split())
    assert "contact@example.test" not in text and "4111" not in text and "Contact:" in text


def test_incomplete_document_gives_only_checked_text(workspace):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 80), "Contact: contact@example.test")
        page.draw_circle((110, 120), 20)
        blob = document.tobytes()
    session = workspace.analyze("drawing.pdf", blob)
    assert not session.complete and session.issues
    output = workspace.protect(session.session_id, reversible=True)
    assert output.name.endswith(".txt") and output.summary["text_only"] and output.record_id is None
    assert "contact@example.test" not in output.content.decode() and "[ПОЧТА-1]" in unmarked(output.content.decode())


@pytest.mark.parametrize("code", ["DETECTION_TIMEOUT", "COVERAGE_INCOMPLETE"])
def test_detection_failure_in_incomplete_document_is_not_hidden(workspace, monkeypatch, code):
    # A coverage gap allows a reviewed text export; a failed scan of a readable element must not
    # pass as "nothing found" behind it (PR-07).
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 80), "Contact: contact@example.test")
        page.draw_circle((110, 120), 20)
        blob = document.tobytes()
    scan = Detector.scan

    def failing(self, segment, **kwargs):
        if "contact@" in segment.text:
            from privacyguard.detection import DetectionError

            raise DetectionError(code)
        return scan(self, segment, **kwargs)

    monkeypatch.setattr(Detector, "scan", failing)
    with pytest.raises(ProtectionError) as error:
        workspace.analyze("drawing.pdf", blob)
    assert error.value.code == code


def test_prefetch_failure_blocks_review_without_exposing_input(workspace, monkeypatch):
    def fail(self, segments):
        raise RuntimeError(segments[0].text)

    monkeypatch.setattr(Detector, "prefetch", fail)
    with pytest.raises(ProtectionError) as error:
        workspace.analyze_text("Private fragment")
    assert error.value.code == "COVERAGE_INCOMPLETE"
    assert "Private fragment" not in repr(error.value)
    from privacyguard.messages import explain

    for language in ("kk", "ru", "en"):
        assert "TXT" not in explain(error.value.code, language).action


def test_writer_tampering_is_caught(workspace, monkeypatch):
    session = workspace.analyze("note.txt", TEXT.encode())
    original = ingestion.parse_isolated

    def tamper(sandbox, header, blob):
        raw = original(sandbox, header, blob)
        if not header.startswith(b'["write"'):
            return raw
        return re.sub("\\[ТЕЛЕФОН-1(?:#[0-9a-f]{16})?\\]".encode(), b"+7 701 555 01 19 ", raw)

    monkeypatch.setattr(ingestion, "parse_isolated", tamper)
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code in ("OUTPUT_UNVERIFIED", "RESPONSE_INVALID")
    assert workspace.history() == []
    assert workspace._authority.purge_expired() > 0  # The failed protection tombstoned the reserved scope.


def test_unchanged_original_format_requires_independent_verification(workspace, monkeypatch):
    session = workspace.analyze_text("plain text")

    def reject_verification(*_args):
        raise IngestionError(Issue.PARSER_FAILED)

    monkeypatch.setattr(ingestion, "parse_isolated", reject_verification)
    with pytest.raises(ProtectionError, match="PARSER_FAILED"):
        workspace.protect(session.session_id, reversible=False)


@pytest.mark.parametrize("published", [False, True])
def test_history_seal_failure_revokes_unpublished_scope(workspace, monkeypatch, published):
    session = workspace.analyze_text(TEXT)
    seal, calls = workspace._history._seal, []

    def unavailable(payload):
        calls.append(payload)
        if published and len(calls) == 1:
            return seal(payload)  # The scope is remembered; only publishing the record fails.
        raise OSError("synthetic private details")

    monkeypatch.setattr(workspace._history, "_seal", unavailable)
    with pytest.raises(ProtectionError, match="^VAULT_UNAVAILABLE$"):
        workspace.protect(session.session_id)
    assert workspace.history() == []
    # Values written before the failure are removed; without a remembered scope none are written.
    assert (workspace._authority.purge_expired() > 0) == published


def test_label_collision_uses_suffix(workspace):
    blob = "Шаблон [ИМЯ-1]\nТелефон: +7 701 555 01 19".encode()
    session = workspace.analyze("note.txt", blob)
    output = workspace.protect(session.session_id)
    labels = [match[0] for match in LABEL.finditer(output.content.decode())]
    assert "[ИМЯ-1]" in labels and any("#" in label for label in labels)
    assert workspace.restore(output.name, output.content).content == blob


def test_forget_fails_closed_when_the_scope_cannot_be_tombstoned(workspace, monkeypatch):
    from privacyguard.vault import VaultError

    session = workspace.analyze("note.txt", TEXT.encode())
    output = workspace.protect(session.session_id)

    def unavailable(*_args):
        raise VaultError("VAULT_UNAVAILABLE")

    with monkeypatch.context() as patch:
        patch.setattr(workspace._authority, "delete", unavailable)
        with pytest.raises(ProtectionError) as error:
            workspace.forget(output.record_id)
    assert error.value.code == "VAULT_UNAVAILABLE"
    assert [record["id"] for record in workspace.history()] == [output.record_id]
    workspace.forget(output.record_id)
    assert workspace.history() == []


def test_forget_makes_restore_impossible(workspace):
    session = workspace.analyze("note.txt", TEXT.encode())
    output = workspace.protect(session.session_id)
    workspace.forget(output.record_id)
    with pytest.raises(ProtectionError) as error:
        workspace.restore(output.name, output.content)
    assert error.value.code == "RESTORE_NOT_FOUND"
    with pytest.raises(ProtectionError):
        workspace.restore_text("[ТЕЛЕФОН-1]", output.record_id)


def test_forget_can_retry_after_history_write_fails(workspace, monkeypatch):
    session = workspace.analyze_text(TEXT)
    output = workspace.protect(session.session_id)

    def unavailable(_record):
        raise ProtectionError("VAULT_UNAVAILABLE")

    with monkeypatch.context() as patch:
        patch.setattr(workspace._history, "remove", unavailable)
        with pytest.raises(ProtectionError, match="VAULT_UNAVAILABLE"):
            workspace.forget(output.record_id)
    with pytest.raises(ProtectionError, match="AUTH_SCOPE_INVALID"):
        workspace.restore_text(output.content.decode(), output.record_id)
    workspace.forget(output.record_id)
    assert workspace.history() == []


@pytest.mark.parametrize(("name", "blob", "code"), [
    ("scan.jpg", b"\xff\xd8", "IMAGE_UNSUPPORTED"),
    ("photo.PNG", b"\x89PNG", "IMAGE_UNSUPPORTED"),
    ("notes.odt", b"PK\x03\x04", "FILE_TYPE_UNSUPPORTED"),
    ("old.doc", b"\xd0\xcf\x11\xe0", "FILE_TYPE_UNSUPPORTED"),
    ("old.ppt", b"\xd0\xcf\x11\xe0", "FILE_TYPE_UNSUPPORTED"),
    ("renamed.pptx", b"\xd0\xcf\x11\xe0legacy", "OFFICE_ENCRYPTED_OR_LEGACY"),
    ("renamed.docx", b"\xd0\xcf\x11\xe0legacy", "OFFICE_ENCRYPTED_OR_LEGACY"),
    ("fake.pdf", b"not a pdf", "FORMAT_INVALID"),
    ("empty.txt", b"", "INPUT_INVALID"),
    ("huge.txt", b"a" * (16 * 1024 * 1024 + 1), "RESOURCE_LIMIT"),
    ("broken.csv", b'a,b\n"x,1\n', "CSV_STRUCTURE_INVALID"),
])
def test_rejected_inputs_have_plain_codes(workspace, name, blob, code):
    with pytest.raises(ProtectionError) as error:
        workspace.analyze(name, blob)
    assert error.value.code == code
    from privacyguard.messages import explain

    assert explain(code).title != explain("UNKNOWN").title or code == "RESPONSE_INVALID"


def test_vault_files_hold_no_plain_values(workspace, tmp_path):
    session = workspace.analyze("note.txt", TEXT.encode())
    workspace.protect(session.session_id)
    raw = b"".join(path.read_bytes() for path in (tmp_path / "vault").rglob("*") if path.is_file())
    for secret in ("+7 701 555 01 19", "aigerim.saparova", "KZ86125KZT5004100100"):
        assert secret.encode() not in raw and secret.encode("utf-16-le") not in raw


def test_writer_refuses_unknown_paths_and_unsupported_nodes():
    blob = "строка\n".encode()
    with pytest.raises(IngestionError) as error:
        worker_write(blob, DocumentFormat.TEXT, [None, None, False], [[["body", "paragraph.9"], [[0, 1, "x"]]]])
    assert error.value.code is Issue.INPUT_INVALID
    docx = docx_bytes([run("x")], core_author=None)
    with pytest.raises(IngestionError) as error:
        worker_write(docx, DocumentFormat.DOCX, [None, None, False], [[["part.3", "part_name"], [[0, 1, "x"]]]])
    assert error.value.code in (Issue.OUTPUT_UNSUPPORTED, Issue.INPUT_INVALID)


# Local window API ---------------------------------------------------------------

def test_window_api_requires_token_host_and_origin(server):
    base, state = server
    assert call(base, "GET", "/api/history")[0] == 401
    assert call(base, "GET", "/api/history", token="wrong")[0] == 401
    assert call(base, "GET", "/api/history", token=state.token, headers={"Host": "evil.test"})[0] == 403
    assert call(base, "POST", "/api/analyze-text", b"{}", token=state.token,
                headers={"Origin": "http://evil.test"})[0] == 403
    status, headers, body = call(base, "GET", "/")
    assert status == 200 and b"PrivacyGuard" in body
    assert headers["Cache-Control"] == "no-store" and "default-src 'none'" in headers["Content-Security-Policy"]


@pytest.mark.parametrize("path,status", [("/", 200), ("/api/history", 401)])
def test_window_privacy_headers_apply_to_pages_and_denials(server, path, status):
    base, _ = server
    actual, headers, _ = call(base, "GET", path)
    assert actual == status
    assert headers["Cache-Control"] == "no-store"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cross-Origin-Opener-Policy"] == headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "worker-src 'none'" in headers["Content-Security-Policy"].split("; ")
    assert headers["X-DNS-Prefetch-Control"] == "off"
    assert {"camera=()", "microphone=()", "geolocation=()"} <= set(headers["Permissions-Policy"].split(", "))


def test_window_refuses_ambiguous_body_framing(server):
    base, state = server
    with closing(http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)) as connection:
        connection.putrequest("POST", "/api/ping")
        connection.putheader("X-PrivacyGuard-Token", state.token)
        connection.putheader("Content-Length", "0")
        connection.putheader("Content-Length", "1")
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 400 and json.loads(response.read())["error"]["code"] == "INPUT_INVALID"


def test_window_partial_request_releases_connection_at_deadline(server, monkeypatch):
    from privacyguard.app import server as window

    base, state = server
    monkeypatch.setattr(window, "_CONNECTION_SECONDS", 0.2)
    with socket.create_connection(("127.0.0.1", int(base.rsplit(":", 1)[1])), timeout=5) as client:
        client.sendall(b"GET /api/status HTTP/1.1\r\nHost: ")
        assert client.recv(1) == b""
    assert call(base, "GET", "/api/status", token=state.token)[0] == 200


def test_window_idle_connections_at_the_limit_are_released(workspace, monkeypatch):
    # QA-1.22: sixteen connections that never send a request held every handler after the deadline,
    # so any local process could lock the window until the idle timer closed the program.
    from privacyguard.app import server as window

    monkeypatch.setattr(window, "_CONNECTION_SECONDS", 0.5)
    state = window.AppState(workspace, "test")
    with serve(state) as base:
        port = int(base.rsplit(":", 1)[1])
        idle = [socket.create_connection(("127.0.0.1", port), timeout=5) for _ in range(window._MAX_CONNECTIONS)]
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    if call(base, "GET", "/api/status", token=state.token)[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.2)
            else:
                pytest.fail("the window stayed locked by idle connections")
        finally:
            for connection in idle:
                connection.close()


@pytest.mark.parametrize("language, image_title, format_title", [
    ("ru", "Картинки и сканы не проверяются", "Этот тип файла не поддерживается"),
    ("kk", "Суреттер мен сканерленген құжаттар тексерілмейді", "Бұл файл түрі қолдау көрсетілмейді"),
    ("en", "Pictures and scans are not checked", "This file type is not supported"),
])
def test_window_api_full_flow(server, language, image_title, format_title):
    base, state = server
    state.settings["language"] = language
    token = state.token
    status, _, body = call(base, "POST", "/api/analyze", TEXT.encode(), token, {"X-File-Name": "note.txt"})
    assert status == 202
    view = wait(base, token, json.loads(body)["job"])["result"]
    assert view["complete"] and view["reversible_available"]
    status, _, body = call(base, "GET", f"/api/sessions/{view['session']}/preview", token=token)
    page = json.loads(body)
    assert status == 200 and page["next"] is None and any(item["marks"] for item in page["elements"])
    for bad in ("-1", "abc", "1" * 9, "1&a=1&b=1&c=1&d=1&e=1&f=1&g=1&h=1"):
        assert call(base, "GET", f"/api/sessions/{view['session']}/preview?offset={bad}", token=token)[0] == 400
    status, _, body = call(base, "POST", f"/api/sessions/{view['session']}/protect",
                           json.dumps({"kept": [], "reversible": True}).encode(), token)
    result = wait(base, token, json.loads(body)["job"])["result"]
    changes = result["summary"]["changes"]
    assert changes["total"] == len(changes["items"]) >= 1
    assert all("+7 701 555 01 19" not in item["after"] for item in changes["items"])
    assert any("+7 701 555 01 19" in item["before"] for item in changes["items"])
    removed = [item["before"][start:end] for item in changes["items"] for start, end in item["removed"]]
    assert "+7 701 555 01 19" in removed
    status, headers, content = call(base, "GET", f"/api/downloads/{result['download']}", token=token)
    assert status == 200 and "attachment" in headers["Content-Disposition"]
    assert b"+7 701 555 01 19" not in content
    status, _, body = call(base, "POST", "/api/analyze", b"x", token, {"X-File-Name": "photo.png"})
    failed = wait(base, token, json.loads(body)["job"])
    assert failed["state"] == "failed" and failed["error"]["title"] == image_title
    assert "photo" not in json.dumps(failed)
    status, _, body = call(base, "POST", "/api/analyze", b"x", token, {"X-File-Name": "notes.odt"})
    failed = wait(base, token, json.loads(body)["job"])
    assert failed["state"] == "failed" and failed["error"]["title"] == format_title


def test_window_downloads_and_results_expire(server):
    base, state = server
    token = state.token
    status, _, body = call(base, "POST", "/api/analyze-text", json.dumps({"text": TEXT}).encode(), token)
    view = wait(base, token, json.loads(body)["job"])["result"]
    status, _, body = call(base, "POST", f"/api/sessions/{view['session']}/protect",
                           json.dumps({"kept": [], "reversible": False}).encode(), token)
    result = wait(base, token, json.loads(body)["job"])["result"]
    state.downloads[result["download"]].created -= 16 * 60  # SR-07: 15 minutes
    assert call(base, "GET", f"/api/downloads/{result['download']}", token=token)[0] == 404
    assert not state.downloads
    # A result the window never fetched (closed mid-job) is dropped as well.
    job = state.submit(lambda progress: {"text": TEXT})
    for _ in range(100):
        if state.jobs[job].state == "done":
            break
        time.sleep(0.02)
    state.jobs[job].finished -= 16 * 60
    state.expire()
    assert job not in state.jobs


def test_window_rejects_malformed_protection_without_starting_work(server):
    base, state = server
    session = state.workspace.analyze_text(TEXT).session_id
    path = f"/api/sessions/{session}/protect"
    for payload in (b"{", b'{"reversible":true,"reversible":false}', b'{"reversible":1}',
                    b'{"text_only":"false"}', b'{"kept":[null]}', b'{"unknown":true}',
                    b'{"kept":' + b"[" * 1500 + b"]" * 1500 + b"}"):
        status, _, body = call(base, "POST", path, payload, state.token)
        assert status == 400
        assert json.loads(body)["error"]["code"] == "REVIEW_INVALID"
        assert not state.jobs


def test_window_expires_sessions_without_review_requests(server):
    _, state = server
    session = state.workspace.analyze_text(TEXT)
    session.touched -= 31 * 60
    state.expire()
    assert session.session_id not in state.workspace._sessions


def test_window_bounds_running_and_unfetched_jobs(server, monkeypatch):
    from privacyguard.app import server as window

    base, state = server
    monkeypatch.setattr(window, "_MAX_JOBS", 2)
    release = threading.Event()
    first = state.submit(lambda _progress: release.wait(10))
    second = state.submit(lambda _progress: release.wait(10))
    try:
        status, _, body = call(base, "POST", "/api/selfcheck", b"", state.token)
        assert status == 503 and json.loads(body)["error"]["code"] == "APP_BUSY"
        assert set(state.jobs) == {first, second}
    finally:
        release.set()
    assert wait(base, state.token, first)["state"] == "done"
    assert wait(base, state.token, second)["state"] == "done"


def test_window_retains_only_the_most_recent_downloads(server, monkeypatch):
    from privacyguard.app import server as window
    from privacyguard.protection import Output

    _, state = server
    monkeypatch.setattr(window, "_MAX_DOWNLOADS", 2)
    output = Output("out.txt", "text/plain", b"public fixture", {})
    oldest, second, third = [state.keep(output)["download"] for _ in range(3)]
    assert state.download(oldest) is None
    assert state.download(second) is state.download(third) is output


def test_session_quota_releases_a_slot_on_close(workspace, monkeypatch):
    monkeypatch.setattr(workspace, "_session_limit", 1)
    first = workspace.analyze_text(TEXT)
    with pytest.raises(ProtectionError, match="^APP_BUSY$"):
        workspace.analyze_text(TEXT)
    workspace.close(first.session_id)
    assert workspace.analyze_text(TEXT).session_id != first.session_id


def test_window_ping_keeps_an_active_review(server):
    base, state = server
    token = state.token
    status, _, body = call(base, "POST", "/api/analyze-text", json.dumps({"text": TEXT}).encode(), token)
    session = wait(base, token, json.loads(body)["job"])["result"]["session"]
    workspace = state.workspace
    workspace._sessions[session].touched -= 29 * 60
    status, _, body = call(base, "POST", "/api/ping", json.dumps({"session": session}).encode(), token)
    assert status == 200 and json.loads(body)["session"] == "active"
    assert time.time() - workspace._sessions[session].touched < 60
    workspace._sessions[session].touched -= 31 * 60  # no activity reported for 30 minutes
    status, _, body = call(base, "POST", "/api/ping", json.dumps({"session": session}).encode(), token)
    answer = json.loads(body)
    assert answer["session"] == "expired" and answer["error"]["code"] == "SESSION_EXPIRED"
    assert json.loads(call(base, "POST", "/api/ping", b"", token)[2]) == {"ok": True, "intake": 0}
    assert call(base, "POST", "/api/ping", json.dumps({"session": 5}).encode(), token)[0] == 400
    for record in (7, "x" * 65):
        status, _, body = call(base, "POST", "/api/restore-text",
                               json.dumps({"text": "[ИМЯ-1]", "record": record}).encode(), token)
        assert status == 400 and json.loads(body)["error"]["code"] == "RESTORE_NOT_FOUND"
    # Without a record, unmarked labels cannot name their document.
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps({"text": "[ИМЯ-1]"}).encode(), token)
    assert status == 400 and json.loads(body)["error"]["code"] == "RESTORE_RECORD_REQUIRED"


def test_window_theme_is_validated_persisted_and_applied_before_paint(server, tmp_path):
    from privacyguard.app.server import AppState

    base, state = server
    path = tmp_path / "data" / "settings.json"
    state.settings_path = path
    default = {"theme": "system", "language": "ru", "profile": None}
    state.settings = dict(default)
    assert json.loads(call(base, "GET", "/api/settings", token=state.token)[2]) == default
    for payload in (b'{"theme":"neon"}', b'{"theme":"dark","extra":1}', b'{"theme":1}', b"[]", b"{}",
                    b'{"language":"de"}', b'{"profile":"nobody"}', b'{"profile":"../x"}'):
        status, _, body = call(base, "POST", "/api/settings", payload, state.token)
        assert status == 400 and json.loads(body)["error"]["code"] == "INPUT_INVALID"
    assert not path.exists()
    status, _, body = call(base, "POST", "/api/settings", b'{"theme":"dark"}', state.token)
    saved = {**default, "theme": "dark"}
    assert status == 200 and json.loads(body) == saved
    assert json.loads(path.read_text(encoding="utf-8")) == saved
    assert b'<html lang="ru" data-theme="dark">' in call(base, "GET", "/")[2]
    status, _, body = call(base, "POST", "/api/settings", b'{"language":"kk","profile":"general"}', state.token)
    assert status == 200 and json.loads(body)["language"] == "kk"
    assert b'<html lang="kk" data-theme="dark">' in call(base, "GET", "/")[2]
    # Errors come in the chosen language.
    status, _, body = call(base, "POST", "/api/analyze", b"x", state.token, {"X-File-Name": "photo.png"})
    title = wait(base, state.token, json.loads(body)["job"])["error"]["title"]
    assert title == "Суреттер мен сканерленген құжаттар тексерілмейді"
    assert AppState(None, "none", "SANDBOX_UNAVAILABLE", path).settings == {
        "theme": "dark", "language": "kk", "profile": "general"}
    from privacyguard.app.server import _default_language

    path.write_bytes(b"\xff not json")
    assert AppState(None, "none", None, path).settings == {**default, "language": _default_language()}
    path.write_text('{"theme": "' + "x" * 5000 + '"}', encoding="utf-8")
    assert AppState(None, "none", None, path).settings["theme"] == "system"


def test_window_cancelled_analysis_releases_its_session(server):
    base, state = server
    token = state.token
    started, release = threading.Event(), threading.Event()

    def slow(progress):
        started.set()
        release.wait(10)
        progress("Ищем конфиденциальные данные", 0.5)
        return {"session": "never-shown"}

    discarded = []
    job = state.submit(slow, discard=discarded.append)
    assert started.wait(5)
    assert call(base, "POST", f"/api/jobs/{job}/cancel", b"", token)[0] == 200
    release.set()
    for _ in range(200):
        if job not in state.jobs:
            break
        time.sleep(0.02)
    assert job not in state.jobs and not discarded  # stopped at the next progress step
    # An analysis that finishes before or after the cancellation never leaves its session open.
    status, _, body = call(base, "POST", "/api/analyze-text", json.dumps({"text": TEXT}).encode(), token)
    analysis = json.loads(body)["job"]
    assert call(base, "POST", f"/api/jobs/{analysis}/cancel", b"", token)[0] in (200, 404)
    for _ in range(400):
        if analysis not in state.jobs and not state.workspace._sessions:
            break
        time.sleep(0.05)
    assert analysis not in state.jobs and not state.workspace._sessions
    status, _, body = call(base, "POST", f"/api/jobs/{analysis}/cancel", b"", token)
    assert status == 404 and json.loads(body)["error"]["code"] == "JOB_NOT_FOUND"
    check = state.submit(lambda _progress: {"checks": []})
    status, _, body = call(base, "POST", f"/api/jobs/{check}/cancel", b"", token)
    assert status == 400 and json.loads(body)["error"]["code"] == "INPUT_INVALID"
    assert wait(base, token, check)["state"] == "done"


def test_self_check_never_touches_persistent_storage(workspace, monkeypatch, tmp_path):
    from privacyguard.doctor import run_checks

    monkeypatch.setenv("PRIVACYGUARD_STORAGE_ROOT", str(tmp_path / "disconnected-drive"))
    checks = run_checks(workspace, sandbox=object())
    assert all("хранилище" not in check["name"].lower() or "восстановления" in check["name"].lower()
               for check in checks)
    assert not (tmp_path / "disconnected-drive").exists()


def test_preview_pages_cover_every_element_once(workspace):
    from privacyguard.protection import PREVIEW_PAGE

    lines = "\n".join(f"Строка {index} тел. +7 701 555 {index % 100:02d} 19" for index in range(PREVIEW_PAGE + 5))
    session = workspace.analyze_text(lines)
    first = workspace.preview(session.session_id)
    second = workspace.preview(session.session_id, offset=first["next"])
    assert len(first["elements"]) == PREVIEW_PAGE and first["next"] == PREVIEW_PAGE
    assert len(second["elements"]) == 5 and second["next"] is None
    texts = [item["text"] for item in first["elements"] + second["elements"]]
    assert len(texts) == len(set(texts)) == PREVIEW_PAGE + 5
    for bad in ({"offset": -1}, {"limit": 0}, {"limit": PREVIEW_PAGE + 1}, {"offset": "1"}):
        with pytest.raises(ProtectionError):
            workspace.preview(session.session_id, **bad)


# Real AppContainer worker ---------------------------------------------------------

@pytest.fixture
def runtime():
    value = os.environ.get("PRIVACYGUARD_RUNTIME")
    if os.name != "nt" or not value:
        pytest.skip("PRIVACYGUARD_RUNTIME with a granted AppContainer runtime is required")
    return Path(value)


def test_appcontainer_denies_network_files_and_processes(runtime):
    from privacyguard._parser_protocol import MEMORY_LIMIT
    from privacyguard._win_sandbox import run_contained

    over_limit = MEMORY_LIMIT + 128 * 1024 * 1024
    probe = (
        "import os,socket,subprocess,sys\n"
        "out=sys.stdout\nout.write('privacyguard-worker/stage4.v1\\n')\n"
        "def t(n,f):\n"
        "  try: f(); out.write(n+':ALLOWED\\n')\n"
        "  except BaseException: out.write(n+':denied\\n')\n"
        f"t('profile', lambda: os.listdir({str(Path.home())!r}))\n"
        "t('write', lambda: open('x.txt','w').write('1'))\n"
        "t('loopback', lambda: socket.create_connection(('127.0.0.1',445),timeout=2))\n"
        "t('dns', lambda: socket.getaddrinfo('example.com',443))\n"
        "t('spawn', lambda: subprocess.run([sys.executable,'-c','pass'],timeout=5))\n"
        f"t('memory', lambda: bytearray({over_limit}))\n"
        "from privacyguard._win_sandbox import verify_worker_isolation as v\nt('verified', v)\nout.flush()\n"
    )
    with pytest.raises(IngestionError):
        # The probe does not answer the protocol, so collect its output by the readiness line only.
        run_contained(runtime, ["-c", probe], b"", b"")
    import privacyguard._win_sandbox as sandbox_module

    captured = {}
    original = sandbox_module._exchange

    def capture(kernel32, process, reader, writer, header, blob, output_limit, ready):
        writer.close()
        captured["greeting"] = reader.readline()
        captured["body"] = reader.read()
        return b"ok"

    sandbox_module._exchange = capture
    try:
        run_contained(runtime, ["-c", probe], b"", b"")
    finally:
        sandbox_module._exchange = original
    lines = dict(line.split(":") for line in captured["body"].decode().split())
    assert lines == {"profile": "denied", "write": "denied", "loopback": "denied", "dns": "denied",
                     "spawn": "denied", "memory": "denied", "verified": "ALLOWED"}


def test_appcontainer_full_protection(runtime, tmp_path):
    from privacyguard.ingestion import WindowsSandbox

    workspace = Workspace(tmp_path, WindowsSandbox(runtime), key_store=MemoryKeys(), sealer=SEALER)
    _long_label_round_trip(workspace, 500)
    cases = [("note.txt", TEXT.encode()), ("letter.docx", docx_bytes([run("Телефон: +7 701 555 01 19")])),
             ("book.xlsx", xlsx_bytes()), ("scan.pdf", pdf_bytes("Contact: contact@example.test")),
             ("formulas.xlsx", formula_xlsx()), ("deck.pptx", make_pptx())]
    for name, blob in cases:
        session = workspace.analyze(name, blob)
        output = workspace.protect(session.session_id)
        assert output.content != blob
        if output.record_id:
            workspace.restore(output.name, output.content)


def test_appcontainer_names_the_processor_time_limit(runtime, monkeypatch):
    """The Job ends such a worker itself; the reason is a limit, as in the Docker worker."""
    from privacyguard import _win_sandbox as worker

    monkeypatch.setattr(worker, "CPU_SECONDS", 1)
    program = f"import sys;sys.stdout.buffer.write({worker.READY!r});sys.stdout.buffer.flush();sum(iter(int,1))"
    with pytest.raises(IngestionError, match="RESOURCE_LIMIT"):
        worker.run_contained(runtime, ["-c", program], b"", b"")


def test_appcontainer_workers_started_at_once_all_succeed(runtime):
    """The window runs two jobs at a time; workers started at the same moment used to fail
    SANDBOX_UNAVAILABLE (26 of 40 such starts before the start lock)."""
    from privacyguard.ingestion import WindowsSandbox

    sandbox, threads, rounds = WindowsSandbox(runtime), 4, 5
    barrier, failures, documents = threading.Barrier(threads), [], []

    def start(index: int) -> None:
        for round_number in range(rounds):
            barrier.wait()
            try:
                document = ingestion.ingest_document(f"Строка {index}.{round_number}".encode(), DocumentFormat.TEXT,
                                                     sandbox=sandbox)
                documents.append(document.elements[0].segment.text)
            except IngestionError as error:
                failures.append(error.code)

    workers = [threading.Thread(target=start, args=(index,)) for index in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert failures == [] and sorted(documents) == sorted(f"Строка {i}.{r}" for i in range(threads) for r in range(rounds))


def test_appcontainer_worker_ends_with_a_parent_killed_while_starting_it(runtime):
    """A worker that existed before its Job stayed suspended for ever once its parent was killed between the two."""
    import ctypes
    import subprocess
    import sys
    from ctypes import wintypes

    program = (
        "import ctypes, os, sys\n"
        "from pathlib import Path\n"
        "from privacyguard import _win_sandbox as worker\n"
        "api = worker._api()\n"
        "class Kernel:\n"
        "    def __getattr__(self, name):\n"
        "        return getattr(api[0], name)\n"
        "    def CreateProcessW(self, *args):\n"
        "        created = api[0].CreateProcessW(*args)\n"
        "        information = ctypes.cast(args[-1], ctypes.POINTER(worker._ProcessInformation)).contents\n"
        "        print(information.dwProcessId if created else 0, flush=True)\n"
        "        os._exit(9)\n"
        "worker._CACHED_API = (Kernel(), *api[1:])\n"
        "worker.run_contained(Path(sys.argv[1]), ['-c', 'pass'], b'', b'')\n"
    )
    parent = subprocess.run([sys.executable, "-c", program, str(runtime)], capture_output=True, text=True, timeout=60,
                            env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
    pid = int(parent.stdout)
    assert parent.returncode == 9 and pid
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.restype = wintypes.HANDLE
    for name in ("WaitForSingleObject", "TerminateProcess", "CloseHandle", "QueryFullProcessImageNameW"):
        getattr(api, name).argtypes = [wintypes.HANDLE] + {
            "WaitForSingleObject": [wintypes.DWORD], "TerminateProcess": [wintypes.UINT], "CloseHandle": [],
            "QueryFullProcessImageNameW": [wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]}[name]
    left = api.OpenProcess(0x101001, False, pid)  # Wait, query and terminate.
    if not left:
        return
    try:
        image, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        assert api.QueryFullProcessImageNameW(left, 0, image, ctypes.byref(size)) or api.WaitForSingleObject(left, 0) == 0
        ours = not image.value or Path(image.value) == Path(runtime) / "python.exe"  # Not a reused number.
        if ours and api.WaitForSingleObject(left, 10_000) != 0:
            api.TerminateProcess(left, 1)
            pytest.fail("the worker outlived its parent")
    finally:
        api.CloseHandle(left)


def test_appcontainer_closes_first_pipe_if_second_pipe_fails(runtime, monkeypatch):
    import ctypes
    from ctypes import wintypes
    from privacyguard import _win_sandbox as worker

    original = worker._pipe
    handles = []

    def fail_second(kernel32, child_reads):
        if handles:
            raise OSError
        handles.extend(original(kernel32, child_reads))
        return tuple(handles)

    monkeypatch.setattr(worker, "_pipe", fail_second)
    with pytest.raises(IngestionError, match="SANDBOX_UNAVAILABLE"):
        worker.run_contained(runtime, [], b"", b"")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetHandleInformation.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    assert len(handles) == 2
    for handle in handles:
        assert not api.GetHandleInformation(handle, ctypes.byref(wintypes.DWORD()))
        assert ctypes.get_last_error() == 6  # ERROR_INVALID_HANDLE


def test_developer_example_runs(tmp_path, monkeypatch, capsys):
    import importlib.util

    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    monkeypatch.setattr("privacyguard.protection._windows_seal", lambda: SEALER)
    spec = importlib.util.spec_from_file_location("protect_file", Path(__file__).parents[1] / "examples" / "protect_file.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "note.txt"
    source.write_bytes(TEXT.encode())
    target = module.protect(source, tmp_path / "home", sandbox=object())
    assert "[ТЕЛЕФОН-1]" in unmarked(target.read_text(encoding="utf-8"))
    assert "Восстанавливается: 5" in capsys.readouterr().out


def test_column_suggestion_covers_a_cell_the_detector_found_only_in_part(workspace):
    # The name model may find only part of a cell under «ФИО»; the whole cell is still
    # suggested, and confirming it replaces the partial finding (no readable remainder).
    blob = "ФИО;Город\r\nКод-4092: Айгерім Сейітова (архив);Алматы\r\nАйгерім Сейітова;Астана\r\n".encode("utf-8")
    session = workspace.analyze("people.csv", blob)
    column = {item.value: item for item in session.items.values() if item.source == "column"}
    detected = [item for item in session.items.values() if item.source == "detector" and item.entity_type == "PERSON"]
    cell_text = "Код-4092: Айгерім Сейітова (архив)"
    assert cell_text in column and detected
    page = workspace.preview(session.session_id)
    cell = next(element for element in page["elements"] if element["text"] == cell_text)
    assert tuple(cell["marks"][0][:3]) == (0, len(cell_text), column[cell_text].item_id)
    output = workspace.protect(session.session_id).content.decode()
    assert "Код-4092" not in output and "Сейітова" not in output
    assert workspace.restore("people (защищено).csv", output.encode()).content == blob
    kept = workspace.protect(session.session_id, kept=frozenset({column[cell_text].item_id}))
    assert "Код-4092" in kept.content.decode()


def test_result_counts_only_what_the_person_kept(workspace):
    blob = "ФИО;Город\r\nКод-4092: Айгерім Сейітова (архив);Алматы\r\n".encode("utf-8")
    session = workspace.analyze("people.csv", blob)
    assert workspace.protect(session.session_id).summary["kept"] == 0
    session = workspace.analyze("people.csv", blob)
    column, = [item for item in session.items.values() if item.source == "column"]
    assert workspace.protect(session.session_id, kept=frozenset({column.item_id})).summary["kept"] == 1


# Excel formulas, PowerPoint and PDF graphics -----------------------------------------

@pytest.mark.parametrize("calculation", ['<calcPr calcId="191029"/>', ""])
def test_xlsx_formula_literals_protected_results_recalculated_and_restored(workspace, calculation):
    blob = formula_xlsx(calculation=calculation)
    session = workspace.analyze("book.xlsx", blob)
    assert session.complete, session.issues
    person = next(item for item in session.items.values() if item.entity_type == "PERSON" and item.value == "Сапарова Айгерим")
    assert person.source in {"detector", "column"}
    entries = workspace.preview(session.session_id)["elements"]
    assert [entry["formula"] for entry in entries if entry.get("col") == 4] == [True]
    assert not any(entry["text"].startswith("Почта: ") for entry in entries)  # Stored results are not reviewed.
    # The defined name «Итого» is workbook structure, not a name (it used to be marked PERSON).
    assert not any(item.value == "Итого" for item in session.items.values())
    output = workspace.protect(session.session_id)
    assert output.summary["formulas_recalculated"] and output.summary["metadata_cleared"]
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        book = archive.read("xl/workbook.xml").decode()
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        joined = "".join(archive.read(name).decode() for name in archive.namelist())
    for secret in ("aigerim.saparova", "Айгерим", "3000.5"):
        assert secret not in joined  # Also the saved-from folder and every stored result.
    assert 'fullCalcOnLoad="1"' in book and "<v>" not in sheet.split("<c r=\"C2\"", 1)[1]
    assert 'CONCATENATE("Почта: ","[ПОЧТА-1]")' in unmarked(sheet) and "<f>B2*2</f>" in sheet
    assert 'A2&amp;" (клиент)"' in sheet  # References are kept; Excel recalculates from the label.
    assert unmarked(values(workspace, output.content, "book.xlsx"))[("workbook", "sheet.1", "row.2", "cell.1")] == "[ИМЯ-1]"
    restored = values(workspace, workspace.restore(output.name, output.content).content, "book.xlsx")
    assert restored[("workbook", "sheet.1", "row.2", "cell.4")] == 'CONCATENATE("Почта: ","aigerim.saparova@example.kz")'
    assert restored[("workbook", "sheet.1", "row.2", "cell.1")] == "Сапарова Айгерим"
    # The shared string itself and the header keep their text.
    assert "ФИО" in restored.values() and "Итог" in restored.values()


def _workbook_with_defined_name(name: str, expression: str = "Клиенты!$C$2") -> bytes:
    blob = formula_xlsx()
    source = io.BytesIO(blob)
    target = io.BytesIO()
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for info in archive.infolist():
            data = archive.read(info.filename)
            if info.filename == "xl/workbook.xml":
                data = data.decode().replace('<definedName name="Итого">Клиенты!$C$2</definedName>',
                                             f'<definedName name="{name}">{expression}</definedName>').encode()
            out.writestr(info, data)
    return target.getvalue()


@pytest.mark.parametrize("name", ["Итого", "Сальдо", "Max", "Итого_2024", "Выручка_за_год"])
def test_xlsx_structural_defined_names_are_not_names(workspace, name):
    session = workspace.analyze("book.xlsx", _workbook_with_defined_name(name))
    assert session.complete
    assert not any(name in item.value for item in session.items.values())
    output = workspace.protect(session.session_id)
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        book = archive.read("xl/workbook.xml").decode()
    assert f'<definedName name="{name}">Клиенты!$C$2</definedName>' in book  # Structure kept as written.
    assert workspace.restore(output.name, output.content).content


@pytest.mark.parametrize("name", ["Сапарова_Айгерим", "John_Smith", "JohnSmith"])
def test_xlsx_personal_name_in_a_defined_name_is_found_and_never_left_in_the_file(workspace, name):
    # A defined name is renamed nowhere: formulas refer to it, so the original format is refused
    # (fail closed) and the verified text is offered instead.
    session = workspace.analyze("book.xlsx", _workbook_with_defined_name(name))
    assert any(item.entity_type == "PERSON" and name in item.value for item in session.items.values())
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code == "OUTPUT_UNSUPPORTED" and workspace.history() == []
    text = workspace.protect(session.session_id, text_only=True)
    assert text.name.endswith(".txt") and name not in text.content.decode()


def test_xlsx_value_outside_a_formula_literal_is_not_written(workspace):
    session = workspace.analyze("book.xlsx", formula_xlsx(formula="SUM(4111111111111111,1)"))
    assert session.complete
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code == "OUTPUT_UNSUPPORTED" and workspace.history() == []
    text = workspace.protect(session.session_id, text_only=True)
    assert text.name.endswith(".txt") and "4111111111111111" not in text.content.decode()


def test_pptx_slides_notes_comments_protected_and_restored(workspace):
    blob = make_pptx()
    session = workspace.analyze("deck.pptx", blob)
    assert session.complete and not session.issues
    places = {entry["where"] for entry in workspace.preview(session.session_id)["elements"]}
    assert {"Слайд 1", "Заметки к слайду 1", "Примечание к слайду 1", "Слайд 2"} <= places
    output = workspace.protect(session.session_id)
    assert re.fullmatch(r"PG-[a-f0-9]{32} \(защищено\)\.pptx", output.name) and output.record_id
    protected = unmarked(values(workspace, output.content, "deck.pptx"))
    texts = set(protected.values())
    assert {"Contact: [ПОЧТА-1]", "Note: [ПОЧТА-2]", "Comment [ПОЧТА-3]"} <= texts
    assert "Fictional Reviewer" not in texts and "Fictional author" not in texts
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        slide = archive.read("ppt/slides/slide1.xml").decode()
    assert "<a:t>Contact: [ПОЧТА-1]</a:t>" in unmarked(slide) and '<a:rPr lang="ru-RU"/>' in slide
    restored = values(workspace, workspace.restore(output.name, output.content).content, "deck.pptx")
    assert {"Contact: contact@example.test", "Note: note@example.test", "Hidden example"} <= set(restored.values())


def test_pdf_with_table_graphics_is_redacted_under_boxes_and_rewritten(workspace):
    with pymupdf.open() as document:
        page = document.new_page()
        page.draw_rect(pymupdf.Rect(60, 60, 400, 120), color=(0, 0, 0), fill=(0.9, 0.9, 1))
        page.draw_line((60, 90), (400, 90))
        page.insert_text((72, 80), "Contact: contact@example.test")
        page.insert_text((72, 110), "Card 4111 1111 1111 1111")
        document.set_metadata({"author": "Fictional Author"})
        blob = document.tobytes()
    session = workspace.analyze("table.pdf", blob)
    assert session.complete, session.issues
    output = workspace.protect(session.session_id)
    result = pymupdf.open(stream=output.content)
    text = "".join(result[0].get_text().split())
    assert "contact@example.test" not in text and "4111" not in text and "Contact:" in text
    assert len(result[0].get_drawings()) == 4  # Two shapes kept, two redaction boxes added.
    assert not result.metadata["author"] and b"Fictional Author" not in output.content
    # Nothing to replace: the copy is still written anew, without earlier revisions or leftovers.
    clean = workspace.analyze("plain.pdf", pdf_bytes("Plain text"))
    assert workspace.protect(clean.session_id).content != pdf_bytes("Plain text")


def _unicode_pdf(lines: list[str], *, lang: str | None = "kk-KZ", metadata: dict | None = None,
                 curve: bool = False) -> bytes:
    font_buf = pymupdf.Font("helv").buffer
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_font(fontname="F0", fontbuffer=font_buf)
        for index, line in enumerate(lines):
            page.insert_text((72, 80 + index * 18), line, fontname="F0", fontsize=11)
        if curve:
            page.draw_circle((480, 120), 20)
        if lang is not None:
            document.xref_set_key(document.pdf_catalog(), "Lang", f"({lang})")
        if metadata:
            document.set_metadata(metadata)
        return document.tobytes()


def test_kazakh_multilingual_pdf_with_catalog_lang_passes_sr04_verification(workspace):
    blob = _unicode_pdf(
        [
            "Қазақстан Республикасының жария шарты [ИМЯ-1]",
            "Байланыс: +7 701 555 01 19, contact@example.kz",
            "ЖСН: 900101300123 / Contact: john.doe@example.com",
            "Қолданушы: Әйгерім Сапарова (Алматы қ.)",
        ],
        lang="kk-KZ",
        metadata={"author": "Нұрлан Ахметов", "title": "Шарт"},
    )
    session = workspace.analyze("shart_kk.pdf", blob)
    assert session.complete, session.issues
    output = workspace.protect(session.session_id, reversible=True, language="kk")
    assert output.name.endswith(".pdf") and output.record_id is None
    assert output.summary["reversible"] is False and output.summary["metadata_cleared"] is True
    with pymupdf.open(stream=output.content, filetype="pdf") as result:
        text = "".join(result[0].get_text().split())
        assert "+77015550119" not in text and "contact@example.kz" not in text and "john.doe@example.com" not in text
        assert "Қазақстан" in text and "жарияшарты" in text and "[ИМЯ-1]" in text
        assert "/Lang" not in result.xref_object(result.pdf_catalog(), compressed=True)
        assert not result.metadata.get("author") and not result.metadata.get("title")
    assert b"contact@example.kz" not in output.content
    with pytest.raises(ProtectionError) as refused:
        workspace.restore(output.name, output.content)
    assert refused.value.code == "RESTORE_PDF"


def test_pdf_manual_mark_on_single_occurrence_preserves_repeated_value(workspace):
    blob = _unicode_pdf(
        ["Өтініш:   СынақСөз  /   СынақСөз   және қалған мәтін"],
        lang="kk-KZ",
    )
    session = workspace.analyze("repeat_kk.pdf", blob)
    assert session.complete, session.issues
    preview = workspace.preview(session.session_id)
    element = preview["elements"][0]
    first = element["text"].index("СынақСөз")
    workspace.mark(session.session_id, "ORGANIZATION", [[element["index"], first, first + len("СынақСөз")]])
    output = workspace.protect(session.session_id)
    assert output.name.endswith(".pdf")
    with pymupdf.open(stream=output.content, filetype="pdf") as result:
        extracted = result[0].get_text()
    assert extracted.count("СынақСөз") == 1
    assert "Өтініш:" in extracted and "қалған мәтін" in extracted


def test_pdf_tampered_verification_fails_closed_on_lang_or_partial_word(workspace, monkeypatch):
    blob = _unicode_pdf(
        ["Қатысушы: Әйгерім Сапарова, тел. +7 701 555 01 19"],
        lang="kk-KZ",
    )
    original = ingestion.parse_isolated

    # Case 1: writer fails to remove /Catalog /Lang -> SR-04 rejects with OUTPUT_UNVERIFIED.
    def keep_lang(sandbox, header, data):
        raw = original(sandbox, header, data)
        if not header.startswith(b'["write"'):
            return raw
        head, body = raw.split(b"\n", 1)
        with pymupdf.open(stream=body, filetype="pdf") as doc:
            doc.xref_set_key(doc.pdf_catalog(), "Lang", "(kk-KZ)")
            tampered = doc.tobytes(garbage=4, deflate=True, clean=True)
        return json.dumps(["ok", len(tampered)]).encode() + b"\n" + tampered

    monkeypatch.setattr(ingestion, "parse_isolated", keep_lang)
    session = workspace.analyze("lang_leak.pdf", blob)
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code == "OUTPUT_UNVERIFIED"

    # Case 2: writer drops only the first word of a multi-word span, leaving the surname behind.
    def partial_redact(sandbox, header, data):
        if not header.startswith(b'["write"'):
            return original(sandbox, header, data)
        req = json.loads(header)
        edits_len = req[4]
        edits = json.loads(data[:edits_len])
        trimmed = []
        for path, spans in edits:
            new_spans = []
            for start, end, label in spans:
                # Truncate any multi-word span to its first 5 chars so the remaining word leaks.
                new_spans.append([start, min(end, start + 5), label])
            trimmed.append([path, new_spans])
        payload = json.dumps(trimmed, ensure_ascii=False).encode()
        req[4] = len(payload)
        return original(sandbox, json.dumps(req).encode(), payload + data[edits_len:])

    monkeypatch.setattr(ingestion, "parse_isolated", partial_redact)
    session2 = workspace.analyze("partial_leak.pdf", blob)
    with pytest.raises(ProtectionError) as error2:
        workspace.protect(session2.session_id)
    assert error2.value.code == "OUTPUT_UNVERIFIED"


def test_incomplete_kazakh_pdf_falls_back_to_verified_txt_only(workspace):
    blob = _unicode_pdf(
        ["Қазақстан: байланыс contact@example.kz"],
        lang="kk-KZ",
        curve=True,
    )
    session = workspace.analyze("partial_kk.pdf", blob)
    assert not session.complete and session.issues
    output = workspace.protect(session.session_id, reversible=True, language="kk")
    assert output.name.endswith(".txt") and output.summary["text_only"] and output.record_id is None
    decoded = output.content.decode("utf-8")
    assert "contact@example.kz" not in decoded and "[ПОЧТА-1]" in unmarked(decoded)


def _multipage_pdf(pages: list[list], *, step: float = 18.0, fontsize: float = 11.0,
                   rotations: dict[int, int] | None = None, lang: str | None = None,
                   metadata: dict | None = None) -> bytes:
    font_buf = pymupdf.Font("helv").buffer
    with pymupdf.open() as document:
        for page_index, lines in enumerate(pages):
            page = document.new_page()
            page.insert_font(fontname="F0", fontbuffer=font_buf)
            for line_index, item in enumerate(lines):
                if isinstance(item, tuple):
                    (x, y), text = item
                else:
                    x, y, text = 72, 80 + line_index * step, item
                page.insert_text((x, y), text, fontname="F0", fontsize=fontsize)
            if rotations and page_index in rotations:
                page.set_rotation(rotations[page_index])
        if lang is not None:
            document.xref_set_key(document.pdf_catalog(), "Lang", f"({lang})")
        if metadata:
            document.set_metadata(metadata)
        return document.tobytes()


@pytest.mark.parametrize("case", [
    "blank_output",
    "dropped_unmodified_word",
    "unexpected_content_change",
    "misplaced_cross_page_secret",
    "partial_single_token_leak",
    "wrong_occurrence_same_page",
    "wrong_occurrence_identical_blocks",
    "dropped_page",
    "unedited_pdf_tampered",
])
def test_pdf_sr04_rejects_tampered_transformation(workspace, monkeypatch, case):
    secret = "info@example.kz"
    mark_first_word = None
    if case in ("blank_output", "dropped_unmodified_word", "unexpected_content_change", "partial_single_token_leak"):
        blob = _multipage_pdf([[f"Мәтін. Байланыс: {secret}. Неизменяемый фрагмент."]])
        tampered_pages = {
            "blank_output": [[]],
            "dropped_unmodified_word": [["Мәтін. Байланыс: . фрагмент."]],
            "unexpected_content_change": [["Мәтін. Байланыс: . ПОДМЕНЕННЫЙ ТЕКСТ."]],
            "partial_single_token_leak": [["Мәтін. Байланыс: nfo@example.kz. Неизменяемый фрагмент."]],
        }[case]
        tampered = _multipage_pdf(tampered_pages)
    elif case == "misplaced_cross_page_secret":
        blob = _multipage_pdf([[f"Бет 1: {secret}"], ["Бет 2: қарапайым мәтін"]])
        tampered = _multipage_pdf([["Бет 1: "], [f"Бет 2: қарапайым мәтін {secret}"]])
    elif case == "wrong_occurrence_same_page":
        blob = _multipage_pdf([["альфа123 қол қойды. альфа123 алды."]])
        tampered = _multipage_pdf([["альфа123 қол қойды.  алды."]])
        mark_first_word = "альфа123"
    elif case == "wrong_occurrence_identical_blocks":
        blob = _multipage_pdf([[((72, 80), "альфа123"), ((72, 200), "альфа123")]])
        tampered = _multipage_pdf([[((72, 80), "альфа123")]])
        mark_first_word = "альфа123"
    elif case == "dropped_page":
        blob = _multipage_pdf([[f"Бет 1: {secret}"], []])
        tampered = _multipage_pdf([["Бет 1: "]])
    elif case == "unedited_pdf_tampered":
        blob = _multipage_pdf([["Қарапайым мәтін 1000"]], metadata={"author": "Author"})
        tampered = _multipage_pdf([["Қарапайым мәтін 9999"]])

    original = ingestion.parse_isolated

    def return_tampered(sandbox, header, data):
        if header.startswith(b'["write"'):
            return json.dumps(["ok", len(tampered)]).encode() + b"\n" + tampered
        return original(sandbox, header, data)

    monkeypatch.setattr(ingestion, "parse_isolated", return_tampered)
    session = workspace.analyze(f"{case}.pdf", blob)
    assert session.complete, session.issues
    if mark_first_word:
        element = workspace.preview(session.session_id)["elements"][0]
        start = element["text"].index(mark_first_word)
        workspace.mark(session.session_id, "ORGANIZATION",
                       [[element["index"], start, start + len(mark_first_word)]])
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code == "OUTPUT_UNVERIFIED"
    assert secret not in str(error.value) and "альфа123" not in str(error.value)


def test_pdf_tight_lines_adjacent_spans_multipage_and_rotated_pass_sr04(workspace):
    blob = _multipage_pdf(
        [
            [
                "Қатар 1: info@example.kz+77015550119 (альфа123)",
                "Қатар 2: Неизменяемая строка прямо под редакцией — альфа123.",
            ],
            ["Бет 2 (бұрылған): contact@example.kz, қалған мәтін сақталады."],
            [],
        ],
        step=10.0,
        fontsize=10.0,
        rotations={1: 90},
        lang="kk-KZ",
        metadata={"author": "Автор", "subject": "Секрет"},
    )
    session = workspace.analyze("tight_multi.pdf", blob)
    assert session.complete, session.issues
    # Manually mark an adjacent span right after the detected email and only the second "альфа123".
    preview = workspace.preview(session.session_id)
    page1 = preview["elements"][0]
    phone = page1["text"].index("+77015550119")
    workspace.mark(session.session_id, "PHONE_NUMBER",
                   [[page1["index"], phone, phone + len("+77015550119")]])
    second = page1["text"].rindex("альфа123")
    workspace.mark(session.session_id, "ORGANIZATION",
                   [[page1["index"], second, second + len("альфа123")]])
    output = workspace.protect(session.session_id, reversible=True, language="kk")
    assert output.name.endswith(".pdf") and output.record_id is None
    with pymupdf.open(stream=output.content, filetype="pdf") as result:
        assert result.page_count == 3
        p1 = "".join(result[0].get_text().split())
        p2 = "".join(result[1].get_text().split())
        p3 = "".join(result[2].get_text().split())
        assert p1 == "Қатар1:(альфа123)Қатар2:Неизменяемаястрокапрямоподредакцией—."
        assert p2 == "Бет2(бұрылған):,қалғанмәтінсақталады."
        assert p3 == ""
        assert "/Lang" not in result.xref_object(result.pdf_catalog(), compressed=True)
        assert not result.metadata.get("author") and not result.metadata.get("subject")
    with pytest.raises(ProtectionError) as refused:
        workspace.restore(output.name, output.content)
    assert refused.value.code == "RESTORE_PDF"


@pytest.mark.parametrize("language, liability, exclusivity, amount", [
    ("ru", "лимит ответственности", "эксклюзивность", "цена или сумма"),
    ("kk", "жауапкершілік лимиті", "эксклюзивтілік", "баға немесе сома"),
    ("en", "liability cap", "exclusivity", "price or amount"),
])
def test_commercial_review_hints_explain_detected_clauses(server, language, liability, exclusivity, amount):
    base, state = server
    state.settings["language"] = language
    text = (
        "Aggregate liability under this Agreement shall not exceed the fees paid in the prior year.\n"
        "Партнёр назначается эксклюзивным дистрибьютором.\n"
        "Оклад составляет 450 000 руб.\n"
    )
    status, _, body = call(base, "POST", "/api/analyze", text.encode(), state.token,
                           {"X-File-Name": "contract.txt"})
    assert status == 202
    view = wait(base, state.token, json.loads(body)["job"])["result"]
    hints = {item["category"]: item["hint"] for item in view["items"] if item["hint"]}
    assert hints.get("COMMERCIAL_TERMS") in {liability, exclusivity}
    assert hints.get("COMMERCIAL_AMOUNT") == amount
    all_hints = {item["hint"] for item in view["items"] if item["hint"]}
    assert {liability, exclusivity, amount} <= all_hints


def test_repeated_name_is_protected_in_every_segment(workspace):
    # detection.v11: a multi-word name found once is propagated to exact repeats the
    # recognizers missed elsewhere in the document (here: a bare table cell).
    blob = "роль;кто\r\nменеджер;Айгерим Сапарова\r\nответственный;Айгерим Сапарова\r\n".encode("utf-8")
    session = workspace.analyze("repeat.csv", blob)
    output = workspace.protect(session.session_id)
    assert "Айгерим Сапарова" not in output.content.decode("utf-8")
    assert workspace.restore(output.name, output.content).content == blob


def test_installed_concurrent_launch_and_stale_recovery(runtime, tmp_path):
    import subprocess

    home = tmp_path / "isolated"
    home.mkdir()
    instance = home / "instance.json"
    instance.write_bytes(b"{interrupted")
    command = [str(runtime / "pythonw.exe"), "-I", "-m", "privacyguard.app", "--no-window", "--home", str(home)]
    processes = []

    def launch(*args):
        child = subprocess.Popen([*command, *args], cwd=runtime)
        processes.append(child)
        return child

    def owner_after_start(previous=None):
        end = time.monotonic() + 120
        while time.monotonic() < end:
            try:
                info = json.loads(instance.read_bytes())
                if info["pid"] != previous:
                    return info
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        pytest.fail("no new owner")

    try:
        for i in range(3):
            source = tmp_path / f"file{i}.txt"
            source.write_bytes(b"example")
            launch("--intake", "protect", str(source))
        launch()
        info = owner_after_start()
        owner = next(child for child in processes if child.pid == info["pid"])
        for child in processes:
            if child is not owner:
                assert child.wait(120) == 0
        base = "http://127.0.0.1:" + str(info["port"])
        entries = json.loads(call(base, "GET", "/api/intake", token=info["token"])[2])["entries"]
        assert sorted(entry["name"] for entry in entries) == [f"file{i}.txt" for i in range(3)]
        assert launch("--intake", "protect", str(tmp_path / "gone.txt")).wait(60) == 1
        assert owner.poll() is None
        owner.kill()
        owner.wait(30)
        restarted = launch()
        assert owner_after_start(owner.pid)["pid"] == restarted.pid
    finally:
        for child in processes:
            if child.poll() is None:
                child.kill()
            child.wait(30)


def test_installed_folder_command_resumes_after_a_kill(runtime, tmp_path, word_bytes):
    """Every format through real workers; the process is killed once and the command is repeated (D-62)."""
    import subprocess

    lab = tmp_path / "lab"
    lab.mkdir()
    for options in (["/reset"], ["/grant:r", os.environ["USERNAME"] + ":(OI)(CI)F"], ["/inheritance:r"]):
        subprocess.run(["icacls", str(lab), *options], check=True, capture_output=True)
    source, output = lab / "in", lab / "out"
    (source / "вложенная" / "папка").mkdir(parents=True)
    output.mkdir()
    (source / "a.txt").write_text(TEXT, encoding="utf-8")
    (source / "b.csv").write_text("Имя,Почта\nАйгерим Сапарова,aigerim.saparova@example.kz\n", encoding="utf-8")
    (source / "c.docx").write_bytes(word_bytes(text="<w:p><w:r><w:t>aigerim.saparova@example.kz</w:t></w:r></w:p>"))
    (source / "d.xlsx").write_bytes(xlsx_bytes())
    (source / "e.png").write_bytes(b"\x89PNG")
    (source / "вложенная" / "f.pptx").write_bytes(make_pptx())
    (source / "вложенная" / "папка" / "g.pdf").write_bytes(pdf_bytes("aigerim.saparova@example.kz"))
    (source / "вложенная" / "папка" / "h.txt").write_text(TEXT, encoding="utf-8")
    command = [str(runtime / "python.exe"), "-I", "-m", "privacyguard.app.bulk", str(source), "--save-to", str(output),
               "--language", "en", "--workers", "2"]
    environment = dict(os.environ, LOCALAPPDATA=str(lab / "profile"), PRIVACYGUARD_RUNTIME=str(runtime))
    (lab / "profile").mkdir()

    def lines(process):
        return [line.split()[1] for line in process if re.match(rb"\d+/7 ", line)]

    with subprocess.Popen(command, env=environment, stdout=subprocess.PIPE) as child:
        for line in child.stdout:
            if line.startswith(b"2/7 "):
                child.kill()
                break
    first = {path.name: path.read_bytes() for path in output.iterdir() if path.suffix != ".partial"}
    assert len(first) >= 2
    done = subprocess.run(command, env=environment, capture_output=True, timeout=600)
    states = lines(done.stdout.splitlines())
    assert done.returncode == 0, done.stdout.decode(errors="replace")
    assert states[:2] == [b"Rechecked"] * 2 and states[-1] == b"Duplicate" and len(states) == 7
    assert b"unsupported format: 1" in done.stdout and b"Pending 0" in done.stdout
    saved = {path.name: path.read_bytes() for path in output.iterdir()}
    assert first.items() <= saved.items()
    assert [name.split(".")[0] for name in sorted(saved)] == [f"{i:06}" for i in range(1, 7)]
    for body in saved.values():
        assert b"aigerim.saparova" not in body and "Айгерим".encode() not in body
    (source / "a.txt").unlink()
    again = subprocess.run(command, env=environment, capture_output=True, timeout=600)
    assert again.returncode == 0 and set(lines(again.stdout.splitlines())) == {b"Rechecked", b"Duplicate"}
    assert {path.name: path.read_bytes() for path in output.iterdir()} == saved
