"""Regression scenarios from the 1.21 stabilization: entity labels, irreversible copies, editable review,
batch lifecycle and detection.v23 rules. Synthetic fixtures only (E2); they are not recognition quality."""

import json
import time

import pytest

from conftest import SEALER, MemoryKeys, call, inprocess_parse, marker, serve, unmarked, wait
from privacyguard import ingestion
from privacyguard.detection import Detector
from privacyguard.linking import link
from privacyguard.protection import LABEL, ProtectionError, Workspace
from privacyguard.segments import Segment


# Entity labels (BUG-006, BUG-007, BUG-022) ----------------------------------------------------------

@pytest.mark.parametrize(("entity", "first", "second"), [
    ("PERSON", "Иванова Анна Викторовна", "Ивановой Анной Викторовной"),
    ("PERSON", "Әлихан Нұрланұлы Сәрсенов", "Сәрсенов Әлихан Нұрланұлы"),
    ("PERSON", "Айгерім Ерланқызы Қасымова", "Қасымова Айгерім Ерланқызы"),
    ("PERSON", "James Michael Anderson", "James Anderson"),
    ("PERSON", "Emily Elizabeth Carter", "Emily Carter"),
    ("ORGANIZATION", "ТОО «Альтаир Демо»", "Альтаир Демо"),
    ("ORGANIZATION", "Northstar Demo Technologies Ltd.", "Northstar Demo Technologies"),
    ("CORPORATE_PROJECT", "Альфа-Север", "Альфа-Северу"),
    ("CORPORATE_PROJECT", "Альфа-Север", "АЛЬФА-СЕВЕР"),
    ("CORPORATE_PRODUCT", "Quantum Shield", "quantum shield"),
    ("CORPORATE_TERM", "Закрытый контур", "Закрытом контуре"),
    ("CORPORATE_ID", "PG-SECRET-481", "pg-secret-481"),
])
def test_spellings_of_one_entity_are_linked(entity, first, second):
    groups = link([(entity, first), (entity, second)])
    assert groups[(entity, first)] == groups[(entity, second)]


@pytest.mark.parametrize(("entity", "values"), [
    # A short name that fits two full names stays apart; so do other people and other words.
    ("PERSON", ["James Michael Anderson", "James Robert Anderson", "James Anderson"]),
    ("PERSON", ["Иван Петров", "Иванов Петр"]),
    ("PERSON", ["Анна Иванова", "Анна Петрова"]),
    ("ORGANIZATION", ["Альтаир Демо", "Альтаир Плюс"]),
    ("CORPORATE_ID", ["PG-SECRET-481", "PG-SECRET-482"]),
])
def test_ambiguous_or_different_values_are_not_linked(entity, values):
    groups = link([(entity, value) for value in values])
    assert groups[(entity, values[-1])] not in {groups[(entity, value)] for value in values[:-1]}


@pytest.mark.parametrize("values", [
    # Kazakh possessive-case chains, unit adjective/possessive and territorial qualifiers (detection.v33).
    ["Қызылорда облысы Қазалы ауданы әкімдігінің", "Қазалы ауданы әкімдігінің", "Қазалы ауданының әкімдігі"],
    ["Сарқан аудандық мәслихатының", "Сарқан ауданы мәслихаты", "Сарқан аудандық мәслихаты"],
    ["Қазақстан Республикасы Қаржы министрлігі", "Қаржы министрлігінің", "ҚР Қаржы министрлігі"],
    ["Министерство финансов Республики Казахстан", "Министерство финансов"],
    ["Қазақстан Республикасы Ұлттық қауіпсіздік комитеті", "ҰҚК-ның", "ҰҚК"],
    ["Жетісу облысы әкімдігінің", "Жетісу облыстық әкімдігі"],
    ['"Береке-Құрылыс" жауапкершілігі шектеулі серіктестігінің', '"Береке-Құрылыс" жауапкершілігі шектеулі серіктестігіне',
     "Береке-Құрылыс"],
    ["« Демо Банк » акционерлік қоғамы", "Демо Банк", "«ДемоБанк»", "«Демо Банк» АҚ", "Демо Банкті"],
    ["Альфа Групп", "Альфа Групп-тың", "Альфа Групп компаниясының"],
    ["Қазақстан Республикасының Үкіметі", "Қазақстан Республикасы Үкіметінің", "ҚР Үкіметінің"],
    ["«Демо орталығы» мемлекеттік корпорациясы» коммерциялық емес акционерлік қоғамы", "Демо орталығы"],
])
def test_kazakh_organization_spellings_are_linked(values):
    groups = link([("ORGANIZATION", value) for value in values])
    assert len({groups[("ORGANIZATION", value)] for value in values}) == 1


@pytest.mark.parametrize("values", [
    # Distinct organizations with shared words, contradictory places, or a generic unit phrase stay apart.
    ["Алматы облысы Талғар ауданы әкімдігі", "Алматы облысы Еңбекшіқазақ ауданы әкімдігі", "ауданы әкімдігі"],
    ["Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитеті", "Мемлекеттік кірістер комитеті"],
    ["Алматы облысы әкімдігі", "Алматы қаласы әкімдігі"],
    ["Алматы облысы Жамбыл ауданы әкімдігі", "Жамбыл облысы Жамбыл ауданы әкімдігі", "Жамбыл ауданы әкімдігі"],
    ["Департамент госдоходов по г. Алматы", "Департамент госдоходов по г. Астане", "Департамент госдоходов"],
    ["Талғар ауданы әкімдігі", "Талғар ауданы мәслихаты"],
    ["Қазалы ауданы әкімдігі", "Қазалы ауылы әкімдігі"],
    ["Альфа Групп", "Альфа Девелопмент", "Альфа Девелопмент Алматы"],
    ["«Бета» КС» ЖШС", "«Гамма» КС» ЖШС"],
    ["Қазақстан Республикасының Үкіметі", "Қазақстан Республикасы Парламенті"],
    ["Халық банкі", "Ұлттық банкі"],
    ["Демо Банк", "Демо"],
])
def test_distinct_kazakh_organizations_are_not_merged(values):
    groups = link([("ORGANIZATION", value) for value in values])
    assert groups[("ORGANIZATION", values[-1])] not in {groups[("ORGANIZATION", v)] for v in values[:-1]}


TEXT = ("Иванова Анна Викторовна подписала акт. С Ивановой Анной Викторовной всё согласовано.\n"
        "James Michael Anderson met James Anderson. Иванова Анна Викторовна отбыла.")


def test_labels_number_entities_and_restore_each_spelling(workspace):
    session = workspace.analyze_text(TEXT)
    output = workspace.protect(session.session_id, reversible=True)
    text = unmarked(output.content.decode())
    assert text.count("[ИМЯ-1]") == 2 and "[ИМЯ-1.2]" in text
    assert "[ИМЯ-2]" in text and "[ИМЯ-2.2]" in text
    assert "подписала акт. С [ИМЯ-1.2] всё" in text  # punctuation and words around stay
    # Each label gives back its own spelling, in the file and in pasted text.
    assert workspace.restore(output.name, output.content).content == TEXT.encode()
    restored, count = workspace.restore_text(output.content.decode())
    assert restored == TEXT and count == 5


def test_irreversible_copy_uses_the_same_entity_numbers(workspace):
    session = workspace.analyze_text(TEXT)
    text = unmarked(workspace.protect(session.session_id, reversible=False).content.decode())
    assert text.count("[ИМЯ-1]") == 2 and "[ИМЯ-1.2]" in text and "[ИМЯ-2.2]" in text


# Irreversible protection never restores (BUG-008) -------------------------------------------------------

def test_irreversible_copy_is_refused_even_with_an_earlier_reversible_record(workspace):
    original = "Менеджер: Айгерим Сапарова\nТелефон: +7 701 555 01 19\n"
    first = workspace.protect(workspace.analyze_text(original).session_id, reversible=True)
    assert workspace.restore(first.name, first.content).content == original.encode()
    final = workspace.protect(workspace.analyze_text(original).session_id, reversible=False)
    assert final.record_id is None and marker(final.content.decode()) != marker(first.content.decode())
    record = first.record_id
    for confirmed in (False, True):
        for chosen in (None, record):
            with pytest.raises(ProtectionError, match="RESTORE_IRREVERSIBLE"):
                workspace.restore_text(final.content.decode(), chosen, confirmed=confirmed)
            with pytest.raises(ProtectionError, match="RESTORE_IRREVERSIBLE"):
                workspace.restore("note (защищено).txt", final.content, record_id=chosen, confirmed=confirmed)
    # An edited copy keeps its marker; the reversible copy still restores, also after editing.
    edited = final.content.decode().replace("Менеджер", "Руководитель")
    with pytest.raises(ProtectionError, match="RESTORE_IRREVERSIBLE"):
        workspace.restore_text(edited, record, confirmed=True)
    assert workspace.restore_text(first.content.decode() + " ok")[0] == original + " ok"
    # Labels of both copies pasted together: the irreversible ones stay unchanged.
    mixed, count = workspace.restore_text(first.content.decode() + final.content.decode())
    assert mixed.startswith(original) and count == 2 and LABEL.search(mixed[len(original):])
    entries = [entry for entry in workspace.audit.entries()["entries"] if entry["event"] == "restore"]
    assert any(entry.get("code") == "RESTORE_IRREVERSIBLE" for entry in entries)


def test_legacy_unmarked_labels_still_need_the_confirmed_record(workspace):
    original = "Менеджер: Айгерим Сапарова\n"
    first = workspace.protect(workspace.analyze_text(original).session_id, reversible=True)
    legacy = unmarked(first.content.decode())
    with pytest.raises(ProtectionError, match="RESTORE_RECORD_REQUIRED"):
        workspace.restore_text(legacy)
    with pytest.raises(ProtectionError, match="RESTORE_RECORD_UNVERIFIED"):
        workspace.restore_text(legacy, first.record_id)
    assert workspace.restore_text(legacy, first.record_id, confirmed=True)[0] == original


def test_label_like_text_of_the_original_is_never_restored_as_a_value(workspace):
    # QA-1.22: «[ИМЯ-1]» typed in a template became the first person's name when the unchanged
    # protected file was restored, and when pasted text was restored with the confirmed record.
    original = "Подпись: [ИМЯ-1] и [ТЕЛЕФОН-1].\nДоговор подписал Иван Петрович Сидоров, тел. +7 701 555 01 19.\n"
    output = workspace.protect(workspace.analyze_text(original).session_id, reversible=True)
    protected = output.content.decode()
    assert "Подпись: [ИМЯ-1] и [ТЕЛЕФОН-1]." in protected
    restored = workspace.restore(output.name, output.content)
    assert restored.content == original.encode() and restored.summary == {"restored": 2, "missing": 0}
    assert workspace.restore_text_left(protected) == (original, 2, 0)
    for confirmed in (False, True):
        assert workspace.restore_text(protected, confirmed=confirmed) == (original, 2)
        assert workspace.restore_text(protected, output.record_id, confirmed=confirmed) == (original, 2)
    # An edited copy: only the labels the protection wrote come back.
    edited = protected.replace("Договор", "Контракт")
    restored = workspace.restore("note.txt", edited.encode(), record_id=output.record_id).content.decode()
    assert restored == original.replace("Договор", "Контракт")
    # Markers removed by editing: a label that equals the original's own text is never guessed.
    with pytest.raises(ProtectionError, match="RESTORE_RECORD_MISMATCH"):
        workspace.restore_text(unmarked(protected), output.record_id, confirmed=True)


def test_labels_of_a_revoked_or_expired_record_say_that_restoration_ended(workspace):
    original = "Менеджер: Айгерим Сапарова\n"
    revoked = workspace.protect(workspace.analyze_text(original).session_id, reversible=True)
    workspace.revoke(revoked.record_id)
    edited = revoked.content.decode() + "Изменено.\n"
    for attempt in (lambda: workspace.restore_text(revoked.content.decode()),
                    lambda: workspace.restore("note.txt", edited.encode()),
                    lambda: workspace.restore("note.txt", revoked.content)):
        with pytest.raises(ProtectionError, match="AUTH_SCOPE_INVALID"):
            attempt()
    expired = workspace.protect(workspace.analyze_text(original).session_id, reversible=True)
    clock = workspace._clock
    workspace._clock = lambda: clock() + 400 * 86_400
    with pytest.raises(ProtectionError, match="AUTH_SCOPE_INVALID"):
        workspace.restore_text(expired.content.decode())
    workspace.forget(revoked.record_id)
    with pytest.raises(ProtectionError, match="RESTORE_RECORD_REQUIRED"):
        workspace.restore_text(revoked.content.decode())


# Editable review (BUG-019) ---------------------------------------------------------------------------

def _element(workspace, session, needle):
    page = workspace.preview(session.session_id)["elements"]
    entry = next(entry for entry in page if needle in entry["text"])
    return entry["index"], entry["text"]


def test_selection_inside_a_finding_replaces_its_boundary_and_undo_restores_it(workspace):
    session = workspace.analyze_text("Жобаға Әлихан Нұрланұлы Сәрсенов жетекшілік етеді.")
    index, text = _element(workspace, session, "Жобаға")
    start = text.index("Әлихан")
    item = workspace.mark(session.session_id, "PERSON", [[index, start, text.index(" жетекшілік")]])
    assert item.value == "Әлихан Нұрланұлы Сәрсенов"
    marks = workspace.preview(session.session_id)["elements"][0]["marks"]
    assert [(mark[0], mark[1]) for mark in marks] == [(start, text.index(" жетекшілік"))]
    output = workspace.protect(session.session_id, reversible=False)
    assert unmarked(output.content.decode()).startswith("Жобаға [ИМЯ-1] жетекшілік")
    workspace.remove_manual(session.session_id, item.item_id)  # undo
    assert {mark[2] for mark in workspace.preview(session.session_id)["elements"][0]["marks"]} != {item.item_id}


def test_split_merge_extend_and_reclassify(workspace):
    session = workspace.analyze_text("Контакты: Айгерим Сапарова, Ерлан Жаксыбеков; тел. 8 701 555 01 19.")
    index, text = _element(workspace, session, "Айгерим")
    # Merge two names into one range, then split it into two by two edits.
    merged = workspace.mark(session.session_id, "PERSON", [[index, text.index("Айгерим"), text.index(";")]])
    assert merged.value == "Айгерим Сапарова, Ерлан Жаксыбеков" and len(merged.replaces) >= 1
    first = workspace.mark(session.session_id, "PERSON", [[index, text.index("Айгерим"), text.index(",")]])
    second = workspace.mark(session.session_id, "ORGANIZATION", [[index, text.index("Ерлан"), text.index(";")]])
    effective = {item.item_id for item in workspace.effective_items(session)}
    assert merged.item_id not in effective and {first.item_id, second.item_id} <= effective
    output = unmarked(workspace.protect(session.session_id, reversible=False).content.decode())
    assert "[ИМЯ-1], [ОРГАНИЗАЦИЯ-1];" in output and "Айгерим" not in output and "Ерлан" not in output


def test_locked_findings_cannot_be_shortened_reclassified_or_kept_through_edits(workspace):
    session = workspace.analyze_text("Карта 4111 1111 1111 1111 и ИИН 900712300029.")
    index, text = _element(workspace, session, "Карта")
    card = text.index("4111")
    with pytest.raises(ProtectionError, match="REVIEW_LOCKED"):
        workspace.mark(session.session_id, "CREDIT_CARD", [[index, card, card + 4]])  # shorten
    with pytest.raises(ProtectionError, match="REVIEW_LOCKED"):
        workspace.mark(session.session_id, "PERSON", [[index, card, card + 19]])  # reclassify
    wider = workspace.mark(session.session_id, "CREDIT_CARD", [[index, text.index("Карта"), card + 19]])
    assert wider.locked  # an edit of a locked finding is itself locked
    with pytest.raises(ProtectionError, match="REVIEW_LOCKED"):
        workspace.protect(session.session_id, kept=frozenset({wider.item_id}))
    output = workspace.protect(session.session_id, reversible=False).content.decode()
    assert "4111" not in output and "900712300029" not in output


@pytest.mark.parametrize("spans", [
    [], [[0, 0]], [[0, -1, 3]], [[0, 3, 2]], [[0, 0, 10_000]], [[99, 0, 1]], [["0", 0, 1]], [[0, 0, 1.5]],
    [[0, 0, 1]] * 1001,
])
def test_manipulated_edit_requests_are_refused(workspace, spans):
    session = workspace.analyze_text("Айгерим Сапарова, +7 701 555 01 19")
    with pytest.raises(ProtectionError, match="REVIEW_INVALID|RESOURCE_LIMIT"):
        workspace.mark(session.session_id, "PERSON", spans)
    with pytest.raises(ProtectionError, match="REVIEW_INVALID"):
        workspace.mark(session.session_id, "NO_SUCH_CATEGORY", [[0, 0, 3]])


def test_correction_everywhere_and_typed_text_never_shrinks_protection(workspace):
    session = workspace.analyze_text("Жобаға Әлихан Нұрланұлы Сәрсенов кірді.\nЖобаға Әлихан Нұрланұлы Сәрсенов шықты.")
    index, text = _element(workspace, session, "кірді")
    item = workspace.mark(session.session_id, "PERSON", [[index, text.index("Әлихан"), text.index(" кірді")]],
                          everywhere=True)
    assert len(item.occurrences) == 2
    with pytest.raises(ProtectionError, match="REVIEW_OVERLAP"):
        workspace.add_manual(session.session_id, "Нұрланұлы", "PERSON")  # already inside a protected range


# Batch lifecycle (BUG-020, BUG-021) ---------------------------------------------------------------------

@pytest.fixture
def app(tmp_path, monkeypatch):
    from privacyguard.app.server import AppState

    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    workspace = Workspace(tmp_path / "data", object(), key_store=MemoryKeys(), sealer=SEALER)
    state = AppState(workspace, "test", home=tmp_path / "data", draft_sealer=SEALER)
    state.settings = {"theme": "system", "language": "ru", "profile": None}
    with serve(state) as base:
        yield base, state


def _batch(base, token, files):
    batch = json.loads(call(base, "POST", "/api/batch", json.dumps({"mode": "protect", "reversible": True}).encode(),
                            token)[2])["id"]
    for name, content in files:
        assert call(base, "POST", f"/api/batch/{batch}/files", content.encode(), token, {"X-File-Name": name})[0] == 200
    return batch


def _view(base, token, batch):
    for _ in range(400):
        view = json.loads(call(base, "GET", f"/api/batch/{batch}", token=token)[2])
        if view["state"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError("batch did not finish")


def test_batch_items_can_be_removed_and_duplicates_are_not_processed(app):
    base, state = app
    token = state.token
    batch = _batch(base, token, [("a.txt", "Айгерим Сапарова +7 701 555 01 19"), ("b.txt", "Ерлан Жаксыбеков"),
                                 ("a copy.txt", "Айгерим Сапарова +7 701 555 01 19"), ("c.txt", "Ли Ян, ИИН 900712300029")])
    view = json.loads(call(base, "GET", f"/api/batch/{batch}", token=token)[2])
    copy = next(item for item in view["items"] if item["name"] == "a copy.txt")
    assert copy["status"] == "duplicate" and copy["duplicate_of"] == "a.txt"
    assert copy["error"]["code"] == "BATCH_DUPLICATE"
    assert call(base, "POST", f"/api/batch/{batch}/start", b"", token)[0] == 200
    view = _view(base, token, batch)
    assert {item["name"]: item["status"] for item in view["items"]} == {
        "a.txt": "done", "b.txt": "done", "a copy.txt": "duplicate", "c.txt": "done"}
    ids = {item["name"]: item["id"] for item in view["items"]}
    status, _, body = call(base, "POST", f"/api/batch/{batch}/remove",
                           json.dumps({"items": [ids["a copy.txt"], ids["b.txt"]]}).encode(), token)
    assert status == 200
    view = json.loads(body)
    assert [item["name"] for item in view["items"]] == ["a.txt", "c.txt"] and view["total"] == 2
    archive = json.loads(call(base, "POST", f"/api/batch/{batch}/export", b"", token)[2])
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(call(base, "GET", f"/api/downloads/{archive['download']}", token=token)[2])
                            ).namelist()
    assert sorted(names) == ["PrivacyGuard-отчёт.csv", "a (защищено).txt", "c (защищено).txt"]
    for bad in ({"items": []}, {"items": ["nope"]}, {"items": "x"}, {}):
        status, _, body = call(base, "POST", f"/api/batch/{batch}/remove", json.dumps(bad).encode(), token)
        assert status in (400, 404)


def test_running_item_is_removed_without_touching_the_rest(app, monkeypatch):
    from privacyguard.app import enterprise

    base, state = app
    token = state.token
    batch = _batch(base, token, [(f"f{index}.txt", f"Айгерим Сапарова {index}") for index in range(3)])
    original = enterprise.BatchManager._process
    started = []

    def slow(self, batch_obj, item, progress):
        started.append(item.name)
        if item.name == "f1.txt":
            for _ in range(200):
                time.sleep(0.02)
                progress("", 0.1)
        return original(self, batch_obj, item, progress)

    monkeypatch.setattr(enterprise.BatchManager, "_process", slow)
    call(base, "POST", f"/api/batch/{batch}/start", b"", token)
    for _ in range(200):
        view = json.loads(call(base, "GET", f"/api/batch/{batch}", token=token)[2])
        running = next((item for item in view["items"] if item["status"] == "running"), None)
        if running and running["name"] == "f1.txt":
            break
        time.sleep(0.02)
    call(base, "POST", f"/api/batch/{batch}/remove", json.dumps({"items": [running["id"]]}).encode(), token)
    view = _view(base, token, batch)
    assert {item["name"]: item["status"] for item in view["items"]} == {"f0.txt": "done", "f2.txt": "done"}


def test_standalone_text_after_an_expired_batch_does_not_use_it(app):
    base, state = app
    token = state.token
    batch = _batch(base, token, [("a.txt", "Айгерим Сапарова +7 701 555 01 19")])
    call(base, "POST", f"/api/batch/{batch}/start", b"", token)
    item = _view(base, token, batch)["items"][0]["id"]
    review = wait(base, token, json.loads(call(base, "POST", f"/api/batch/{batch}/items/{item}/review", b"",
                                               token)[2])["job"])["result"]
    assert review["batch"] == [batch, item]
    state.batches.remove(batch)  # the batch expires while its file is open for review
    status, _, body = call(base, "POST", f"/api/sessions/{review['session']}/protect",
                           json.dumps({"kept": [], "reversible": True}).encode(), token)
    result = wait(base, token, json.loads(body)["job"])
    assert result["state"] == "done" and result["result"]["batch"] == "gone"
    # A new standalone text has no batch at all, and an old client field is refused.
    view = wait(base, token, json.loads(call(base, "POST", "/api/analyze-text", json.dumps(
        {"text": "Ерлан Жаксыбеков"}).encode(), token)[2])["job"])["result"]
    assert view["batch"] is None
    status, _, body = call(base, "POST", f"/api/sessions/{view['session']}/protect",
                           json.dumps({"kept": [], "reversible": True}).encode(), token)
    result = wait(base, token, json.loads(body)["job"])
    assert result["state"] == "done" and "batch" not in result["result"]
    status, _, body = call(base, "POST", f"/api/sessions/{view['session']}/protect",
                           json.dumps({"kept": [], "batch": [batch, item]}).encode(), token)
    assert status == 400


def test_window_mark_returns_the_ranges_for_undo_and_redo(app):
    base, state = app
    token = state.token
    view = wait(base, token, json.loads(call(base, "POST", "/api/analyze-text", json.dumps(
        {"text": "Жобаға Әлихан Нұрланұлы Сәрсенов жетекшілік етеді."}).encode(), token)[2])["job"])["result"]
    session = view["session"]
    page = json.loads(call(base, "GET", f"/api/sessions/{session}/preview", token=token)[2])
    entry = page["elements"][0]
    start = entry["text"].index("Әлихан")
    body = {"spans": [[entry["index"], start, start + len("Әлихан Нұрланұлы Сәрсенов")]], "category": "PERSON"}
    status, _, raw = call(base, "POST", f"/api/sessions/{session}/mark", json.dumps(body).encode(), token)
    data = json.loads(raw)
    assert status == 200 and data["spans"] == body["spans"] and data["category"] == "PERSON"
    assert call(base, "POST", f"/api/sessions/{session}/unmark", json.dumps({"item": data["added"]}).encode(),
                token)[0] == 200
    status, _, raw = call(base, "POST", f"/api/sessions/{session}/mark", json.dumps(body).encode(), token)
    assert status == 200  # redo
    for bad in ({"spans": [[0, 0, 1]], "category": "PERSON", "everywhere": "yes"},
                {"spans": "0:1", "category": "PERSON"}, {"spans": [[0, 0, 1]], "category": "X" * 65}):
        assert call(base, "POST", f"/api/sessions/{session}/mark", json.dumps(bad).encode(), token)[0] == 400


# detection.v23 ---------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rules():
    return Detector(ner_model=None)


def _found(detector, text, language="ru"):
    return {(finding.entity_type, text[finding.start:finding.end])
            for finding in detector.detect(Segment("synthetic", text), language=language)}


@pytest.mark.parametrize(("language", "text", "expected"), [
    ("ru", "ДОГОВОР № 47/2026", ("CONTRACT_NUMBER", "47/2026")),
    ("ru", "Договор № NS-2026-048 от 15 января 2026 года.", ("CONTRACT_NUMBER", "NS-2026-048")),
    ("ru", "Контракт MIX-2026-015 подписан.", ("CONTRACT_NUMBER", "MIX-2026-015")),
    ("ru", "Договор поставки от 15.01.2026 № 12-П.", ("CONTRACT_NUMBER", "12-П")),
    ("en", "Contract No. NS-2026-048 is signed.", ("CONTRACT_NUMBER", "NS-2026-048")),
    ("kk", "№ 47/2026 шарт бойынша.", ("CONTRACT_NUMBER", "47/2026")),
    ("ru", "Покупатель выплачивает аванс в размере 30% от стоимости.", ("COMMERCIAL_TERMS", "30%")),
    ("ru", "Предоплата 25% вносится до подписания.", ("COMMERCIAL_TERMS", "25%")),
    ("en", "Advance payment of 40% is due upon signing.", ("COMMERCIAL_TERMS", "40%")),
    ("ru", "Стоимость работ составляет 875 000 тенге.", ("COMMERCIAL_AMOUNT", "875 000 тенге")),
    ("ru", "Общая сумма 5 000 000 тенге.", ("COMMERCIAL_AMOUNT", "5 000 000 тенге")),
    ("kk", "Сатып алушы 2 450 000 теңгені төлейді.", ("COMMERCIAL_AMOUNT", "2 450 000 теңгені")),
    ("kk", "Қалған 850 000 теңгені аударады.", ("COMMERCIAL_AMOUNT", "850 000 теңгені")),
    ("en", "The fee is EUR 45,000 plus USD 125,000.", ("COMMERCIAL_AMOUNT", "USD 125,000")),
    ("en", "The fee is EUR 45,000 plus USD 125,000.", ("COMMERCIAL_AMOUNT", "EUR 45,000")),
    # detection.v24 (QA-1.22): a sum repeated in words is hidden whole, words and kopecks included.
    ("ru", "Стоимость договора составляет 2 500 000 (два миллиона пятьсот тысяч) рублей 00 копеек.",
     ("COMMERCIAL_AMOUNT", "2 500 000 (два миллиона пятьсот тысяч) рублей 00 копеек")),
    ("ru", "Сумма договора: 15 000 000 (пятнадцать миллионов) тенге.",
     ("COMMERCIAL_AMOUNT", "15 000 000 (пятнадцать миллионов) тенге")),
    ("kk", "Шарттың құны 850 000 (сегіз жүз елу мың) теңге.", ("COMMERCIAL_AMOUNT", "850 000 (сегіз жүз елу мың) теңге")),
    ("en", "The price is 10,000 (ten thousand) USD.", ("COMMERCIAL_AMOUNT", "10,000 (ten thousand) USD")),
    # A passport named with its country (detection.v24, QA-1.22).
    ("ru", "Паспорт РФ 45 10 123456 выдан ОВД.", ("DOCUMENT_NUMBER", "45 10 123456")),
    ("ru", "Паспорт гражданина Республики Казахстан: N12345678.", ("DOCUMENT_NUMBER", "N12345678")),
    ("ru", "паспорт гражданина РФ серия 45 10 № 123456", ("DOCUMENT_NUMBER", "123456")),
    ("ru", "паспорт гражданина РФ серия 45 10 № 123456", ("DOCUMENT_NUMBER", "45 10")),
])
def test_contract_numbers_terms_and_amounts(rules, language, text, expected):
    assert expected in _found(rules, text, language)


@pytest.mark.parametrize(("language", "text"), [
    ("ru", "Номер 12/2026 страницы и дата 15.01.2026."),
    ("ru", "Рост 25% за год, температура 40%, количество 30 штук."),
    ("ru", "Договор от 15.01.2026 заключён."),
    ("en", "The contractor No. 7 arrived in 2026."),
    ("ru", "Купили яблоки за 1500 тенге."),
    ("ru", "Оплата в течение 15 (пятнадцати) рабочих дней."),
    ("ru", "Паспорт РФ получен в 2015 году."),
])
def test_ordinary_numbers_dates_and_percentages_stay_readable(rules, language, text):
    assert not {entity for entity, _ in _found(rules, text, language)} & {
        "CONTRACT_NUMBER", "COMMERCIAL_TERMS", "COMMERCIAL_AMOUNT", "DOCUMENT_NUMBER"}


def test_salutation_and_case_word_are_not_part_of_a_name(rules):
    found = _found(rules, "Жобаға Әлихан Нұрланұлы Сәрсенов жетекшілік етеді.", "kk")
    assert ("PERSON", "Әлихан Нұрланұлы Сәрсенов") in found
    assert not any(value.startswith("Жобаға") for _, value in found)
    found = _found(rules, "Құрметті Айгерім Ерланқызы Қасымова, хатыңызды алдық.", "kk")
    assert not any(value.startswith("Құрметті") for _, value in found)
    # A given name ending like a case form still starts a name («Нұрсұлтан», «Ольга»).
    assert ("PERSON", "Нұрсұлтан Әбішұлы Назарбаев") in _found(rules, "Нұрсұлтан Әбішұлы Назарбаев келді.", "kk")


def test_model_findings_keep_dots_of_abbreviations_only(workspace):
    session = workspace.analyze_text("ТОО «Альтаир Демо» и Альтаир Демо. Northstar Demo Technologies Ltd. работает.\n"
                                     "ҚЫЗМЕТТІК ХАТ\nINTERNATIONAL PROJECT\nАО «КАЗМУНАЙГАЗ» подписало.")
    values = {item.value for item in session.items.values()}
    assert "Альтаир Демо" in values and "Альтаир Демо." not in values
    assert not values & {"ҚЫЗМЕТТІК ХАТ", "INTERNATIONAL PROJECT"}
    assert "АО «КАЗМУНАЙГАЗ»" in values


def test_range_in_an_excel_cell_covers_its_shared_string_and_the_review_hides_template_noise(workspace, xlsx_bytes):
    blob = xlsx_bytes()
    session = workspace.analyze("book.xlsx", blob)
    page = workspace.preview(session.session_id)["elements"]
    assert not any(entry["where"] == "" and entry["text"] == "contact@example.test" for entry in page)
    cell = next(entry for entry in page if entry["text"] == "contact@example.test")
    item = workspace.mark(session.session_id, "SENSITIVE_OTHER", [[cell["index"], 0, len("contact@example.test")]])
    assert {path[-1] for path, _, _ in item.occurrences} == {"string.1", "cell.5"}
    assert next(entry for entry in workspace.effective_items(session) if entry.item_id == item.item_id).occurrences \
        == [occurrence for occurrence in item.occurrences if occurrence[0][-1] != "string.1"]
    output = workspace.protect(session.session_id, reversible=True)
    assert b"contact@" not in output.content and b"example.test" not in output.content.replace(b"Hidden example", b"")
    assert workspace.restore(output.name, output.content).summary["missing"] == 0


def test_slide_masters_are_checked_but_not_listed_in_the_review(workspace, pptx_bytes):
    session = workspace.analyze("deck.pptx", pptx_bytes())
    places = [entry["place"] for entry in workspace.preview(session.session_id)["elements"]]
    masters = [element for element in session.document.elements
               if any(part.split(".", 1)[0] in ("slide_master", "slide_layout") for part in element.locator.path)]
    assert masters and ["master"] not in places


def test_edit_beside_a_column_suggestion_keeps_the_findings_inside_the_cell(workspace):
    blob = "ФИО;Город\r\nКод-4092: Айгерім Сейітова (архив);Алматы\r\n".encode("utf-8")
    session = workspace.analyze("people.csv", blob)
    cell_text = "Код-4092: Айгерім Сейітова (архив)"
    assert any(item.source == "column" and item.value == cell_text for item in session.items.values())
    cell = next(entry for entry in workspace.preview(session.session_id)["elements"] if entry["text"] == cell_text)
    # Only the code is marked by hand: the name found inside the cell stays hidden.
    workspace.mark(session.session_id, "SENSITIVE_OTHER", [[cell["index"], 0, len("Код-4092")]])
    output = unmarked(workspace.protect(session.session_id, reversible=False).content.decode())
    assert "Код-4092" not in output and "Сейітова" not in output


def test_a_wrong_draft_field_is_named_as_a_draft_error_not_a_damaged_policy(app):
    base, state = app
    token = state.token
    draft = json.loads(call(base, "GET", "/api/admin", token=token)[2])["draft"]
    draft["policy_id"] = "acme-qa"  # a hyphen is not allowed in the code
    status, _, body = call(base, "POST", "/api/admin/draft", json.dumps(draft).encode(), token)
    assert status == 400 and json.loads(body)["error"]["code"] == "ORG_DRAFT_INVALID"
    draft["policy_id"] = "acme_qa"
    assert call(base, "POST", "/api/admin/draft", json.dumps(draft).encode(), token)[0] == 200
    # A deployable file that fails validation is still reported as a damaged policy.
    status, _, body = call(base, "POST", "/api/admin/import", b'{"schema": "nonsense"}', token)
    assert status == 400 and json.loads(body)["error"]["code"] != "ORG_DRAFT_INVALID"


def test_long_document_repeat_propagation_exceeds_128_and_covers_all_caps_and_suffix():
    from privacyguard.document_ir import (
        CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
    )
    from privacyguard.ingestion import _propagate_document_repeats
    from privacyguard.policies import Action, PolicyContext, PolicyDecision, Profile, _decide_span
    from privacyguard.detection import DetectionReport, Evidence, Finding
    from privacyguard.segments import Segment
    from privacyguard.validation import Validation

    # Build a synthetic document with 160 distinct organizations on paragraph 1, repeated on paragraph 2,
    # plus an English corporation repeated in ALL CAPS and without its trailing ", Inc." suffix.
    orgs = [f"Alpha Holdings {i:03d} Corp" for i in range(160)]
    p1 = "\n".join(orgs) + "\nAcme Technologies, Inc. signed the agreement."
    p2 = "\n".join(orgs) + "\nACME TECHNOLOGIES, INC. and Acme Technologies agreed to the terms."
    inv = (InventoryItem(("document",), "document"), InventoryItem(("body",), "body"),
           InventoryItem(("body", "paragraph.1"), "value"), InventoryItem(("body", "paragraph.2"), "value"))
    el1 = DocumentElement(Locator(("body", "paragraph.1")), ValueKind.TEXT, Segment("s1", p1))
    el2 = DocumentElement(Locator(("body", "paragraph.2")), ValueKind.TEXT, Segment("s2", p2))
    doc = DocumentIR("d1", 1, DocumentFormat.TEXT, CoverageReport(inv, frozenset(i.path for i in inv), ()), (el1, el2))
    ctx = PolicyContext(channel="local", access_granted=True, coverage_complete=True)

    spans1 = []
    for name in (*orgs, "Acme Technologies, Inc."):
        start = p1.index(name)
        ev = Evidence("ORGANIZATION", start, start + len(name), "ner.organization.v1", 0.9, Validation.CONTEXTUAL, 1)
        spans1.append(_decide_span(Finding("s1", start, start + len(name), (ev,), False), Profile.FINANCIAL_ANALYSIS, ctx))
    d1 = PolicyDecision(Action.MASK, ("MATCH_UNCONFIRMED",), Profile.FINANCIAL_ANALYSIS, "local",
                        DetectionReport("s1", "mixed", tuple(s.finding for s in spans1), (), ()), tuple(spans1), "detection.v28")
    d2 = PolicyDecision(Action.ALLOW, ("LOCAL_ACCESS",), Profile.FINANCIAL_ANALYSIS, "local",
                        DetectionReport("s2", "mixed", (), (), ()), (), "detection.v28")

    updated = _propagate_document_repeats(doc, [(el1.locator.path, d1), (el2.locator.path, d2)],
                                          profile=Profile.FINANCIAL_ANALYSIS, context=ctx)
    found_p2 = {p2[sp.finding.start:sp.finding.end] for sp in updated[1][1].spans}
    assert len(orgs) == 160
    assert all(name in found_p2 for name in orgs)
    assert "ACME TECHNOLOGIES, INC." in found_p2
    assert "Acme Technologies" in found_p2


def test_structured_non_name_skipped_in_all_scope():
    from privacyguard.detection_ner import _scope_matches

    assert not _scope_matches("all", "user123@example.kz")
    assert not _scope_matches("all", "https://example.org/invoice/123")
    assert not _scope_matches("all", "15000 KZT")
    assert _scope_matches("all", "Иван Петров")
    assert _scope_matches("all", "Иван Петров user123@example.kz")


def test_mixed_language_routing_covers_kazakh_without_special_letters_and_ru_orgs_in_kk():
    from privacyguard.detection_ner import _scope_matches

    # Kazakh administrative/org text written in common Cyrillic without әғқңөұүһі still routes to kazakh.
    assert _scope_matches("kazakh", "Алматы облысы билим баскармасы")
    assert _scope_matches("kazakh", "ЖШС Алатау Строй")
    # Pure Russian prose does not trigger kazakh scope.
    assert not _scope_matches("kazakh", "Министерство финансов Российской Федерации")
    # Kazakh segment embedding a Russian organization (no Latin letters) also routes to non_kazakh.
    assert _scope_matches("non_kazakh", "Қазақстандық компания ООО «Сбербанк» арқылы төлем жасады.")
    assert _scope_matches("non_kazakh", "Бұл келісім ПАО «Газпром» өкілдерімен жасалды.")
    # Pure Kazakh administrative text without Latin or Russian org cues stays on kazakh only.
    assert not _scope_matches("non_kazakh", "Ақмола облысы Бурабай ауданының әкімдігі шешім қабылдады.")


def test_document_level_inflected_repeats_aliases_initials_and_fragments():
    from privacyguard.detection import DetectionReport, Evidence, Finding
    from privacyguard.document_ir import (
        CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
    )
    from privacyguard.ingestion import _propagate_document_repeats, analyze_document
    from privacyguard.linking import link
    from privacyguard.policies import Action, PolicyContext, PolicyDecision, Profile, _decide_span
    from privacyguard.segments import Segment
    from privacyguard.validation import Validation

    # 1. Inflected Russian/Kazakh repeats, ALL-CAPS <-> Title-Case, camelCase acronym, and unique initials.
    p1 = (
        "Иванов Иван Петрович подписал договор с АҚ «ҚазМұнайГаз» (бұдан әрі – «ҚМГ») и "
        "ACME TECHNOLOGIES, INC."
    )
    p2 = (
        "Оплата направлена Иванову Ивану Петровичу (И.П. Иванов) от имени ҚМГ и Acme Technologies. "
        "Также уведомлен ТОО Береке Агро."
    )
    p3 = "Представитель Береке Агроның подтвердил получение письма."
    inv = (
        InventoryItem(("document",), "document"),
        InventoryItem(("body",), "body"),
        InventoryItem(("body", "paragraph.1"), "value"),
        InventoryItem(("body", "paragraph.2"), "value"),
        InventoryItem(("body", "paragraph.3"), "value"),
    )
    els = (
        DocumentElement(Locator(("body", "paragraph.1")), ValueKind.TEXT, Segment("s1", p1)),
        DocumentElement(Locator(("body", "paragraph.2")), ValueKind.TEXT, Segment("s2", p2)),
        DocumentElement(Locator(("body", "paragraph.3")), ValueKind.TEXT, Segment("s3", p3)),
    )
    doc = DocumentIR("d2", 1, DocumentFormat.TEXT, CoverageReport(inv, frozenset(i.path for i in inv), ()), els)
    ctx = PolicyContext(channel="local", access_granted=True, coverage_complete=True)

    def _dec(sid, text, items):
        spans = []
        for ent, val in items:
            s = text.index(val)
            ev = Evidence(ent, s, s + len(val), "ner.test.v1", 0.9, Validation.CONTEXTUAL, 1)
            spans.append(_decide_span(Finding(sid, s, s + len(val), (ev,), False), Profile.FINANCIAL_ANALYSIS, ctx))
        act = Action.MASK if spans else Action.ALLOW
        return PolicyDecision(act, ("MATCH_UNCONFIRMED",) if spans else ("LOCAL_ACCESS",),
                              Profile.FINANCIAL_ANALYSIS, "local",
                              DetectionReport(sid, "mixed", tuple(sp.finding for sp in spans), (), ()),
                              tuple(spans), "detection.v30")

    planned = [
        (els[0].locator.path, _dec("s1", p1, [
            ("PERSON", "Иванов Иван Петрович"),
            ("ORGANIZATION", "АҚ «ҚазМұнайГаз»"),
            ("ORGANIZATION", "ACME TECHNOLOGIES, INC."),
        ])),
        (els[1].locator.path, _dec("s2", p2, [("ORGANIZATION", "ТОО Береке Агро")])),
        (els[2].locator.path, _dec("s3", p3, [])),
    ]
    updated = _propagate_document_repeats(doc, planned, profile=Profile.FINANCIAL_ANALYSIS, context=ctx)
    found_p2 = {p2[sp.finding.start:sp.finding.end] for sp in updated[1][1].spans}
    found_p3 = {p3[sp.finding.start:sp.finding.end] for sp in updated[2][1].spans}
    assert "Иванову Ивану Петровичу" in found_p2
    assert "И.П. Иванов" in found_p2
    assert "ҚМГ" in found_p2
    assert "Acme Technologies" in found_p2
    assert "Береке Агроның" in found_p3

    # 2. Acronym linking links ҚМГ <-> АҚ «ҚазМұнайГаз» and INS <-> Immigration and Naturalization Service.
    groups = link([
        ("ORGANIZATION", "АҚ «ҚазМұнайГаз»"),
        ("ORGANIZATION", "ҚМГ"),
        ("ORGANIZATION", "Immigration and Naturalization Service"),
        ("ORGANIZATION", "INS"),
    ])
    assert groups[("ORGANIZATION", "АҚ «ҚазМұнайГаз»")] == groups[("ORGANIZATION", "ҚМГ")]
    assert groups[("ORGANIZATION", "Immigration and Naturalization Service")] == groups[("ORGANIZATION", "INS")]
    assert groups[("ORGANIZATION", "ҚМГ")] != groups[("ORGANIZATION", "INS")]

    # 3. Cross-element fragmented quote and label-value cell recovery through analyze_document.
    f_inv = (
        InventoryItem(("document",), "document"),
        InventoryItem(("body",), "body"),
        InventoryItem(("body", "paragraph.1"), "value"),
        InventoryItem(("body", "paragraph.2"), "value"),
        InventoryItem(("body", "paragraph.3"), "value"),
        InventoryItem(("body", "paragraph.4"), "value"),
    )
    f_els = (
        DocumentElement(Locator(("body", "paragraph.1")), ValueKind.TEXT, Segment("f1", "Договор заключен с ТОО «Береке")),
        DocumentElement(Locator(("body", "paragraph.2")), ValueKind.TEXT, Segment("f2", "Агро» на поставку оборудования.")),
        DocumentElement(Locator(("body", "paragraph.3")), ValueKind.TEXT, Segment("f3", "Договор №:")),
        DocumentElement(Locator(("body", "paragraph.4")), ValueKind.TEXT, Segment("f4", "NS-2026-048")),
    )
    f_doc = DocumentIR("d3", 1, DocumentFormat.TEXT, CoverageReport(f_inv, frozenset(i.path for i in f_inv), ()), f_els)
    analysis = analyze_document(f_doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    p1_vals = {f_els[0].segment.text[sp.finding.start:sp.finding.end] for sp in analysis.decisions[0][1].spans}
    p2_vals = {f_els[1].segment.text[sp.finding.start:sp.finding.end] for sp in analysis.decisions[1][1].spans}
    p4_vals = {f_els[3].segment.text[sp.finding.start:sp.finding.end] for sp in analysis.decisions[3][1].spans}
    assert any("Береке" in v for v in p1_vals)
    assert any("Агро" in v for v in p2_vals)
    assert "NS-2026-048" in p4_vals


def test_kazakh_corporate_court_and_inflected_legal_suffix_rules():
    from privacyguard.detection import Detector
    from privacyguard.segments import Segment

    detector = Detector(ner_model=None)
    samples = [
        ("«Береке Агро» ЖШС-нің өкілі шартқа қол қойды.", "ORGANIZATION", "«Береке Агро» ЖШС-нің"),
        ("«ҚазМұнайГаз» акционерлік қоғамының шешімі.", "ORGANIZATION", "«ҚазМұнайГаз» акционерлік қоғамының"),
        ("«Алатау» жауапкершілігі шектеулі серіктестігіне төлем.", "ORGANIZATION", "«Алатау» жауапкершілігі шектеулі серіктестігіне"),
        ("Қазақстан Республикасының Жоғарғы сотының қаулысы.", "ORGANIZATION", "Қазақстан Республикасының Жоғарғы сотының"),
    ]
    for text, expected_cat, expected_sub in samples:
        report = detector.scan(Segment("kk-org", text), language="kk")
        hits = [text[f.start:f.end] for f in report.findings if f.entity_type == expected_cat]
        assert any(expected_sub in h for h in hits), f"missed {expected_sub!r} in {hits!r}"


def test_defined_organization_acronyms_are_found_and_propagated_with_case_endings():
    """detection.v33: «<name ending in an organization head> (ACRONYM)» defines both as organizations,
    and every later acronym, «ЕҚЫҰ-ның» included, is protected; tax and database acronyms are not."""
    from privacyguard.document_ir import (
        CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
    )
    from privacyguard.ingestion import _defined_acronyms, analyze_document
    from privacyguard.policies import Profile

    texts = ("Министр Еуропадағы қауіпсіздік және ынтымақтастық ұйымының (ЕҚЫҰ) кеңесіне қатысты.",
             "ЕҚЫҰ-ның рөлі туралы айтылды, ЕҚЫҰ шеңберінде жұмыс жалғасады.",
             "Жалпы ішкі өнім (ЖІӨ) өсті, Ұлттық білім беру дерекқоры (ҰБДҚ) толықтырылды.")
    assert [(texts[0][a:b], texts[0][c:d]) for a, b, c, d in _defined_acronyms(texts[0])] == [
        ("Еуропадағы қауіпсіздік және ынтымақтастық ұйымының", "ЕҚЫҰ")]
    assert not list(_defined_acronyms(texts[2]))
    inventory = [InventoryItem(("document",), "document"), InventoryItem(("body",), "body")]
    elements = []
    for index, text in enumerate(texts, 1):
        path = ("body", f"paragraph.{index}")
        inventory.append(InventoryItem(path, "value"))
        elements.append(DocumentElement(Locator(path), ValueKind.TEXT, Segment(f"a{index}", text)))
    document = DocumentIR("acronyms", 1, DocumentFormat.TEXT,
                          CoverageReport(tuple(inventory), frozenset(i.path for i in inventory), ()), tuple(elements))
    analysis = analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    found = [{texts[i][sp.finding.start:sp.finding.end] for sp in decision.spans}  # hidden in any category
             for i, (_, decision) in enumerate(analysis.decisions)]
    assert any("ЕҚЫҰ" in value for value in found[0]) and any("ынтымақтастық ұйымының" in value for value in found[0])
    assert {"ЕҚЫҰ-ның", "ЕҚЫҰ"} <= found[1]
    assert not any(value in {"ЖІӨ", "ҰБДҚ"} for value in found[2])


def test_v17_kazakh_morphological_case_variant_and_quoted_brand_repeat_propagation():
    """detection.v36: case-variant & hyphen-inflected brand repeats («КаР-Тел» -> «Кар-Тел»,
    «Кар-Тел-ге»), Kazakh possessive+case multi-word repeats (««Бәйтерек» холдингі» ->
    ««Бәйтерек» холдингінің», «Бәйтеректің», ««Бәйтерек» ұлттық инвестициялық холдингінің»),
    and adverse non-propagation of lowercase, generic contract words, and place names."""
    from privacyguard.detection import DetectionReport, Evidence, Finding
    from privacyguard.document_ir import (
        CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
    )
    from privacyguard.ingestion import _propagate_document_repeats
    from privacyguard.policies import Action, PolicyContext, PolicyDecision, Profile, _decide_span
    from privacyguard.segments import Segment
    from privacyguard.validation import Validation

    p1 = (
        "«КаР-Тел» ЖШС (бұдан әрі – «КаР-Тел») және «Бәйтерек» холдингі мен «Қарқаралы» ЖШС "
        "арасында келісім жасалды."
    )
    p2 = (
        "Кар-Тел компаниясы міндеттемелерді орындайды және Кар-Тел-ге хабарлама жіберіледі. "
        "Сонымен қатар «Бәйтерек» холдингінің және «Бәйтерек» ұлттық инвестициялық холдингінің "
        "өкілдері Бәйтеректің шешімін қолдады."
    )
    p3 = (
        "Төменгі регистрдегі кар-тел, сондай-ақ Компания, Холдинг, Тараптар, Шарт, Кодекс "
        "және Қарқаралы ауданының аумағында деген сөздер бүркемеленбеуі тиіс."
    )
    inv = (
        InventoryItem(("document",), "document"),
        InventoryItem(("body",), "body"),
        InventoryItem(("body", "paragraph.1"), "value"),
        InventoryItem(("body", "paragraph.2"), "value"),
        InventoryItem(("body", "paragraph.3"), "value"),
    )
    els = (
        DocumentElement(Locator(("body", "paragraph.1")), ValueKind.TEXT, Segment("s1", p1)),
        DocumentElement(Locator(("body", "paragraph.2")), ValueKind.TEXT, Segment("s2", p2)),
        DocumentElement(Locator(("body", "paragraph.3")), ValueKind.TEXT, Segment("s3", p3)),
    )
    doc = DocumentIR("v17-rep", 1, DocumentFormat.TEXT, CoverageReport(inv, frozenset(i.path for i in inv), ()), els)
    ctx = PolicyContext(channel="local", access_granted=True, coverage_complete=True)

    spans1 = []
    for val in ("«КаР-Тел» ЖШС", "«Бәйтерек» холдингі", "«Қарқаралы» ЖШС"):
        s = p1.index(val)
        ev = Evidence("ORGANIZATION", s, s + len(val), "ner.organization.v1", 0.9, Validation.CONTEXTUAL, 1)
        spans1.append(_decide_span(Finding("s1", s, s + len(val), (ev,), False), Profile.FINANCIAL_ANALYSIS, ctx))
    d1 = PolicyDecision(Action.MASK, ("MATCH_UNCONFIRMED",), Profile.FINANCIAL_ANALYSIS, "local",
                        DetectionReport("s1", "mixed", tuple(sp.finding for sp in spans1), (), ()),
                        tuple(spans1), "detection.v36")
    d2 = PolicyDecision(Action.ALLOW, ("LOCAL_ACCESS",), Profile.FINANCIAL_ANALYSIS, "local",
                        DetectionReport("s2", "mixed", (), (), ()), (), "detection.v36")
    d3 = PolicyDecision(Action.ALLOW, ("LOCAL_ACCESS",), Profile.FINANCIAL_ANALYSIS, "local",
                        DetectionReport("s3", "mixed", (), (), ()), (), "detection.v36")

    updated = _propagate_document_repeats(
        doc, [(els[0].locator.path, d1), (els[1].locator.path, d2), (els[2].locator.path, d3)],
        profile=Profile.FINANCIAL_ANALYSIS, context=ctx,
    )
    found_p2 = {p2[sp.finding.start:sp.finding.end] for sp in updated[1][1].spans}
    found_p3 = {p3[sp.finding.start:sp.finding.end] for sp in updated[2][1].spans}

    assert "Кар-Тел" in found_p2
    assert "Кар-Тел-ге" in found_p2
    assert "«Бәйтерек» холдингінің" in found_p2
    assert "«Бәйтерек» ұлттық инвестициялық холдингінің" in found_p2
    assert "Бәйтеректің" in found_p2
    # Adverse non-propagation: lowercase, generic contract words, and territorial place name stay untouched.
    assert not found_p3


def test_v17_linking_quoted_brands_acronyms_and_adverse_non_merges():
    """detection.v36: link Kazakh quoted brand variants, trailing group descriptor, prefix/qualified
    acronyms, and joined spellings while strictly separating distinct org types, subdivisions,
    and ambiguous acronyms."""
    from privacyguard.linking import link

    # Positive linking
    g = link([
        ("ORGANIZATION", "«Бәйтерек» ұлттық инвестициялық холдингі"),
        ("ORGANIZATION", "«Бәйтерек» холдингінің"),
        ("ORGANIZATION", "Бәйтерек"),
        ("ORGANIZATION", "«Даму» кәсіпкерлікті дамыту қорының"),
        ("ORGANIZATION", "«Даму» қоры"),
        ("ORGANIZATION", "VEON тобы"),
        ("ORGANIZATION", "VEON"),
        ("ORGANIZATION", "Азаматтық хал актілерін тіркеу қызметі"),
        ("ORGANIZATION", "АХАТ"),
        ("ORGANIZATION", "ҚР Ұлттық Банкі"),
        ("ORGANIZATION", "ҚР ҰБ"),
        ("ORGANIZATION", '"АТФ Банк" Ашық акционерлік қоғамы'),
        ("ORGANIZATION", "«АТФБанк» АО-ның"),
        ("ORGANIZATION", "«АТФ Банк» АҚ"),
    ])
    assert g[("ORGANIZATION", "«Бәйтерек» ұлттық инвестициялық холдингі")] == g[("ORGANIZATION", "«Бәйтерек» холдингінің")]
    assert g[("ORGANIZATION", "«Бәйтерек» холдингінің")] == g[("ORGANIZATION", "Бәйтерек")]
    assert g[("ORGANIZATION", "«Даму» кәсіпкерлікті дамыту қорының")] == g[("ORGANIZATION", "«Даму» қоры")]
    assert g[("ORGANIZATION", "VEON тобы")] == g[("ORGANIZATION", "VEON")]
    assert g[("ORGANIZATION", "Азаматтық хал актілерін тіркеу қызметі")] == g[("ORGANIZATION", "АХАТ")]
    assert g[("ORGANIZATION", "ҚР Ұлттық Банкі")] == g[("ORGANIZATION", "ҚР ҰБ")]
    assert g[("ORGANIZATION", '"АТФ Банк" Ашық акционерлік қоғамы')] == g[("ORGANIZATION", "«АТФБанк» АО-ның")]
    assert g[("ORGANIZATION", "«АТФБанк» АО-ның")] == g[("ORGANIZATION", "«АТФ Банк» АҚ")]
    assert g[("ORGANIZATION", "Бәйтерек")] != g[("ORGANIZATION", "«Даму» қоры")]

    # Adverse non-merges: conflicting org types, subdivisions, similar generic names, ambiguous acronyms.
    adverse = link([
        ("ORGANIZATION", "«Алтын» банкі"),
        ("ORGANIZATION", "«Алтын» қоры"),
        ("ORGANIZATION", "«Бәйтерек» холдингі"),
        ("ORGANIZATION", "«Бәйтерек» холдингінің Басқармасы"),
        ("ORGANIZATION", "«Бәйтерек» филиалы"),
        ("ORGANIZATION", "Өнеркәсіпті дамыту қоры"),
        ("ORGANIZATION", "Кәсіпкерлікті дамыту қоры"),
        ("ORGANIZATION", "Алматы Банк Вест"),
        ("ORGANIZATION", "Астана Бизнес Вектор"),
        ("ORGANIZATION", "АБВ"),
    ])
    assert adverse[("ORGANIZATION", "«Алтын» банкі")] != adverse[("ORGANIZATION", "«Алтын» қоры")]
    assert adverse[("ORGANIZATION", "«Бәйтерек» холдингі")] != adverse[("ORGANIZATION", "«Бәйтерек» холдингінің Басқармасы")]
    assert adverse[("ORGANIZATION", "«Бәйтерек» холдингі")] != adverse[("ORGANIZATION", "«Бәйтерек» филиалы")]
    assert adverse[("ORGANIZATION", "Өнеркәсіпті дамыту қоры")] != adverse[("ORGANIZATION", "Кәсіпкерлікті дамыту қоры")]
    assert adverse[("ORGANIZATION", "АБВ")] not in {
        adverse[("ORGANIZATION", "Алматы Банк Вест")],
        adverse[("ORGANIZATION", "Астана Бизнес Вектор")],
    }


def test_v17_kk_org_boundary_closing_quote_hyphen_case_and_conjunction():
    """detection.v36: _kk_org_boundary closes an immediate matching quote, includes Kazakh
    hyphenated case suffixes (including -ны/-тан/-ге), and trims stray trailing conjunctions."""
    from privacyguard.detection import _kk_org_boundary

    t1 = "Біз «КаР-Тел» ЖШС-ны және «КаР-Тел» өкілдерін шақырамыз."
    s1, e1 = _kk_org_boundary(t1, t1.index("«КаР-Тел» ЖШС-"), t1.index("«КаР-Тел» ЖШС-") + len("«КаР-Тел» ЖШС-"))
    assert t1[s1:e1] == "«КаР-Тел» ЖШС-ны"
    s2, e2 = _kk_org_boundary(t1, t1.rindex("«КаР-Тел"), t1.rindex("«КаР-Тел") + len("«КаР-Тел"))
    assert t1[s2:e2] == "«КаР-Тел»"

    t2 = "Қазақстан Республикасы Ұлттық Банкі Басқармасының және Агенттіктің қаулысы."
    raw = "Қазақстан Республикасы Ұлттық Банкі Басқармасының және"
    s3, e3 = _kk_org_boundary(t2, 0, len(raw))
    assert t2[s3:e3] == "Қазақстан Республикасы Ұлттық Банкі Басқармасының"
