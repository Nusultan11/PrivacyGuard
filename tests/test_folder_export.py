"""Reliability of the resumable folder export (D-53, D-62): interruption, sources, storage and progress.

Document text is synthetic and used for functional checks only.
"""

import _thread
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import SEALER, TEXT, MemoryKeys, inprocess_parse
from privacyguard.app import bulk
from privacyguard.audit import AuditError
from privacyguard.protection import ProtectionError, Workspace

windows = pytest.mark.skipif(os.name != "nt", reason="Windows file system")


@pytest.fixture
def lab(tmp_path):
    """Private folders: `in`, `out` and the data folder."""
    root = tmp_path / "private"
    root.mkdir()
    if os.name == "nt":
        for options in (["/reset"], ["/grant:r", os.environ["USERNAME"] + ":(OI)(CI)F"], ["/inheritance:r"]):
            subprocess.run(["icacls", str(root), *options], check=True, capture_output=True)
    (root / "in").mkdir()
    (root / "out").mkdir()
    return root


def write(lab, **files):
    for name, body in files.items():
        (lab / "in" / f"{name}.txt").write_text(TEXT + body, encoding="utf-8")


class Run:
    """One call of `export` with everything it reported."""

    def __init__(self, workspace, lab, *, stop=None, **options):
        self.states, self.codes, self.error, self.code = {}, {}, None, None

        def report(index, total, status):
            self.states[index] = status
            self.total = total
            if stop is not None and len(self.states) == stop:
                raise KeyboardInterrupt

        def detail(index, number, partial, code, path):
            if code:
                self.codes[index] = code

        try:
            self.code = bulk.export(workspace, lab / "in", lab / "out", lab, SEALER, report, detail=detail, **options)
        except ProtectionError as error:
            self.error = error.code
        except KeyboardInterrupt:
            self.error = "interrupted"

    @property
    def statuses(self):
        return [self.states[index] for index in sorted(self.states)]


def outputs(lab):
    return {path.name: path.read_bytes() for path in (lab / "out").iterdir()}


workers = pytest.mark.parametrize("workers", [1, 3])


@workers
def test_repeat_saved_before_its_failed_original_does_not_block_the_job(workspace, lab, monkeypatch, workers):
    write(lab, a="same", b="same", c="other")
    real, calls = bulk._protect_one, []

    def fail_first(*args, **options):
        calls.append(1)
        if len(calls) == 1:
            raise ProtectionError("PARSER_TIMEOUT")
        return real(*args, **options)

    with monkeypatch.context() as patch:
        patch.setattr(bulk, "_protect_one", fail_first)
        assert Run(workspace, lab, workers=workers).statuses == ["failed", "saved", "saved"]
    saved = outputs(lab)
    again = Run(workspace, lab, workers=workers)
    assert again.code == 0 and again.statuses == ["duplicate", "resumed", "resumed"]
    assert outputs(lab) == saved


@workers
def test_repeat_replaces_an_original_that_was_never_saved(workspace, lab, monkeypatch, workers):
    write(lab, a="same", b="same")
    with monkeypatch.context() as patch:
        patch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError(28, "full")))
        assert Run(workspace, lab, workers=workers).statuses == ["failed", "failed"]
    (lab / "in" / "a.txt").write_text("changed", encoding="utf-8")
    again = Run(workspace, lab, workers=workers)
    assert again.statuses[1] == "saved" and len(outputs(lab)) == 1


@workers
def test_an_unexpected_failure_stays_with_its_document(workspace, lab, monkeypatch, workers):
    write(lab, a="1", b="2", c="3")
    real = workspace.analyze

    def analyze(name, blob, **options):
        if name == "b.txt":
            raise RecursionError("Айгерим")
        return real(name, blob, **options)

    monkeypatch.setattr(workspace, "analyze", analyze)
    run = Run(workspace, lab, workers=workers)
    assert run.statuses == ["saved", "failed", "saved"] and run.codes == {2: "INTERNAL"} and run.code == 1


@workers
def test_a_saved_copy_outlives_its_deleted_source(workspace, lab, workers):
    write(lab, a="1", b="2")
    assert Run(workspace, lab, workers=workers).code == 0
    saved = outputs(lab)
    (lab / "in" / "a.txt").unlink()
    again = Run(workspace, lab, workers=workers)
    assert again.statuses == ["resumed", "resumed"] and again.code == 0 and outputs(lab) == saved


def test_files_added_after_the_snapshot_do_not_block_the_rest(workspace, lab):
    write(lab, a="1", b="2")
    assert Run(workspace, lab, stop=1).error == "interrupted"
    write(lab, c="3")
    again = Run(workspace, lab)
    assert again.statuses == ["resumed", "saved"]
    assert again.code == 1 and len(outputs(lab)) == 2  # The new file is not protected, so the folder is not done.


@windows
def test_a_link_is_left_out_and_never_followed(workspace, lab):
    write(lab, a="1")
    outside = lab / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text(TEXT, encoding="utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(lab / "in" / "link"), str(outside)], check=True, capture_output=True)
    run = Run(workspace, lab)
    assert run.code == 0 and run.statuses == ["saved"] and len(outputs(lab)) == 1


@windows
def test_pinned_paths_cannot_be_replaced(tmp_path):
    from contextlib import ExitStack

    folder, path = tmp_path / "d", tmp_path / "d" / "a.txt"
    folder.mkdir()
    path.write_text("x")
    with ExitStack() as stack:
        bulk._pin(stack, folder)
        with pytest.raises(PermissionError):
            os.rename(folder, tmp_path / "e")
        (folder / "new.txt").write_text("y")
    with ExitStack() as stack:
        bulk._pin(stack, path, False)
        for change in (lambda: path.write_text("y"), path.unlink, lambda: os.rename(path, folder / "b.txt")):
            with pytest.raises(PermissionError):
                change()
        assert path.read_text() == "x"


@workers
def test_a_full_disk_stops_the_job_instead_of_failing_every_file(workspace, lab, monkeypatch, workers):
    write(lab, **{f"f{i:02}": str(i) for i in range(40)})
    real, calls = bulk._protect_one, []
    monkeypatch.setattr(bulk, "_protect_one", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    with monkeypatch.context() as patch:
        patch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError(28, "full")))
        run = Run(workspace, lab, workers=workers)
        assert len(calls) < 40 and len(run.states) < 40
        assert run.error == "BULK_IO"
    assert Run(workspace, lab, workers=workers).statuses == ["saved"] * 40


def test_progress_survives_a_narrow_output_encoding(monkeypatch, tmp_path):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.setattr(sys, "argv", ["bulk", str(tmp_path), "--save-to", str(tmp_path), "--language", "kk"])
    monkeypatch.setattr(bulk, "default_home", lambda: (_ for _ in ()).throw(ProtectionError("VAULT_UNAVAILABLE")))
    assert bulk.main() == 1


def test_documents_in_flight_are_bounded_by_size(workspace, lab, monkeypatch):
    size = bulk.MAX_IN_FLIGHT // 3 if hasattr(bulk, "MAX_IN_FLIGHT") else 1_000_000
    monkeypatch.setattr(bulk, "MAX_IN_FLIGHT", 3000, raising=False)
    for i in range(12):
        (lab / "in" / f"{i:02}.txt").write_text(f"{i:04}" * 250, encoding="utf-8")
    held, peak, lock = [0], [0], threading.Lock()

    def slow(_workspace, name, blob, *_args, **_options):
        with lock:
            held[0] += len(blob)
            peak[0] = max(peak[0], held[0])
        time.sleep(0.05)
        with lock:
            held[0] -= len(blob)
        raise ProtectionError("PARSER_FAILED")

    monkeypatch.setattr(bulk, "_protect_one", slow)
    Run(workspace, lab, workers=8)
    assert size and 0 < peak[0] <= 3000


# Interruption -----------------------------------------------------------------------------------

CHILD = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[4])
from conftest import SEALER, MemoryKeys, inprocess_parse
from privacyguard import ingestion
from privacyguard.app import bulk
from privacyguard.protection import Workspace

lab, point, nth = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
ingestion.parse_isolated = inprocess_parse
calls = [0]

def dying(real, before=None, after=False):
    def call(*args, **options):
        calls[0] += 1
        if calls[0] == nth and not after:
            if before:
                before(*args)
            os._exit(9)
        result = real(*args, **options)
        if calls[0] == nth:
            os._exit(9)
        return result
    return call

if point == "snapshot":
    bulk._digest = dying(bulk._digest)
elif point == "analysis":
    bulk._protect_one = dying(bulk._protect_one)
elif point == "receipt":  # The receipt is durable, its file does not exist yet.
    real_open = Path.open
    failing = dying(real_open)
    Path.open = lambda self, *a, **k: (failing if self.suffix == ".partial" and a == ("xb",) else real_open)(self, *a, **k)
elif point == "partial":  # Half of the file reached the disk.
    os.fsync = dying(os.fsync, before=lambda handle: os.ftruncate(handle, 40))
elif point == "written":
    os.link = dying(os.link)
elif point == "linked":
    os.link = dying(os.link, after=True)
home = lab / f"workspace-{os.getpid()}"
workspace = Workspace(home, object(), key_store=MemoryKeys(), sealer=SEALER)
states = []
code = bulk.export(workspace, lab / "in", lab / "out", lab, SEALER, lambda i, n, s: states.append(s), workers=2)
print(json.dumps([code, states]))
"""


def child(lab, point="none", nth=0):
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path), PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, "-c", CHILD, str(lab), point, str(nth), str(Path(__file__).parent)],
                          capture_output=True, env=environment, timeout=300)
    assert done.returncode in (0, 9), done.stderr.decode(errors="replace")
    return None if done.returncode else json.loads(done.stdout)


@pytest.mark.parametrize("point", ["snapshot", "analysis", "receipt", "partial", "written", "linked"])
def test_a_killed_process_leaves_a_job_that_resumes_exactly(lab, point):
    for i in range(5):
        write(lab, **{f"{i}": f"\nRef {i}"})
    (lab / "in" / "sub").mkdir()
    (lab / "in" / "sub" / "repeat.txt").write_bytes((lab / "in" / "1.txt").read_bytes())
    assert child(lab, point, 3) is None
    before = {name: body for name, body in outputs(lab).items() if name.endswith(".txt")}
    code, states = child(lab)
    assert code == 0 and states.count("resumed") >= len(before) and states[5] == "duplicate"
    after = outputs(lab)
    assert sorted(after) == [f"{i:06}.txt" for i in range(1, 6)]  # No fragment and no second copy.
    assert before.items() <= after.items()  # Finished copies were not written again.
    for i in range(5):
        body = after[f"{i + 1:06}.txt"].decode()
        assert body.splitlines()[-1] == f"Ref {i}" and "Айгерим" not in body
    assert child(lab) == [0, ["resumed"] * 5 + ["duplicate"]] and outputs(lab) == after
    with sqlite3.connect(next(lab.glob("*.db"))) as db:
        assert db.execute("SELECT COUNT(*) FROM saved WHERE id > 0").fetchone() == (5,)


def test_a_pause_stops_running_documents_and_is_audited(workspace, lab, monkeypatch):
    write(lab, **{str(i): str(i) for i in range(8)})
    real, slow = workspace._ingest, threading.Event()

    def ingest(blob, format):
        if slow.is_set():
            time.sleep(0.3)
        slow.set()
        return real(blob, format)

    monkeypatch.setattr(workspace, "_ingest", ingest)
    assert Run(workspace, lab, stop=1, workers=4).error == "interrupted"
    assert not workspace._sessions and len(outputs(lab)) == 1
    outcomes = [entry["outcome"] for entry in workspace.audit.entries()["entries"]]
    assert "cancelled" in outcomes and "failed" not in outcomes
    assert Run(workspace, lab, workers=4).code == 0


def test_a_pause_does_not_wait_for_the_document_in_work(workspace, lab, monkeypatch):
    """Ctrl+C reaches the main thread only between two waits: one large document held it for minutes."""
    write(lab, large="", other="1")
    entered, seconds = threading.Event(), 20

    def working(_workspace, _name, _blob, _language, progress):
        entered.set()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            time.sleep(0.05)
            progress("", 0.5)
        raise ProtectionError("PARSER_TIMEOUT")

    monkeypatch.setattr(bulk, "_protect_one", working)

    def press():
        entered.wait(10)
        time.sleep(0.3)
        _thread.interrupt_main()

    thread = threading.Thread(target=press)
    thread.start()
    started = time.monotonic()
    run = Run(workspace, lab, workers=2)
    thread.join()
    assert run.error == "interrupted" and not run.states and time.monotonic() - started < seconds / 2


def test_one_job_at_a_time_and_the_window_is_told(workspace, lab, monkeypatch, capsys):
    from privacyguard.app import __main__ as app
    from privacyguard.app import launch

    write(lab, a="1")
    seen = []

    def report(*_):
        with pytest.raises(ProtectionError, match="APP_BUSY"):
            bulk.export(workspace, lab / "in", lab / "out", lab, SEALER, lambda *_: None)
        seen.append(launch.folder_job_running(lab))

    assert bulk.export(workspace, lab / "in", lab / "out", lab, SEALER, report) == 0
    assert seen == [True] and not launch.folder_job_running(lab)
    from contextlib import ExitStack

    told = []
    monkeypatch.setattr(app, "tell", told.append)
    with ExitStack() as job:
        assert launch._claim(job, lab, "server.lock") and launch._claim(job, lab, "bulk.lock")
        started = time.monotonic()
        for options in ([], ["--no-window"]):
            monkeypatch.setattr(sys, "argv", ["privacyguard", "--home", str(lab), *options])
            assert app.main() == 1
        assert time.monotonic() - started < 5
    assert len(told) == 1 and told[0] in capsys.readouterr().out


# Sources ----------------------------------------------------------------------------------------

def test_every_file_is_accounted_for(workspace, lab):
    write(lab, a="1")
    (lab / "in" / "x" / "y").mkdir(parents=True)
    (lab / "in" / "x" / "y" / "b.csv").write_text("Имя,Почта\nАйгерим,a@example.kz\n", encoding="utf-8")
    (lab / "in" / "x" / "photo.png").write_bytes(b"\x89PNG")
    (lab / "in" / "x" / "~$a.docx").write_bytes(b"x")
    (lab / "in" / "x" / "broken.docx").write_bytes(b"PK broken")
    noticed = []
    run = Run(workspace, lab, notice=lambda *row: noticed.append(row))
    assert run.statuses == ["saved", "failed", "saved"] and run.codes == {2: "FORMAT_INVALID"} and run.code == 1
    assert noticed == [("unsupported", 1), ("temporary", 1)] and sorted(outputs(lab)) == ["000001.txt", "000003.csv"]


@windows
def test_a_file_in_use_is_reported_and_binds_when_it_can_be_read(workspace, lab):
    write(lab, a="1", b="2")
    path = lab / "in" / "a.txt"
    with path.open("ab"):  # Another program is still writing it.
        run = Run(workspace, lab)
        assert run.statuses == ["failed", "saved"] and run.codes == {1: "FILE_UNREADABLE"}
    assert Run(workspace, lab, stop=1).statuses == ["saved"]
    path.write_text("changed", encoding="utf-8")
    saved = outputs(lab)
    run = Run(workspace, lab)
    assert run.statuses == ["failed", "resumed"] and run.codes == {1: "SOURCE_CHANGED"} and outputs(lab) == saved


@windows
def test_a_source_replaced_by_a_link_is_refused(workspace, lab):
    write(lab, a="1", b="2")
    assert Run(workspace, lab, stop=1).error == "interrupted"
    outside = lab / "outside.txt"
    os.replace(lab / "in" / "b.txt", outside)
    os.link(outside, lab / "in" / "b.txt")  # The same content under two names.
    run = Run(workspace, lab)
    assert run.statuses == ["resumed", "failed"] and run.codes == {2: "SOURCE_LINK"}


@windows
def test_a_folder_without_access_is_never_silently_left_out(workspace, lab):
    write(lab, a="1")
    closed = lab / "in" / "closed"
    closed.mkdir()
    (closed / "b.txt").write_text(TEXT, encoding="utf-8")
    user = os.environ["USERNAME"]
    deny, allow = [["icacls", str(closed), *rest] for rest in (["/deny", f"{user}:(RD)"], ["/remove:d", user])]
    subprocess.run(deny, check=True, capture_output=True)
    try:
        assert Run(workspace, lab).error == "BULK_SOURCE" and not outputs(lab)
        subprocess.run(allow, check=True, capture_output=True)
        assert Run(workspace, lab, stop=1).error == "interrupted"
        subprocess.run(deny, check=True, capture_output=True)
        noticed = []
        run = Run(workspace, lab, notice=lambda *row: noticed.append(row))
        assert run.statuses == ["resumed", "failed"] and run.codes == {2: "FILE_UNREADABLE"} and run.code == 1
        assert noticed == [("folder", 1)]
    finally:
        subprocess.run(allow, check=True, capture_output=True)
    assert Run(workspace, lab).code == 0


def test_a_deep_folder_is_processed(workspace, lab):
    folder = lab / "in"
    prefix = "\\\\?\\" if os.name == "nt" else ""
    for _ in range(6):
        folder = folder / ("d" * 60)
    os.makedirs(prefix + str(folder))
    with open(prefix + str(folder / "a.txt"), "w", encoding="utf-8") as handle:
        handle.write(TEXT)
    assert Run(workspace, lab).statuses == ["saved"]
    shutil.rmtree(prefix + str(lab / "in"))  # Also what pytest could not remove.


# The job and its rules --------------------------------------------------------------------------

def test_a_job_continues_only_with_its_folders_rules_and_language(workspace, lab, monkeypatch):
    write(lab, a="1", b="2")
    assert Run(workspace, lab, stop=1).error == "interrupted"
    saved = outputs(lab)
    assert Run(workspace, lab, language="kk").error == "BULK_OTHER_LANGUAGE"
    with monkeypatch.context() as patch:
        patch.setattr(bulk, "POLICY_VERSION", "detection.v0")
        assert Run(workspace, lab).error == "BULK_OTHER_RULES"
    os.rename(lab / "in", lab / "in-first")
    (lab / "in").mkdir()
    write(lab, z="other")
    shutil.copytree(lab / "in", lab / "other")
    with pytest.raises(ProtectionError, match="BULK_OTHER_FOLDERS"):
        bulk.export(workspace, lab / "other", lab / "out", lab, SEALER, lambda *_: None)
    assert outputs(lab) == saved
    shutil.rmtree(lab / "in")
    os.rename(lab / "in-first", lab / "in")
    assert Run(workspace, lab).statuses == ["resumed", "saved"]
    (lab / "out2").mkdir()
    (lab / "out2" / "mine.txt").write_text("x")
    with pytest.raises(ProtectionError, match="BULK_NOT_EMPTY"):
        bulk.export(workspace, lab / "in", lab / "out2", lab, SEALER, lambda *_: None)
    assert (lab / "out2" / "mine.txt").read_text() == "x"


@pytest.mark.parametrize("version, resumes", [("1.34.9", True), ("1.33.0", False), ("1.30.0", False)])
def test_a_job_of_an_earlier_version_continues_with_the_same_rules(workspace, lab, monkeypatch, version, resumes):
    """The snapshot and receipt exactly as 1.25–1.33 wrote them."""
    import hashlib
    from privacyguard.policies import POLICY_VERSION

    if resumes:
        monkeypatch.setitem(bulk._V2_JOBS, POLICY_VERSION, (version,))

    write(lab, a="1", b="2")
    policy = workspace.policy.policy
    out = lab / "out"
    binding = bulk._key("bulk-v2", version, str(lab / "in"), str(out), out.stat().st_ino, policy.source,
                        policy.digest, policy.default_profile, "ru")
    digests = [hashlib.sha256((lab / "in" / name).read_bytes()).digest() for name in ("a.txt", "b.txt")]
    records = b"".join(bulk._key(name) + digest for name, digest in zip(("a.txt", "b.txt"), digests))
    job = bulk._key(binding.hex(), hashlib.sha256(records).hexdigest()).hex()
    identity = bulk._key(".txt", digests[0].hex())
    copy = "сохранённая копия".encode()
    (out / "000001.txt").write_bytes(copy)
    receipt = json.dumps([job, 1, identity.hex(), ".txt", hashlib.sha256(copy).hexdigest(), "0" * 32, False]).encode()
    with sqlite3.connect(lab / (bulk._key(str(out).casefold()).hex() + ".db")) as db:
        db.execute("CREATE TABLE saved(id INTEGER PRIMARY KEY, source BLOB UNIQUE, receipt BLOB NOT NULL)")
        db.execute("INSERT INTO saved VALUES (0,NULL,?)", (SEALER[0](binding + records),))
        db.execute("INSERT INTO saved VALUES (1,?,?)", (identity, SEALER[0](receipt)))
    db.close()
    run = Run(workspace, lab)
    assert (run.statuses, run.code) == (["resumed", "saved"], 0) if resumes else run.error == "BULK_OTHER_RULES"
    assert (out / "000001.txt").read_bytes() == copy


@workers
def test_an_unwritable_original_format_gives_verified_text(workspace, lab, xlsx_bytes, workers):
    """A name in a sheet title cannot be written back; the window list falls back the same way (SR-05)."""
    real = workspace.protect

    def protect(session_id, *, text_only, **options):
        if not text_only:
            raise ProtectionError("OUTPUT_UNSUPPORTED")
        return real(session_id, text_only=text_only, **options)

    workspace.protect = protect
    (lab / "in" / "a.xlsx").write_bytes(xlsx_bytes())
    partial = []
    code = bulk.export(workspace, lab / "in", lab / "out", lab, SEALER, lambda *_: None, workers=workers,
                       detail=lambda *row: partial.append(row[2]))
    assert code == 0 and partial == [True] and list(outputs(lab)) == ["000001.txt"]


def test_an_export_creates_no_restoration_and_keeps_existing_records(workspace, lab):
    session = workspace.analyze_text(TEXT)
    kept = workspace.protect(session.session_id)
    write(lab, a="1", b="2")
    assert Run(workspace, lab, stop=1).error == "interrupted"
    assert Run(workspace, lab, workers=2).code == 0 and Run(workspace, lab).code == 0
    assert [record["id"] for record in workspace.history()] == [kept.record_id]
    with sqlite3.connect(workspace._home / "history.db") as db:
        assert db.execute("SELECT COUNT(*) FROM pending").fetchone() == (0,)
    db.close()
    for body in outputs(lab).values():
        with pytest.raises(ProtectionError, match="RESTORE_IRREVERSIBLE"):
            workspace.restore_text(body.decode(), kept.record_id, confirmed=True)
    assert workspace.restore_text(kept.content.decode())[0] == TEXT


def test_the_policy_is_parsed_once_while_it_does_not_change(tmp_path, monkeypatch):
    from privacyguard import organization

    organization._parsed.cache_clear()
    source = organization.template_source()
    path = organization.local_policy_path(tmp_path)
    organization.write_policy(path, organization.compile_source(source))
    real, calls = organization.parse_policy, []
    monkeypatch.setattr(organization, "parse_policy", lambda *a: (calls.append(1), real(*a))[1])
    lookup = dict(registry=lambda: (None, True), managed=None)
    first = organization.load_active_policy(tmp_path, **lookup).policy
    assert organization.load_active_policy(tmp_path, **lookup).policy is first and len(calls) == 1
    source["version"] = 7
    path.write_text(json.dumps(organization.compile_source(source)), encoding="utf-8")
    calls.clear()
    assert organization.load_active_policy(tmp_path, **lookup).policy.version == 7
    path.write_text("{}", encoding="utf-8")
    for _ in range(2):  # A refusal is never remembered as a policy.
        assert organization.load_active_policy(tmp_path, **lookup).error == "ORG_POLICY_INVALID"


# Storage ----------------------------------------------------------------------------------------

@workers
def test_low_disk_space_pauses_before_the_disk_is_full(workspace, lab, monkeypatch, workers):
    write(lab, **{str(i): str(i) for i in range(6)})
    real, calls = shutil.disk_usage, []

    def usage(path):
        calls.append(1)
        result = real(path)
        return result if len(calls) < 8 else result._replace(free=bulk.MIN_FREE - 1)

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "disk_usage", usage)
        run = Run(workspace, lab, workers=workers)
        assert run.error == "BULK_SPACE" and "failed" not in run.statuses and len(run.states) < 6
        assert Run(workspace, lab, workers=workers).error == "BULK_SPACE"
    assert not list((lab / "out").glob("*.partial"))
    done = Run(workspace, lab, workers=workers)
    assert done.code == 0 and done.statuses.count("resumed") == len(run.states)


@pytest.mark.parametrize("pages, code", [(None, None), (1, "BULK_SPACE")])
def test_a_full_journal_pauses_the_job(workspace, lab, monkeypatch, pages, code):
    write(lab, **{str(i): str(i) for i in range(12)})
    assert Run(workspace, lab, stop=1).error == "interrupted"
    real = bulk._open_journal

    def limited(stack, path):
        db = real(stack, path)
        db.execute(f"PRAGMA max_page_count={db.execute('PRAGMA page_count').fetchone()[0]}")
        return db

    with monkeypatch.context() as patch:
        if pages:
            patch.setattr(bulk, "_open_journal", limited)
        run = Run(workspace, lab)
    assert run.error == code
    done = Run(workspace, lab)
    assert done.code == 0 and len(outputs(lab)) == 12


def test_a_damaged_journal_never_reports_success(workspace, lab):
    write(lab, a="1", b="2")
    assert Run(workspace, lab).code == 0
    saved = outputs(lab)
    path = next(lab.glob("*.db"))
    whole = path.read_bytes()
    path.write_bytes(b"not a database" * 100)
    assert Run(workspace, lab).error == "VAULT_INTEGRITY"
    path.write_bytes(whole)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE saved SET receipt=(SELECT receipt FROM saved WHERE id=2) WHERE id=1")
    db.close()
    assert Run(workspace, lab).error == "VAULT_INTEGRITY" and outputs(lab) == saved


# Messages ---------------------------------------------------------------------------------------

def test_the_command_explains_every_outcome(workspace, lab, monkeypatch, capsys):
    from privacyguard import messages

    assert len({frozenset(words) for words in messages.BULK.values()}) == 1
    assert set(messages.BULK) == set(messages.LANGUAGES) == set(messages.BULK_RUNNING)
    assert all(len(set(texts)) == 3 for texts in messages._BULK_ERRORS.values())
    write(lab, a="1", c="3")
    (lab / "in" / "photo.png").write_bytes(b"x")
    (lab / "in" / "b.docx").write_bytes(b"PK broken")
    monkeypatch.setattr(bulk, "default_home", lambda: lab)
    monkeypatch.setattr(bulk, "find_sandbox", lambda: (None, "test"))
    monkeypatch.setattr(bulk, "Workspace", lambda *_: workspace)
    command = ["bulk", str(lab / "in"), "--save-to", str(lab / "out"), "--language", "en", "--workers", "2"]
    monkeypatch.setattr(sys, "argv", command)
    assert bulk.main() == 1
    text = capsys.readouterr().out
    assert "unsupported format: 1" in text and "3/3 Saved" in text and "2/3 Failed" in text
    assert "Saved 2 Rechecked 0 Duplicate 0 Failed 1" in text and "Pending 0" in text
    assert "Not complete" in text and "b.docx" not in text
    monkeypatch.setattr(sys, "argv", [*command, "--names"])
    assert bulk.main() == 1 and str(lab / "in" / "b.docx") in capsys.readouterr().out
    monkeypatch.setattr(bulk, "find_sandbox", lambda: (_ for _ in ()).throw(LookupError("SANDBOX_UNAVAILABLE")))
    assert bulk.main() == 1 and "isolated" in capsys.readouterr().out


def test_the_command_ends_with_the_documents_outside_its_list(workspace, lab, monkeypatch, capsys):
    """With every copy finished it said that copies were missing and asked to repeat, which changed nothing."""
    write(lab, a="1")
    monkeypatch.setattr(bulk, "default_home", lambda: lab)
    monkeypatch.setattr(bulk, "find_sandbox", lambda: (None, "test"))
    monkeypatch.setattr(bulk, "Workspace", lambda *_: workspace)
    monkeypatch.setattr(sys, "argv", ["bulk", str(lab / "in"), "--save-to", str(lab / "out"), "--language", "en"])
    assert bulk.main() == 0 and "Complete" in capsys.readouterr().out
    write(lab, b="2")
    assert bulk.main() == 1
    ending = capsys.readouterr().out.splitlines()[-2:]
    assert ending[0].startswith("Added after the start and not protected: 1") and "Repeat" not in ending[1]
    assert ending[1].startswith("Every listed document has a verified copy, but")
    (lab / "out" / "000001.txt").write_text("damaged")
    assert bulk.main() == 1 and capsys.readouterr().out.splitlines()[-1].startswith("Not complete")


def test_the_command_names_an_empty_document_and_a_log_it_could_not_write(workspace, lab, monkeypatch, capsys):
    """An empty document was explained as a wrong choice of folders, and lost log entries were not mentioned."""
    write(lab, a="1")
    (lab / "in" / "b.txt").write_bytes(b"")
    monkeypatch.setattr(bulk, "default_home", lambda: lab)
    monkeypatch.setattr(bulk, "find_sandbox", lambda: (None, "test"))
    monkeypatch.setattr(bulk, "Workspace", lambda *_: workspace)
    monkeypatch.setattr(sys, "argv", ["bulk", str(lab / "in"), "--save-to", str(lab / "out"), "--language", "en"])
    assert bulk.main() == 1
    text = capsys.readouterr().out
    assert "2 The file is empty" in text and "NTFS" not in text and "operations log" not in text

    def broken(*_args, **_options):
        raise AuditError()

    monkeypatch.setattr(workspace.audit, "record", broken)
    (lab / "in" / "b.txt").unlink()
    assert bulk.main() == 1
    assert "operations log" not in capsys.readouterr().out  # Nothing was processed, so no entry was lost.
    (lab / "out" / "000001.txt").unlink()
    assert bulk.main() == 1
    assert "Entries missing in the operations log: 2" in capsys.readouterr().out


# Mixed formats, policy changes, streaming recheck and history concurrency -----------------------

@workers
def test_mixed_formats_partial_coverage_duplicates_and_reconciliation(
    workspace, lab, word_bytes, xlsx_bytes, pdf_bytes, workers,
):
    """All six supported formats (including partial-coverage PDF/Office fallback to verified TXT,
    duplicates, and damaged input) reconcile cleanly across interruption and resume (SR-04, SR-05)."""
    from conftest import make_pptx

    (lab / "in" / "01.txt").write_text(TEXT + "Ref 1\n", encoding="utf-8")
    (lab / "in" / "02.csv").write_text("Имя,Почта\nАйгерим Сапарова,a@example.kz\n", encoding="utf-8")
    docx_blob = word_bytes(text="<w:p><w:r><w:t>aigerim@example.kz</w:t></w:r></w:p>")
    (lab / "in" / "03.docx").write_bytes(docx_blob)
    (lab / "in" / "04.xlsx").write_bytes(xlsx_bytes())
    (lab / "in" / "05.pptx").write_bytes(make_pptx())
    (lab / "in" / "06.pdf").write_bytes(pdf_bytes(mode="text"))
    (lab / "in" / "07-partial.pdf").write_bytes(pdf_bytes(mode="mixed"))
    (lab / "in" / "08-dup.docx").write_bytes(docx_blob)
    (lab / "in" / "09-broken.pdf").write_bytes(b"%PDF-broken")

    assert Run(workspace, lab, stop=4, workers=workers, language="en").error == "interrupted"
    partial_flags = {}

    def detail(index, number, partial, code, path):
        partial_flags[index] = partial

    states = {}
    code = bulk.export(
        workspace, lab / "in", lab / "out", lab, SEALER,
        lambda idx, total, status: states.__setitem__(idx, status),
        detail=detail, workers=workers, language="en",
    )
    assert code == 1  # 09-broken.pdf failed
    assert [states[i] for i in range(1, 10)] == [
        "resumed", "resumed", "resumed", "resumed",
        "saved", "saved", "saved", "duplicate", "failed",
    ]
    assert partial_flags[7] is True and partial_flags[6] is False
    out = outputs(lab)
    assert sorted(out) == [
        "000001.txt", "000002.csv", "000003.docx", "000004.xlsx",
        "000005.pptx", "000006.pdf", "000007.txt",
    ]
    # Deleting the partial-coverage PDF source after export keeps its verified TXT copy.
    (lab / "in" / "07-partial.pdf").unlink()
    again = Run(workspace, lab, workers=workers, language="en")
    assert again.statuses == [
        "resumed", "resumed", "resumed", "resumed",
        "resumed", "resumed", "resumed", "duplicate", "failed",
    ]
    assert again.codes == {7: "BULK_COPY_KEPT", 9: "FORMAT_INVALID"}
    assert outputs(lab) == out


def test_organization_policy_change_stops_mid_job_and_blocks_resume(workspace, lab, monkeypatch):
    """Changing the organization policy stops a running export before publication and refuses resume
    under the changed policy; restoring the original policy completes the job (SR-18, D-62)."""
    from privacyguard import organization

    organization._parsed.cache_clear()
    source = organization.template_source()
    source["version"] = 1
    policy_path = organization.local_policy_path(lab)
    original_compiled = organization.compile_source(source)
    organization.write_policy(policy_path, original_compiled)
    lookup = dict(registry=lambda: (None, True), managed=None)
    monkeypatch.setattr(bulk, "load_active_policy", lambda home: organization.load_active_policy(home, **lookup))
    keys = MemoryKeys()
    ws = Workspace(lab, workspace._sandbox, key_store=keys, sealer=SEALER,
                   policy=organization.load_active_policy(lab, **lookup))
    write(lab, a="1", b="2", c="3", d="4")

    changed = organization.template_source()
    changed["version"] = 2
    changed_compiled = organization.compile_source(changed)

    def report(index, total, status):
        if index == 1:
            organization.write_policy(policy_path, changed_compiled)

    with pytest.raises(ProtectionError) as error:
        bulk.export(ws, lab / "in", lab / "out", lab, SEALER, report, live=True, workers=1)
    assert error.value.code == "BULK_OTHER_RULES"  # A valid policy is not reported as a damaged one.
    policy_path.write_text("{}", encoding="utf-8")
    ws_kept = Workspace(lab, workspace._sandbox, key_store=keys, sealer=SEALER, policy=ws.policy)
    assert Run(ws_kept, lab, live=True, workers=1).error == "ORG_POLICY_INVALID"
    organization.write_policy(policy_path, changed_compiled)
    assert sorted(outputs(lab)) == ["000001.txt"]

    # Resuming with the new policy is refused with BULK_OTHER_RULES.
    ws_new = Workspace(lab, workspace._sandbox, key_store=keys, sealer=SEALER,
                       policy=organization.load_active_policy(lab, **lookup))
    assert Run(ws_new, lab, live=True, workers=1).error == "BULK_OTHER_RULES"
    assert sorted(outputs(lab)) == ["000001.txt"]

    # Restoring the original policy completes the remaining files cleanly.
    organization.write_policy(policy_path, original_compiled)
    ws_orig = Workspace(lab, workspace._sandbox, key_store=keys, sealer=SEALER,
                        policy=organization.load_active_policy(lab, **lookup))
    done = Run(ws_orig, lab, live=True, workers=2)
    assert done.code == 0 and done.statuses == ["resumed", "saved", "saved", "saved"]


def test_resume_recheck_streams_without_reading_full_blob(workspace, lab, monkeypatch):
    """Verified copies on resume are checked via streaming digest without loading full file blobs."""
    write(lab, a="1", b="2", c="3")
    assert Run(workspace, lab, workers=2).code == 0
    saved = outputs(lab)
    calls = []
    real_read = bulk.read_file
    monkeypatch.setattr(bulk, "read_file", lambda path: (calls.append(path), real_read(path))[1])

    recheck = Run(workspace, lab, workers=2)
    assert recheck.code == 0 and recheck.statuses == ["resumed", "resumed", "resumed"]
    assert calls == [] and outputs(lab) == saved

    # Tampering a source file is still caught on streaming recheck.
    (lab / "in" / "b.txt").write_text("tampered", encoding="utf-8")
    tampered = Run(workspace, lab, workers=2)
    assert tampered.code == 1 and tampered.statuses == ["resumed", "failed", "resumed"]
    assert tampered.codes == {2: "SOURCE_CHANGED"} and outputs(lab) == saved


def test_history_masked_markers_are_thread_safe(tmp_path):
    """Concurrent irreversible bulk workers never hit SQLite lock errors on history.db."""
    from concurrent.futures import ThreadPoolExecutor
    from privacyguard._history import _History

    history = _History(tmp_path / "history.db", *SEALER)
    errors = []

    def work(i):
        try:
            marker = f"{i:016x}"
            assert not history.contains_marker(marker)
            history.add_masked(marker, 1_700_000_000 + i)
            assert history.contains_marker(marker)
        except Exception as exc:
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(work, range(128)))
    assert not errors and len(history.markers()) == 128


def test_manifest_batches_snapshot_futures(workspace, lab, monkeypatch):
    """Snapshotting a large folder bounds concurrent Futures per batch (prevents 100k handle spike)."""
    from concurrent.futures import ThreadPoolExecutor

    write(lab, **{f"f{i:04}": str(i) for i in range(1050)})
    batch_sizes = []
    real_map = ThreadPoolExecutor.map

    def tracking_map(self, fn, *iterables, **kwargs):
        items = list(iterables[0])
        batch_sizes.append(len(items))
        return real_map(self, fn, items, **kwargs)

    monkeypatch.setattr(ThreadPoolExecutor, "map", tracking_map)
    assert Run(workspace, lab, stop=1, workers=4).error == "interrupted"
    assert batch_sizes == [1000, 50]
