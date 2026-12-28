"""Backend reliability: cancellation, interrupted operations, damaged local storage, concurrent use and
bounded resources (D-61). Synthetic fixtures only (E2)."""

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import SEALER, MemoryKeys, call, inprocess_parse, serve, wait
from privacyguard import ingestion, protection
from privacyguard.app.enterprise import BatchManager, IntakeEntry
from privacyguard.audit import AuditError, AuditLog
from privacyguard.organization import PolicyError, compile_source, parse_policy, template_source
from privacyguard.protection import Output, ProtectionError, Workspace
from privacyguard.vault import VaultAuthority

TEXT = "Клиент: Иванова Анна Викторовна, телефон +7 701 123 45 67, почта anna@example.test.\n"
DAY = 86_400


def test_local_document_metadata_stays_out_of_diagnostics(workspace):
    name = "private-client.txt"
    blob = b"private-body@example.test"
    entry = IntakeEntry("intake-id", "single", name, 0, blob)
    manager = BatchManager(workspace, lambda code, args: {"code": code})
    batch = manager.create("inspect", False, None, "en")
    first = manager.add(batch.batch_id, name, f"private-folder/{name}", blob)
    duplicate = manager.add(batch.batch_id, "second.txt", "", blob)
    assert batch.view()["items"][1]["duplicate_of"] == f"private-folder/{name}"
    session = workspace.analyze(entry.name, entry.blob)
    try:
        assert session.name == name
        output = workspace.protect(session.session_id)
        diagnostic = repr((entry, batch, first, duplicate, session, output))
        for value in (name, "private-folder", "private-body", first.digest, batch.batch_id,
                      session.session_id, output.record_id):
            assert value and value not in diagnostic
    finally:
        workspace.close(session.session_id)


class Stop(Exception):
    """Control flow of a caller that cancels through its progress callback."""


def stop_at(value):
    def progress(_stage, current):
        if current >= value:
            raise Stop
    return progress


@pytest.fixture
def open_workspace(tmp_path, monkeypatch):
    """Open the same data folder again with the same keys, as a restart does."""
    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    keys = MemoryKeys()

    def factory(**options):
        options.setdefault("sealer", SEALER)
        return Workspace(tmp_path, object(), key_store=keys, **options)
    return factory


def protected(workspace, text=TEXT, name="a.txt"):
    session = workspace.analyze(name, text.encode())
    try:
        return workspace.protect(session.session_id)
    finally:
        workspace.close(session.session_id)


def rows(home, query, *arguments):
    db = sqlite3.connect(home / "history.db")
    try:
        with db:
            return db.execute(query, arguments).fetchall()
    finally:
        db.close()


def vault_values(home):
    db = sqlite3.connect(home / "vault" / "data.db")
    try:
        return db.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    finally:
        db.close()


# Cancellation ----------------------------------------------------------------------------------------

def test_analysis_cancelled_at_its_last_step_keeps_no_session(workspace):
    for _ in range(3):
        with pytest.raises(Stop):
            workspace.analyze("a.txt", TEXT.encode(), progress=stop_at(1.0))
    assert not workspace._sessions


@pytest.mark.parametrize("reversible", [True, False])
@pytest.mark.parametrize("value", [0.1, 0.25, 0.7, 1.0])
def test_protection_cancelled_at_any_step_commits_nothing(workspace, tmp_path, value, reversible):
    session = workspace.analyze("a.txt", TEXT.encode())
    with pytest.raises(Stop):
        workspace.protect(session.session_id, reversible=reversible, progress=stop_at(value))
    assert workspace.history() == []
    assert not workspace._history.markers()
    workspace._authority.purge_expired()
    assert vault_values(tmp_path) == 0
    assert workspace.protect(session.session_id).record_id  # The review stays usable.


def test_cancelled_and_unexpected_failures_are_audited(workspace, monkeypatch):
    with pytest.raises(Stop):
        workspace.analyze("a.txt", TEXT.encode(), progress=stop_at(0.2))
    session = workspace.analyze("a.txt", TEXT.encode())
    monkeypatch.setattr(workspace, "_render", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        workspace.protect(session.session_id)
    entries = [(item["event"], item["outcome"], item["code"]) for item in workspace.audit.entries()["entries"]]
    assert entries == [("protect", "failed", "INTERNAL"), ("analyze", "ok", ""), ("analyze", "cancelled", "")]


# Damaged or interrupted local storage ----------------------------------------------------------------

def test_unreadable_due_record_does_not_stop_the_application(open_workspace, tmp_path):
    workspace = open_workspace()
    lost, kept = protected(workspace).record_id, protected(workspace, name="b.txt").record_id
    rows(tmp_path, "UPDATE records SET payload=X'00', expires=? WHERE id=?", int(time.time()) - 5, lost)
    workspace = open_workspace()
    states = {item["id"]: item["state"] for item in workspace.history()}
    assert states == {lost: "expired", kept: "active"}
    workspace.forget(lost)
    assert [item["id"] for item in workspace.history()] == [kept]


def test_unreadable_active_record_is_never_deleted_without_its_vault_scope(open_workspace, tmp_path):
    workspace = open_workspace()
    record = protected(workspace).record_id
    rows(tmp_path, "UPDATE records SET payload=X'00' WHERE id=?", record)
    for action in (workspace.forget, workspace.revoke):
        with pytest.raises(ProtectionError) as error:
            action(record)
        assert error.value.code == "VAULT_UNAVAILABLE"
    assert [item["id"] for item in workspace.history()] == [record]


def test_ended_record_keeps_its_first_state(workspace):
    record = protected(workspace).record_id
    workspace.revoke(record)
    # A retention pass that listed the record before it was revoked must not rename the end of its life.
    assert not workspace._history.set_state(record, "expired", int(time.time()))
    assert [item["state"] for item in workspace.history()] == ["revoked"]


def test_record_that_expired_while_the_application_was_closed_can_be_deleted(open_workspace, tmp_path, monkeypatch):
    record = protected(open_workspace()).record_id
    now = time.time
    monkeypatch.setattr(time, "time", lambda: now() + 366 * DAY)
    workspace = open_workspace(clock=time.time)  # Start-up removes the expired values from the Vault first.
    assert vault_values(tmp_path) == 0
    assert rows(tmp_path, "SELECT state FROM records") == [("expired",)]
    assert [item["event"] for item in workspace.audit.entries()["entries"]] == ["expire"]
    workspace.forget(record)
    assert workspace.history() == []


def test_interrupted_protection_is_claimed_once_and_never_published(open_workspace, tmp_path):
    workspace = open_workspace()
    begin, other = workspace._history.begin, open_workspace(clock=lambda: time.time() + 2 * 3600)
    session = workspace.analyze("a.txt", TEXT.encode())

    def slow(*arguments):
        begin(*arguments)
        other.enforce_retention()  # Another process takes this one for interrupted an hour later.

    workspace._history.begin = slow
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id)
    assert error.value.code == "VAULT_UNAVAILABLE" and workspace.history() == []
    workspace._authority.purge_expired()
    assert vault_values(tmp_path) == 0
    # The process that is still working never takes its own protection for interrupted.
    workspace._history.begin = begin
    workspace._clock = lambda: time.time() - 3 * 3600
    tokenize = workspace._vault.tokenize

    def later(*arguments):
        workspace._clock = time.time
        workspace.enforce_retention()
        return tokenize(*arguments)

    workspace._vault.tokenize = later
    assert workspace.protect(session.session_id).record_id
    assert not workspace._unpublished and not rows(tmp_path, "SELECT * FROM pending")


@pytest.mark.parametrize("damage", ["content", "folder"])
def test_unusable_audit_log_blocks_only_restoration(open_workspace, tmp_path, damage):
    output = protected(open_workspace())
    path = tmp_path / "audit.db"
    path.unlink()
    if damage == "folder":
        path.mkdir()
    else:
        path.write_bytes(b"not a database" * 100)
    workspace = open_workspace()
    assert protected(workspace).record_id
    assert workspace.audit_failures
    with pytest.raises(ProtectionError) as error:
        workspace.restore_text(output.content.decode())
    assert error.value.code == "AUDIT_UNAVAILABLE"
    with pytest.raises(AuditError):
        workspace.audit.verify()
    # The log works again as soon as its file does, without a restart.
    path.rmdir() if damage == "folder" else path.unlink()
    assert "Иванова Анна Викторовна" in workspace.restore_text(output.content.decode())[0]


CRASH = """
import os, sys
from pathlib import Path
from conftest import SEALER, MemoryKeys, inprocess_parse
from privacyguard import ingestion, protection
ingestion.parse_isolated = inprocess_parse
class Keys(MemoryKeys):
    def create(self, vault, version): return bytes(31) + bytes([version + 1])
    load = create
home, moment = Path(sys.argv[1]), sys.argv[2]
if moment == "first start":
    from privacyguard import _vault_store
    _vault_store._Store.marker = lambda *_: os._exit(7)
workspace = protection.Workspace(home, object(), key_store=Keys(), sealer=SEALER)
session = workspace.analyze("a.txt", sys.argv[3].encode())
if moment == "enrolled":
    protection.Vault.tokenize = lambda *_: os._exit(7)
elif moment == "tokenized":
    protection.Workspace._protect_output = lambda *_: os._exit(7)
workspace.protect(session.session_id)
os._exit(0)
"""


@pytest.mark.parametrize("moment", ["enrolled", "tokenized", "committed"])
def test_process_killed_while_protecting_leaves_no_values(tmp_path, monkeypatch, moment):
    source = Path(protection.__file__).parents[1]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(source), str(Path(__file__).parent)))}
    result = subprocess.run([sys.executable, "-c", CRASH, str(tmp_path), moment, TEXT], env=environment, timeout=120)
    assert result.returncode == (0 if moment == "committed" else 7)
    assert (vault_values(tmp_path) > 0) == (moment != "enrolled")

    class Keys(MemoryKeys):
        def create(self, _vault, version):
            return bytes(31) + bytes([version + 1])
        load = create

    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    later = lambda: time.time() + 2 * 3600  # noqa: E731
    workspace = Workspace(tmp_path, object(), key_store=Keys(), sealer=SEALER, clock=later)
    if moment == "committed":
        assert vault_values(tmp_path) > 0 and len(workspace.history()) == 1
    else:
        assert vault_values(tmp_path) == 0 and workspace.history() == []


def test_first_start_killed_inside_the_vault_transaction_recovers(open_workspace, tmp_path):
    source = Path(protection.__file__).parents[1]
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join((str(source), str(Path(__file__).parent)))}
    result = subprocess.run([sys.executable, "-c", CRASH, str(tmp_path), "first start", TEXT], env=environment,
                            timeout=120)
    assert result.returncode == 7 and (tmp_path / "vault" / "data.db").exists()
    assert protected(open_workspace()).record_id


@pytest.mark.parametrize("files", [("authority.db",), ("authority.db", "data.db")])
def test_first_start_killed_during_vault_creation_recovers(open_workspace, tmp_path, files):
    (tmp_path / "vault" / "keys").mkdir(parents=True)
    for name in files:
        (tmp_path / "vault" / name).touch()
    assert protected(open_workspace()).record_id


def test_empty_vault_files_beside_a_history_stay_closed(open_workspace, tmp_path):
    protected(open_workspace())
    for name in ("authority.db", "data.db"):
        (tmp_path / "vault" / name).write_bytes(b"")
    with pytest.raises(ProtectionError):
        open_workspace()
    assert (tmp_path / "vault" / "data.db").stat().st_size == 0


# Concurrent use --------------------------------------------------------------------------------------

def test_review_and_expiry_continue_while_the_vault_is_busy(workspace, monkeypatch):
    session, other = (workspace.analyze(name, TEXT.encode()) for name in ("a.txt", "b.txt"))
    entered, release = threading.Event(), threading.Event()
    tokenize = workspace._vault.tokenize

    def slow(*arguments):
        entered.set()
        assert release.wait(20)
        return tokenize(*arguments)

    monkeypatch.setattr(workspace._vault, "tokenize", slow)
    protecting = threading.Thread(target=workspace.protect, args=(session.session_id,))
    protecting.start()
    assert entered.wait(20)
    seen = threading.Event()

    def review():
        workspace.preview(other.session_id)
        workspace.expire_sessions()
        seen.set()

    reader = threading.Thread(target=review, daemon=True)
    reader.start()
    try:
        assert seen.wait(5)
    finally:
        release.set()
        protecting.join(20)
        reader.join(20)
    assert len(workspace.history()) == 1


def test_marking_a_common_word_everywhere_is_linear(workspace):
    def seconds(count):
        session = workspace.analyze("a.txt", ("слово " * count).encode())
        started = time.perf_counter()
        item = workspace.add_manual(session.session_id, "слово", "CORPORATE_TERM")
        elapsed = time.perf_counter() - started
        assert len(item.occurrences) == count
        workspace.close(session.session_id)
        return elapsed

    seconds(100)
    # Quadratic work needs 64 times longer for 8 times more; allow a wide margin for a busy computer.
    assert min(seconds(16_000) for _ in range(2)) < 24 * max(min(seconds(2_000) for _ in range(3)), 0.004)


# Window server ---------------------------------------------------------------------------------------

@pytest.fixture
def window(workspace):
    from privacyguard.app.server import AppState

    state = AppState(workspace, "test")
    with serve(state) as base:
        yield SimpleNamespace(state=state, base=base, call=lambda method, path, body=None, **options: call(
            base, method, path, body, state.token, **options))


def test_unexpected_request_failure_is_a_content_free_error(window, monkeypatch):
    monkeypatch.setattr(window.state.workspace, "history", lambda: {}["Иванова"])
    status, _, body = window.call("GET", "/api/history")
    assert status == 500 and json.loads(body)["error"]["code"] == "INTERNAL"
    assert "Иванова" not in body.decode()


def test_finished_result_survives_a_lost_response(window, monkeypatch):
    from privacyguard.app import server

    job = window.state.submit(lambda _progress: {"answer": 1})
    while window.state.jobs[job].state == "running":
        time.sleep(0.01)
    send, failed = server._Handler._json, []

    def broken(handler, status, body):
        if not failed:
            failed.append(True)
            raise ConnectionResetError
        send(handler, status, body)

    monkeypatch.setattr(server._Handler, "_json", broken)
    with pytest.raises(OSError):
        window.call("GET", f"/api/jobs/{job}")
    assert json.loads(window.call("GET", f"/api/jobs/{job}")[2])["result"] == {"answer": 1}
    assert window.call("GET", f"/api/jobs/{job}")[0] == 404


def test_kept_downloads_are_bounded_by_size(window, monkeypatch):
    from privacyguard.app import server

    monkeypatch.setattr(server, "_MAX_DOWNLOAD_BYTES", 100, raising=False)
    names = [window.state.keep(Output("a.txt", "text/plain", bytes(size), {}))["download"] for size in (60, 30, 40)]
    assert list(window.state.downloads) == names[1:]
    big = window.state.keep(Output("a.txt", "text/plain", bytes(500), {}))["download"]
    assert list(window.state.downloads) == [big]  # The newest result is always delivered.


@pytest.mark.parametrize("extra", [{}, {"profile": None}, {"profile": "../invalid"}, {"profile": []}])
def test_partial_window_settings_preserve_language_and_default_profile(tmp_path, extra):
    from privacyguard.app.server import _load_settings

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"language": "kk", **extra}), encoding="utf-8")
    assert _load_settings(path) == {"theme": "system", "language": "kk", "profile": None}


def test_deeply_nested_settings_fall_back_to_defaults(tmp_path):
    from privacyguard.app.server import _load_settings

    path = tmp_path / "settings.json"
    path.write_text("[" * 4000, encoding="utf-8")
    assert _load_settings(path)["theme"] == "system"


def test_computer_sleep_does_not_stop_an_open_window(monkeypatch):
    from privacyguard.app import server

    now, steps = [1000.0], []
    fake = SimpleNamespace(monotonic=lambda: now[0], time=time.time)

    def sleep(_seconds):
        steps.append(now[0])
        # The third step spans eight hours of sleep; the window answers again shortly afterwards.
        now[0] += 8 * 3600 if len(steps) == 3 else 2
        if len(steps) == 10:
            state.last_ping = now[0]
        assert len(steps) < 200

    fake.sleep = sleep
    monkeypatch.setattr(server, "time", fake)
    state = server.AppState(None, "none", "SANDBOX_UNAVAILABLE")
    state.pinged, state.last_ping = True, now[0]
    httpd = SimpleNamespace(serve_forever=lambda: None, shutdown=lambda: None, server_close=lambda: None)
    server.serve_until_idle(httpd, state)
    assert 45 <= len(steps) - 10 <= 60  # Ninety idle seconds after the last answer, not after the sleep.


def test_concurrent_dictionary_imports_keep_every_term(workspace, tmp_path):
    from privacyguard.app import enterprise
    from privacyguard.app.server import AppState

    state = AppState(workspace, "test", home=tmp_path, draft_sealer=SEALER)
    load = state.draft.load

    def slow_load():
        source = load()
        time.sleep(0.2)
        return source

    state.draft.load = slow_load
    assert enterprise.DraftStore
    with serve(state) as base:
        def add(word):
            body = json.dumps({"text": word, "category": "CORPORATE_TERM"}).encode()
            assert call(base, "POST", "/api/admin/terms", body, state.token)[0] == 200

        threads = [threading.Thread(target=add, args=(word,)) for word in ("Альфа", "Бета", "Гамма")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
    assert {item["term"] for item in load()["dictionary"]["terms"]} == {"Альфа", "Бета", "Гамма"}


# Batches ---------------------------------------------------------------------------------------------

@pytest.fixture
def batches(workspace):
    from privacyguard.app.enterprise import BatchManager

    return BatchManager(workspace, lambda code, _details=(): {"code": code, "title": code})


def finish(batches, deadline=30):
    end = time.monotonic() + deadline
    while batches.running():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_batch_view_is_consistent_while_files_change(batches):
    batch = batches.create("inspect", True, None, "ru")
    stop, errors = threading.Event(), []

    def look():
        while not stop.is_set():
            try:
                json.dumps(batch.view())
            except Exception as error:
                errors.append(error)
                return

    readers = [threading.Thread(target=look) for _ in range(3)]
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for reader in readers:
            reader.start()
        for _ in range(8):
            ids = [batches.add(batch.batch_id, f"{number}.txt", "", f"text {number}".encode()).item_id
                   for number in range(150)]
            batches.remove_items(batch.batch_id, ids)
    finally:
        stop.set()
        sys.setswitchinterval(interval)
        for reader in readers:
            reader.join(20)
    assert not errors


def test_batch_that_cannot_start_is_not_left_running(batches, monkeypatch):
    batch = batches.create("inspect", True, None, "ru")
    batches.add(batch.batch_id, "a.txt", "", TEXT.encode())
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", lambda _self: (_ for _ in ()).throw(RuntimeError("no thread")))
        with pytest.raises(ProtectionError) as error:
            batches.start(batch.batch_id)
    assert error.value.code == "APP_BUSY" and not batches.running()
    batches.start(batch.batch_id)
    finish(batches)
    assert [item["status"] for item in batch.view()["items"]] == ["inspected"]


def test_removed_batch_counts_as_running_until_its_worker_stops(batches, workspace, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    analyze = workspace.analyze

    def slow(*arguments, **options):
        entered.set()
        assert release.wait(20)
        return analyze(*arguments, **options)

    monkeypatch.setattr(workspace, "analyze", slow)
    batch = batches.create("protect", True, None, "ru")
    batches.add(batch.batch_id, "a.txt", "", TEXT.encode())
    batches.start(batch.batch_id)
    assert entered.wait(20)
    batches.remove(batch.batch_id)
    try:
        assert batches.running()
    finally:
        release.set()
    finish(batches)
    assert workspace.history() == []


def test_stopping_waits_for_the_file_in_work(batches, workspace):
    batch = batches.create("protect", True, None, "ru")
    for number in range(20):
        batches.add(batch.batch_id, f"{number}.txt", "", f"{number} {TEXT}".encode())
    batches.start(batch.batch_id)
    batches.stop()
    assert not batches.running() and batch.view()["state"] == "cancelled"
    assert len(workspace.history()) == batch.view()["counts"].get("done", 0) < 20


def test_archive_keeps_a_consistent_snapshot_during_removal(batches, monkeypatch):
    import io
    import zipfile

    batch = batches.create("protect", False, None, "kk")
    name = "=Құпия.секрет.TXT"
    for data in (TEXT, TEXT + " 2", TEXT):
        batches.add(batch.batch_id, name, f"../CON/private/{name}", data.encode())
    batches.start(batch.batch_id)
    finish(batches)
    first, second, duplicate = batch.items.values()
    assert duplicate.status == "duplicate"
    write = zipfile.ZipFile.writestr

    def remove_during_write(archive, entry, data, *args, **kwargs):
        if entry == "PG-001.txt":
            batches.remove_items(batch.batch_id, [second.item_id])
        return write(archive, entry, data, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(zipfile.ZipFile, "writestr", remove_during_write)
        output = batches.archive(batch.batch_id, "report.csv", ["file"], {})
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        assert archive.namelist() == ["PG-001.txt", "PG-002.txt", "report.csv"]
        report = archive.read("report.csv").decode("utf-8-sig")
        assert "PG-003" in report and all(part not in report for part in ("private", "Құпия", "секрет", first.item_id))
    assert batches.add(batch.batch_id, name, name, b"another").reference == "PG-004"


def test_archive_rejects_unexpected_output_extension(batches):
    batch = batches.create("protect", False, None, "en")
    item = batches.add(batch.batch_id, "input.txt", "input.txt", TEXT.encode())
    item.output = Output("../secret.exe", "text/plain", b"test", {})
    with pytest.raises(ProtectionError) as caught:
        batches.archive(batch.batch_id, "report.csv", ["file"], {})
    assert caught.value.code == "OUTPUT_UNVERIFIED" and "secret" not in str(caught.value)


def test_file_names_with_unpaired_surrogates_are_listed_and_exported(batches, window):
    name = "отчёт \ud800.txt"
    batch = batches.create("protect", True, None, "ru")
    batches.add(batch.batch_id, name, f"папка\udfff/{name}", TEXT.encode())
    batches.reject(batch.batch_id, name, name, {"title": "x"})
    json.dumps(batch.view(), ensure_ascii=False).encode("utf-8")
    batches.start(batch.batch_id)
    finish(batches)
    assert batches.archive(batch.batch_id, "report.csv", ["a"], {}).content
    folder = window.state.workspace._home / "incoming"
    folder.mkdir()
    try:
        (folder / name).write_bytes(TEXT.encode())
    except (OSError, UnicodeError):
        pytest.skip("The file system refuses unpaired surrogates")
    window.state.add_intake("protect", [str(folder / name)])
    status, _, body = window.call("GET", "/api/intake")
    assert status == 200
    entry = json.loads(body)["entries"][0]
    job = json.loads(window.call("POST", f"/api/intake/{entry['id']}/open")[2])["job"]
    assert wait(window.base, window.state.token, job)["state"] == "done"


# Organization policy ---------------------------------------------------------------------------------

def test_policy_with_values_of_a_wrong_type_is_refused_with_a_code():
    source = template_source()
    source["profiles"] = source["profiles"][:1]
    source["dictionary"]["terms"] = [{"term": "Альфа", "category": "CORPORATE_TERM", "forms": True}]
    source["patterns"] = [{"id": "contract", "name": "Договор", "category": "CORPORATE_ID", "regex": r"ДОГ-\d{4}"}]
    policy = compile_source(source)

    def places(value, path=()):
        yield path
        if type(value) is dict:
            for key, child in value.items():
                yield from places(child, (*path, key))
        elif type(value) is list:
            for index, child in enumerate(value[:2]):
                yield from places(child, (*path, index))

    def check(document, parse):
        for path in list(places(document)):
            for wrong in ([], {}, [[]], None, True, 1.5, -1, 10**30, "", "\ud800", "x" * 5000):
                changed = json.loads(json.dumps(document))
                if path:
                    target = changed
                    for key in path[:-1]:
                        target = target[key]
                    target[path[-1]] = wrong
                else:
                    changed = wrong
                try:
                    parse(changed)
                except PolicyError:
                    pass
                except Exception as error:
                    raise AssertionError(f"{path} = {str(wrong)[:20]!r}: {type(error).__name__}") from None

    check(policy, lambda data: parse_policy(json.dumps(data).encode(), "local"))
    check(source, compile_source)


# Launch ----------------------------------------------------------------------------------------------

def test_launch_while_the_previous_server_stops_opens_a_new_one(tmp_path, monkeypatch):
    from contextlib import ExitStack

    from privacyguard.app import __main__ as main
    from privacyguard.app import launch, server

    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)
    monkeypatch.setattr(main, "find_sandbox", lambda: (_ for _ in ()).throw(LookupError()))
    monkeypatch.setattr(server, "serve_until_idle", lambda httpd, _state: httpd.server_close())
    previous = ExitStack()
    assert launch._claim(previous, tmp_path, "server.lock")
    threading.Timer(1.0, previous.close).start()
    arguments = SimpleNamespace(home=tmp_path, intake=None, paths=[], no_window=True, port=0)
    with ExitStack() as owner, ExitStack() as starting:
        assert main._run(arguments, owner, starting) == 0


def test_window_that_refuses_the_files_is_not_waited_for(tmp_path, monkeypatch):
    from contextlib import ExitStack

    from privacyguard.app import __main__ as main
    from privacyguard.app import launch

    monkeypatch.setattr(main, "_handoff", lambda *_: False)
    arguments = SimpleNamespace(home=tmp_path, intake="protect", paths=["a"], no_window=True, port=0)
    with ExitStack() as running, ExitStack() as owner, ExitStack() as starting:
        assert launch._claim(running, tmp_path, "server.lock")
        started = time.monotonic()
        assert main._run(arguments, owner, starting) == 1
        assert time.monotonic() - started < 5


@pytest.mark.skipif(os.name != "nt", reason="Windows runtime marker")
@pytest.mark.parametrize("marker", ["{", "[]", "\ufffd"])
def test_damaged_runtime_marker_means_no_sandbox(tmp_path, monkeypatch, marker):
    from privacyguard.app import launch

    (tmp_path / launch.RUNTIME_MARKER).write_text(marker, encoding="utf-8")
    monkeypatch.setenv("PRIVACYGUARD_RUNTIME", str(tmp_path))
    monkeypatch.delenv("PRIVACYGUARD_PARSER_IMAGE", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    with pytest.raises(LookupError):
        launch.find_sandbox()


def test_command_line_help_is_readable(capsys, monkeypatch):
    from privacyguard.app import __main__ as main

    monkeypatch.setattr(sys, "argv", ["privacyguard.app", "--help"])
    with pytest.raises(SystemExit):
        main.main()
    text = capsys.readouterr().out
    assert "Рџ" not in text and "Рќ" not in text and "127.0.0.1" in text


# Vault verification ----------------------------------------------------------------------------------

def test_start_up_verification_still_finds_every_damage(open_workspace, tmp_path):
    workspace = open_workspace()
    record = protected(workspace)
    path = tmp_path / "vault" / "data.db"
    clean = path.read_bytes()
    damages = ("DELETE FROM records WHERE kind=1 AND id=(SELECT id FROM records WHERE kind=1 LIMIT 1)",
               "UPDATE records SET payload=zeroblob(64) WHERE kind=1", "UPDATE records SET payload=zeroblob(64) WHERE kind=2",
               "UPDATE records SET scope=zeroblob(32) WHERE kind=1")
    for damage in damages:
        db = sqlite3.connect(path)
        with db:
            db.execute(damage)
        db.close()
        with pytest.raises(ProtectionError) as error:
            open_workspace()
        assert error.value.code in ("VAULT_INTEGRITY", "REFERENCE_INVALID")
        path.write_bytes(clean)
    assert isinstance(open_workspace()._authority, VaultAuthority)
    assert open_workspace().restore_text(record.content.decode())[1] == 3


def test_audit_log_of_a_missing_folder_is_created_when_it_can_be(tmp_path):
    log = AuditLog(tmp_path / "later" / "audit.db")
    log.record("policy")
    assert log.verify() == {"ok": True, "entries": 1, "broken_at": None}
