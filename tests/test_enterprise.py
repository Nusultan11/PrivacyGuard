"""Enterprise functions: organization policy, corporate dictionaries, restoration rights and lifecycle,
audit log, batch processing, Explorer intake and administration API (D-36…D-38).

Document text is synthetic and used for functional checks only.
"""

import contextlib
import io
import json
import os
import re
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest

from privacyguard import audit, ingestion
from privacyguard.audit import AuditLog, Query
from privacyguard.corporate import (
    DictionaryError, build_rules, compile_pattern, iter_matches, phrase_digests, start_digests, term_words,
)
from privacyguard.detection import Detector
from privacyguard.organization import (
    BUILT_IN, ActivePolicy, PolicyError, compile_source, load_active_policy, local_policy_path, parse_policy,
    policy_from_source, source_from_policy, template_source, trusted_location, write_policy,
)
from privacyguard.protection import ProtectionError, Workspace
from privacyguard.segments import Segment
from conftest import SEALER, TEXT, MemoryKeys, call, inprocess_parse, marker, serve, wait

PROJECT_TEXT = "Отчёт по проекту Альфа-Север: Айгерим Сапарова согласовала договор ДОГ-2024/17 с ТОО «Береке Агро»."


def source(**changes) -> dict:
    data = template_source()
    data["dictionary"]["terms"] = [
        {"term": "Проект Альфа-Север", "category": "CORPORATE_PROJECT", "forms": True},
        {"term": "Береке Агро", "category": "ORGANIZATION"},
    ]
    data["patterns"] = [{"id": "contract", "name": "Договор", "category": "CORPORATE_ID", "regex": r"ДОГ-\d{4}/\d{2}"}]
    data.update(changes)
    return data


def active(policy) -> ActivePolicy:
    return ActivePolicy(policy, None, None, True)


@pytest.fixture
def make_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(ingestion, "parse_isolated", inprocess_parse)

    def factory(policy=BUILT_IN, *, home=None, clock=time.time):
        return Workspace(home or tmp_path, object(), key_store=MemoryKeys(), sealer=SEALER, clock=clock,
                         policy=active(policy) if not isinstance(policy, ActivePolicy) else policy)
    return factory


# Corporate dictionaries ----------------------------------------------------------------------

def entry(salt, term, category, forms=False):
    words = term_words(term)
    return (phrase_digests(salt, words, forms), start_digests(salt, words, forms), category, forms,
            (len(words) + 1) // 2)


def test_dictionary_matches_exact_and_word_forms_on_source_offsets():
    salt = os.urandom(16)
    terms = [("Проект Альфа", "CORPORATE_PROJECT", True), ("Айгерим Сапарова", "PERSON", False),
             ("Береке", "ORGANIZATION", True)]
    entries = [entry(salt, term, category, forms) for term, category, forms in terms]
    rules = build_rules(salt, entries, [])
    text = "По проекту альфы и ПРОЕКТА Альфа: айгерим  сапарова; Берекенің ісі. Сапарова Айгерим нет."
    found = [(text[start:end], category) for start, end, category in iter_matches(rules, text)]
    assert found == [("проекту альфы", "CORPORATE_PROJECT"), ("ПРОЕКТА Альфа", "CORPORATE_PROJECT"),
                     ("айгерим  сапарова", "PERSON"), ("Берекенің", "ORGANIZATION")]
    # A phrase never spans a line break, and a word inside a longer word is not a match.
    assert list(iter_matches(rules, "Проект\nАльфа, Береке1")) == []


def test_dictionary_terms_and_patterns_are_validated():
    for term in ("", "  ", "ab", "x" * 201, "а б в г д е ж з и", "line\nbreak"):
        with pytest.raises(DictionaryError):
            term_words(term)
    for pattern in ("", "a*", r"(a+)+$" * 3, "(", "x" * 501):
        with pytest.raises(DictionaryError):
            compile_pattern(pattern)
    assert compile_pattern(r"ДОГ-\d{4}").search("ДОГ-1234")
    salt = os.urandom(16)
    with pytest.raises(DictionaryError):
        build_rules(salt, [entry(salt, "Альфа", "PERSON"), entry(salt, "Альфа", "ORGANIZATION")], [])
    with pytest.raises(DictionaryError):
        build_rules(salt, [entry(salt, "Альфа", "SENSITIVE_OTHER")], [])
    # Coinciding stems of word-form terms: the first listed term keeps the stem.
    rules = build_rules(salt, [entry(salt, "Альфа", "CORPORATE_PROJECT", True),
                               entry(salt, "Альфы", "CORPORATE_PRODUCT", True)], [])
    assert {category for _, _, category in iter_matches(rules, "альфой")} == {"CORPORATE_PROJECT"}


def test_corporate_recognizers_join_the_presidio_registry_and_are_confirmed():
    policy = policy_from_source(source())
    detector = Detector(ner_model=None, corporate=policy.corporate)
    report = detector.scan(Segment("s", PROJECT_TEXT))
    found = {(PROJECT_TEXT[item.start:item.end], item.entity_type): item for item in report.findings}
    assert ("проекту Альфа-Север", "CORPORATE_PROJECT") in found
    assert ("ДОГ-2024/17", "CORPORATE_ID") in found
    assert {"corp.dict.corporate_project.v1", "corp.dict.organization.v1", "corp.pattern.contract.v1"} <= report.rules_run
    from privacyguard.policies import Action, Channel, PolicyContext, PolicyEngine

    decision = PolicyEngine(detector).evaluate(Segment("s", PROJECT_TEXT), profile="financial_analysis",
                                               context=PolicyContext(channel=Channel.LOCAL, access_granted=True))
    project = next(span for span in decision.spans if span.finding.entity_type == "CORPORATE_PROJECT")
    assert project.action is Action.TOKENIZE and "MATCH_UNCONFIRMED" not in project.reasons
    # The default detector is unchanged: no organization recognizer runs without a policy.
    assert not any(rule.startswith("corp.") for rule in Detector(ner_model=None).scan(Segment("s", "x")).rules_run)


def test_a_stalling_pattern_blocks_the_segment_instead_of_passing_it(monkeypatch):
    from privacyguard import detection

    policy = policy_from_source(source())
    detector = Detector(ner_model=None, corporate=policy.corporate)
    monkeypatch.setattr(detection, "REGEX_SECONDS", 0.000001)
    with pytest.raises(detection.DetectionError) as error:
        detector.scan(Segment("s", "ДОГ-1234/12 " * 20000))
    assert error.value.code == "DETECTION_TIMEOUT"


# Policy documents -------------------------------------------------------------------------------

def test_deployable_policy_holds_digests_only_and_round_trips():
    document = compile_source(source())
    raw = json.dumps(document, ensure_ascii=False).encode()
    assert "Альфа" not in raw.decode() and "Береке" not in raw.decode()
    policy = parse_policy(raw, "managed")
    assert policy.dictionary_entries == 2 and policy.pattern_count == 1 and len(policy.digest) == 64
    assert set(policy.profiles) == {"general", "hr", "finance", "legal", "procurement", "it", "management"}
    edited = source_from_policy(raw)
    assert edited["dictionary"]["terms"] == [] and len(edited["dictionary"]["sealed"]) == 2
    assert policy_from_source(edited).dictionary_entries == 2


@pytest.mark.parametrize("change, code", [
    ({"profiles": [{"id": "x", "names": {"ru": "X"}, "categories": {"KZ_IIN": "optional"}}]},
     "ORG_POLICY_WEAKENS_LOCKED"),
    ({"profiles": [{"id": "x", "names": {"ru": "X"}, "categories": {"PERSON": "never"}}]}, "ORG_POLICY_WEAKENS_LOCKED"),
    ({"profiles": []}, "ORG_POLICY_INVALID"),
    ({"restore": {"mode": "group"}}, "ORG_POLICY_INVALID"),
    ({"restore": {"mode": "group", "group_sid": "not-a-sid"}}, "ORG_POLICY_INVALID"),
    ({"patterns": [{"id": "p", "category": "CORPORATE_ID", "regex": ".*"}]}, "ORG_POLICY_PATTERN_INVALID"),
    ({"policy_id": "Bad Id"}, "ORG_POLICY_INVALID"),
    ({"unknown": 1}, "ORG_POLICY_INVALID"),
    ({"dictionary": {"terms": [{"term": "Альфа Бета", "category": "PERSON"},
                               {"term": "альфа бета", "category": "ORGANIZATION"}]}}, "ORG_POLICY_TERM_CONFLICT"),
])
def test_invalid_or_weakening_policies_are_refused(change, code):
    with pytest.raises(PolicyError) as error:
        policy_from_source(source(**change))
    assert error.value.code == code


def test_damaged_deployable_policy_is_refused():
    raw = json.dumps(compile_source(source())).encode()
    for bad in (b"", b"{", raw.replace(b'"schema"', b'"schemata"'), raw[:-2], b"\xff" * 10):
        with pytest.raises(PolicyError):
            parse_policy(bad, "managed")


@pytest.mark.skipif(os.name != "nt", reason="Windows security descriptors")
def test_managed_location_must_be_writable_by_administrators_only(tmp_path):
    assert trusted_location(Path(os.environ["SystemRoot"]) / "win.ini")
    own = tmp_path / "policy.json"
    own.write_text("{}")
    assert not trusted_location(own)
    assert not trusted_location(tmp_path / "missing.json")


def test_policy_sources_and_fail_closed_loading(tmp_path, monkeypatch):
    from privacyguard import organization

    monkeypatch.setattr(organization, "trusted_location", lambda path: path.name == "trusted.json")
    home = tmp_path / "home"
    document = compile_source(source())
    assert load_active_policy(home, registry=lambda: (None, True), managed=None).policy is BUILT_IN
    write_policy(local_policy_path(home), document)
    loaded = load_active_policy(home, registry=lambda: (None, True), managed=None)
    assert loaded.policy.source == "local" and loaded.error is None
    # The administrator can forbid personal policies; then the built-in profile applies.
    assert load_active_policy(home, registry=lambda: (None, False), managed=None).policy is BUILT_IN
    local_policy_path(home).write_bytes(b"{damaged")
    assert load_active_policy(home, registry=lambda: (None, True), managed=None).error == "ORG_POLICY_INVALID"
    # A named managed file that is missing, untrusted or invalid stops work; it never falls back.
    missing = tmp_path / "trusted.json"
    assert load_active_policy(home, registry=lambda: (str(missing), True)).error == "ORG_POLICY_UNAVAILABLE"
    untrusted = tmp_path / "other.json"
    untrusted.write_text(json.dumps(document), encoding="utf-8")
    assert load_active_policy(home, registry=lambda: (str(untrusted), True)).error == "ORG_POLICY_UNTRUSTED"
    missing.write_text("{}", encoding="utf-8")
    assert load_active_policy(home, registry=lambda: (str(missing), True)).error == "ORG_POLICY_INVALID"
    missing.write_text(json.dumps(document), encoding="utf-8")
    managed = load_active_policy(home, registry=lambda: (str(missing), True))
    assert managed.policy.source == "managed" and managed.managed_path == str(missing) and not managed.local_allowed


# Workspace under an organization policy ---------------------------------------------------------

def test_dictionary_findings_are_reviewed_protected_and_restored(make_workspace):
    workspace = make_workspace(policy_from_source(source()))
    session = workspace.analyze_text(PROJECT_TEXT, profile="general")
    found = {(item.entity_type, item.value): item for item in session.items.values()}
    assert ("CORPORATE_PROJECT", "проекту Альфа-Север") in found and ("CORPORATE_ID", "ДОГ-2024/17") in found
    # The built-in contract-number rule (detection.v23) never turns the organization's own code into a mask.
    assert found[("CORPORATE_ID", "ДОГ-2024/17")].confidence != "low"
    assert not any(item.entity_type == "CONTRACT_NUMBER" for item in session.items.values())
    output = workspace.protect(session.session_id)
    text = output.content.decode()
    plain = re.sub(r"#[0-9a-f]{16}(?=\])", "", text)  # Labels carry the record's marker (PG-QA-06).
    assert "Альфа" not in text and "ДОГ-2024" not in text and "[ПРОЕКТ-1]" in plain and "[КОД-1]" in plain
    restored, count = workspace.restore_text(text, output.record_id)
    assert restored == PROJECT_TEXT and count >= 3


def test_mandatory_and_optional_categories_follow_the_profile(make_workspace):
    data = source()
    hr = next(profile for profile in data["profiles"] if profile["id"] == "hr")
    hr["categories"]["COMMERCIAL_AMOUNT"] = "optional"
    workspace = make_workspace(policy_from_source(data))
    text = TEXT + "\nСумма договора 450 000 тенге."
    general = workspace.analyze_text(text, profile="general")
    person = next(item for item in general.items.values() if item.entity_type == "PERSON")
    assert not person.locked
    workspace.protect(general.session_id, kept=frozenset({person.item_id}))  # Allowed in the general profile.
    session = workspace.analyze_text(text, profile="hr")
    person = next(item for item in session.items.values() if item.entity_type == "PERSON")
    amount = next(item for item in session.items.values() if item.entity_type == "COMMERCIAL_AMOUNT")
    assert person.locked and not person.default_keep
    assert amount.default_keep and not amount.locked
    with pytest.raises(ProtectionError) as error:
        workspace.protect(session.session_id, kept=frozenset({person.item_id}))
    assert error.value.code == "REVIEW_LOCKED"
    output = workspace.protect(session.session_id, kept=frozenset({amount.item_id}))
    assert "450 000" in output.content.decode() and "Сапарова" not in output.content.decode()


def test_profile_can_forbid_reversible_protection_and_shorten_retention(make_workspace):
    data = source()
    legal = next(profile for profile in data["profiles"] if profile["id"] == "legal")
    legal["reversible"] = False
    finance = next(profile for profile in data["profiles"] if profile["id"] == "finance")
    finance["retention_days"] = 30
    workspace = make_workspace(policy_from_source(data))
    output = workspace.protect(workspace.analyze_text(TEXT, profile="legal").session_id, reversible=True)
    assert not output.summary["reversible"] and output.record_id is None
    started = time.time()
    output = workspace.protect(workspace.analyze_text(TEXT, profile="finance").session_id, reversible=True)
    record = next(item for item in workspace.history() if item["id"] == output.record_id)
    assert abs(record["expires"] - (started + 30 * 86_400)) < 60 and record["profile"] == "finance"


def test_profile_choice_cannot_select_a_hidden_profile(make_workspace):
    data = source(allow_profile_choice=False, default_profile="legal")
    workspace = make_workspace(policy_from_source(data))
    assert workspace.analyze_text(TEXT, profile="general").profile.profile_id == "legal"


def test_a_policy_error_stops_analysis_and_restoration(make_workspace):
    workspace = make_workspace()
    output = workspace.protect(workspace.analyze_text(TEXT).session_id)
    workspace.set_policy(ActivePolicy(None, "ORG_POLICY_UNTRUSTED", "x", False))
    for action in (lambda: workspace.analyze_text(TEXT),
                   lambda: workspace.restore_text(output.content.decode(), output.record_id)):
        with pytest.raises(ProtectionError) as error:
            action()
        assert error.value.code == "ORG_POLICY_UNTRUSTED"


def test_restoration_rights_are_enforced_and_audited(make_workspace, monkeypatch):
    from privacyguard import protection

    workspace = make_workspace()
    output = workspace.protect(workspace.analyze_text(TEXT).session_id)
    text = output.content.decode()
    workspace.set_policy(active(policy_from_source(source(restore={"mode": "none"}))))
    with pytest.raises(ProtectionError) as error:
        workspace.restore_text(text, output.record_id)
    assert error.value.code == "RESTORE_FORBIDDEN"
    group = "S-1-5-21-1-2-3-4567"
    workspace.set_policy(active(policy_from_source(source(restore={"mode": "group", "group_sid": group}))))
    monkeypatch.setattr(protection, "current_user_in_group", lambda sid: False)
    with pytest.raises(ProtectionError):
        workspace.restore(output.name, output.content)
    monkeypatch.setattr(protection, "current_user_in_group", lambda sid: sid == group)
    assert workspace.restore_text(text, output.record_id)[1] >= 1
    denied = workspace.audit.entries(Query(event="restore", outcome="denied"))
    assert denied["total"] == 2 and denied["entries"][0]["code"] == "RESTORE_FORBIDDEN"


def test_restoration_is_not_shown_without_its_audit_entry(make_workspace, monkeypatch):
    workspace = make_workspace()
    output = workspace.protect(workspace.analyze_text(TEXT).session_id)
    from privacyguard.audit import AuditError

    def broken(*_args, **_kwargs):
        raise AuditError()

    monkeypatch.setattr(workspace.audit, "record", broken)
    with pytest.raises(ProtectionError) as error:
        workspace.restore_text(output.content.decode(), output.record_id)
    assert error.value.code == "AUDIT_UNAVAILABLE"
    # Protection itself never waits for the log; the failure is counted.
    workspace.protect(workspace.analyze_text(TEXT).session_id)
    assert workspace.audit_failures >= 2


def test_revocation_and_retention_end_restoration(make_workspace, tmp_path):
    now = [time.time()]
    workspace = make_workspace(clock=lambda: now[0])
    first = workspace.protect(workspace.analyze_text(TEXT).session_id)
    second = workspace.protect(workspace.analyze_text(TEXT + " ").session_id)
    workspace.revoke(first.record_id)
    states = {item["id"]: item["state"] for item in workspace.history()}
    assert states[first.record_id] == "revoked" and states[second.record_id] == "active"
    with pytest.raises(ProtectionError) as error:
        workspace.restore_text(first.content.decode(), first.record_id)
    assert error.value.code == "AUTH_SCOPE_INVALID"
    # A stricter organization limit expires older records at once.
    data = source()
    for profile in data["profiles"]:
        profile["retention_days"] = 10
    now[0] += 11 * 86_400
    workspace.set_policy(active(policy_from_source(data)))
    assert {item["id"]: item["state"] for item in workspace.history()}[second.record_id] == "expired"
    with pytest.raises(ProtectionError):
        workspace.restore_text(second.content.decode(), second.record_id)
    workspace.forget(first.record_id)
    assert first.record_id not in {item["id"] for item in workspace.history()}
    events = {entry["event"] for entry in workspace.audit.entries()["entries"]}
    assert {"revoke", "expire", "delete", "protect", "analyze"} <= events


def test_history_from_an_earlier_version_is_migrated(tmp_path, make_workspace):
    path = tmp_path / "history.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE records (id TEXT PRIMARY KEY, created INTEGER NOT NULL,"
                   " expires INTEGER NOT NULL, output_sha TEXT NOT NULL, payload BLOB NOT NULL)")
    db.close()
    workspace = make_workspace()
    output = workspace.protect(workspace.analyze_text(TEXT).session_id)
    assert workspace.history()[0]["state"] == "active"
    assert workspace.restore_text(output.content.decode(), output.record_id)[1] >= 1


def test_history_of_1_21_gets_its_markers_once_and_finds_records_without_unsealing(tmp_path, make_workspace):
    # QA-1.22: every protection and restoration unsealed every record to read its marker.
    keys = MemoryKeys()
    workspace = Workspace(tmp_path, object(), key_store=keys, sealer=SEALER, policy=active(BUILT_IN))
    output = workspace.protect(workspace.analyze_text(TEXT).session_id)
    path = tmp_path / "history.db"
    with sqlite3.connect(path) as db:
        db.execute("DROP INDEX records_by_marker")
        db.execute("ALTER TABLE records DROP COLUMN marker")  # the 1.21 schema
    db.close()
    reopened = Workspace(tmp_path, object(), key_store=keys, sealer=SEALER, policy=active(BUILT_IN))
    with sqlite3.connect(path) as db:
        markers = [row[0] for row in db.execute("SELECT marker FROM records")]
    db.close()
    assert markers == [marker(output.content.decode())[1:]]
    unsealed = []
    original = reopened._history._unseal
    reopened._history._unseal = lambda data: unsealed.append(1) or original(data)
    assert reopened.record_for_labels(output.content.decode()) == output.record_id
    assert marker(output.content.decode())[1:] in reopened._history.markers() and not unsealed
    assert reopened.restore_text(output.content.decode())[1] >= 1


# Audit log --------------------------------------------------------------------------------------

def test_audit_log_holds_no_content_and_detects_tampering(make_workspace, tmp_path):
    workspace = make_workspace(policy_from_source(source()))
    session = workspace.analyze("Клиенты Сапаровой.txt", PROJECT_TEXT.encode())
    workspace.protect(session.session_id)
    raw = (tmp_path / "audit.db").read_bytes()
    for secret in ("Сапаров", "Альфа", "Береке", "Клиенты", "ДОГ-2024"):
        assert secret.encode() not in raw
    log = workspace.audit
    assert log.verify()["ok"]
    entries = log.entries()["entries"]
    protect = next(entry for entry in entries if entry["event"] == "protect")
    assert protect["policy_id"] == "organization" and protect["verified"] is True  # re-extracted and compared
    assert protect["counts"]["CORPORATE_PROJECT"] >= 1 and protect["format"] == "txt"
    report = log.report()
    assert report["operations"]["protect"]["ok"] == 1 and report["categories"]["CORPORATE_ID"] >= 1
    content, left_out = log.export_csv()
    csv = content.decode("utf-8-sig")
    assert not left_out
    assert csv.startswith("id,ts,event") and "Сапаров" not in csv
    with sqlite3.connect(tmp_path / "audit.db") as db:
        db.execute("UPDATE entries SET outcome='failed' WHERE id=1")
    db.close()
    assert log.verify() == {"ok": False, "entries": 0, "broken_at": 1}


def test_audit_retention_keeps_the_chain_verifiable(tmp_path):
    now = [1_000_000.0]
    log = AuditLog(tmp_path / "audit.db", clock=lambda: now[0])
    for index in range(5):
        log.record("analyze", format="txt", counts={"PERSON": index})
        now[0] += 86_400
    assert log.purge(2) == 3
    assert log.verify() == {"ok": True, "entries": 2, "broken_at": None}
    assert log.entries(Query(start=int(now[0]) - 3 * 86_400))["total"] == 2
    with pytest.raises(Exception):
        log.record("unknown")
    with pytest.raises(Exception):
        log.entries(Query(event="drop table"))


# Window API: batch, intake, administration -------------------------------------------------------

@pytest.fixture
def enterprise_server(make_workspace, tmp_path):
    from privacyguard.app.server import AppState

    workspace = make_workspace(home=tmp_path / "data")
    state = AppState(workspace, "test", home=tmp_path / "data", draft_sealer=SEALER)
    state.settings = {"theme": "system", "language": "ru", "profile": None}
    with serve(state) as base:
        yield base, state


def _batch_done(base, token, batch):
    for _ in range(400):
        view = json.loads(call(base, "GET", f"/api/batch/{batch}", token=token)[2])
        if view["state"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError("batch did not finish")


def test_batch_exports_only_neutral_names_and_reports_each(enterprise_server):
    base, state = enterprise_server
    token = state.token
    status, _, body = call(base, "POST", "/api/batch", json.dumps({"mode": "protect", "reversible": True}).encode(),
                           token)
    batch = json.loads(body)["id"]
    files = [("aigerim.saparova@example.kz.txt", "Отдел/Кадры/note.txt", TEXT.encode()),
             ("other.txt", "../../escape/other.txt", (TEXT + "\nЕщё строка").encode()),
             ("photo.png", "Отдел/photo.png", b"\x89PNG"),
             ("broken.docx", "Отдел/broken.docx", b"PK\x03\x04broken")]
    for name, path, blob in files:
        status, _, body = call(base, "POST", f"/api/batch/{batch}/files", blob, token,
                               {"X-File-Name": name, "X-Relative-Path": path.encode("utf-8").decode("latin-1")
                                if path.isascii() else __import__("urllib.parse").parse.quote(path)})
        assert status == 200
    assert call(base, "POST", f"/api/batch/{batch}/start", b"", token)[0] == 200
    view = _batch_done(base, token, batch)
    statuses = {item["name"]: item["status"] for item in view["items"]}
    assert statuses == {"aigerim.saparova@example.kz.txt": "done", "other.txt": "done", "photo.png": "rejected", "broken.docx": "failed"}
    note = next(item for item in view["items"] if item["name"] == "aigerim.saparova@example.kz.txt")
    assert note["folder"] == "Отдел/Кадры" and note["summary"]["findings"] >= 4 and note["summary"]["record"]
    item_result = json.loads(call(base, "POST", f"/api/batch/{batch}/items/{note['id']}/download", b"", token)[2])
    url = f"/api/downloads/{item_result['download']}"
    status, headers, protected = call(base, "GET", url, token=token)
    assert status == 200 and protected == call(base, "GET", url, token=token)[2]
    assert "example.kz" not in headers["Content-Disposition"] and "example.kz" not in item_result["name"]
    status, _, body = call(base, "POST", f"/api/batch/{batch}/export", b"", token)
    archive = zipfile.ZipFile(io.BytesIO(call(base, "GET", f"/api/downloads/{json.loads(body)['download']}",
                                              token=token)[2]))
    names = archive.namelist()
    assert archive.testzip() is None and archive.read("PG-001.txt") == protected
    assert b"aigerim.saparova@example.kz" not in archive.fp.getvalue()
    assert names == ["PG-001.txt", "PG-002.txt", "PrivacyGuard-отчёт.csv"]
    assert not any(".." in name or name.startswith("/") for name in names)
    report = archive.read("PrivacyGuard-отчёт.csv").decode("utf-8-sig")
    assert all(word not in report for word in ("photo.png", "broken", "Отдел", "escape", "example.kz"))
    assert all(item["reference"] in report for item in view["items"])
    assert "PG-003" in report and "Не поддерживается" in report and "Сапарова" not in report
    for name in names:
        assert b"+7 701 555 01 19" not in archive.read(name)
        assert b"aigerim.saparova@example.kz" not in archive.read(name)
    # A file reviewed by hand replaces its automatic result.
    item = note["id"]
    status, _, body = call(base, "POST", f"/api/batch/{batch}/items/{item}/review", b"", token)
    view = wait(base, token, json.loads(body)["job"])["result"]
    person = next(entry["id"] for entry in view["items"] if entry["category"] == "PERSON")
    status, _, body = call(base, "POST", f"/api/sessions/{view['session']}/protect", json.dumps(
        {"kept": [person], "reversible": False}).encode(), token)
    assert wait(base, token, json.loads(body)["job"])["state"] == "done"
    reviewed = next(entry for entry in json.loads(call(base, "GET", f"/api/batch/{batch}", token=token)[2])["items"]
                    if entry["id"] == item)
    assert reviewed["reviewed"] and reviewed["summary"]["kept"] >= 1


def test_batch_inspection_cancellation_and_limits(enterprise_server, monkeypatch):
    from privacyguard.app import enterprise

    base, state = enterprise_server
    token = state.token
    batch = json.loads(call(base, "POST", "/api/batch", json.dumps({"mode": "inspect", "reversible": True}).encode(),
                            token)[2])["id"]
    # A folder path that is not percent-encoded UTF-8 is refused with a plain error, for files and skipped files.
    for action, headers in (("files", {}), ("skipped", {"X-Skip-Reason": "type"})):
        status, _, body = call(base, "POST", f"/api/batch/{batch}/{action}", TEXT.encode() if action == "files" else b"",
                               token, {"X-File-Name": "f.txt", "X-Relative-Path": "%ff/f.txt", **headers})
        assert status == 400 and json.loads(body)["error"]["code"] == "INPUT_INVALID"
    for index in range(3):
        call(base, "POST", f"/api/batch/{batch}/files", f"{TEXT}\n{index}".encode(), token,
             {"X-File-Name": f"f{index}.txt"})
    call(base, "POST", f"/api/batch/{batch}/start", b"", token)
    view = _batch_done(base, token, batch)
    assert {item["status"] for item in view["items"]} == {"inspected"}
    assert not any(item["download"] for item in view["items"])
    assert not state.workspace._sessions  # every analysis session was closed
    # Switching to protection re-queues the files; cancelling stops the rest.
    assert call(base, "POST", f"/api/batch/{batch}/configure", json.dumps(
        {"mode": "protect", "reversible": False}).encode(), token)[0] == 200
    original = enterprise.BatchManager._process

    def slow(self, batch_object, item, progress):
        time.sleep(0.2)
        return original(self, batch_object, item, progress)

    monkeypatch.setattr(enterprise.BatchManager, "_process", slow)
    call(base, "POST", f"/api/batch/{batch}/start", b"", token)
    call(base, "POST", f"/api/batch/{batch}/cancel", b"", token)
    view = _batch_done(base, token, batch)
    assert view["state"] == "cancelled" and "cancelled" in {item["status"] for item in view["items"]}
    assert call(base, "POST", f"/api/batch/{batch}/retry", b"", token)[0] == 200
    assert {item["status"] for item in _batch_done(base, token, batch)["items"]} == {"done"}
    monkeypatch.setattr(enterprise, "MAX_BATCH_FILES", 3)
    status, _, body = call(base, "POST", f"/api/batch/{batch}/files", TEXT.encode(), token, {"X-File-Name": "x.txt"})
    assert status == 413 and json.loads(body)["error"]["code"] == "BATCH_LIMIT"
    assert call(base, "GET", "/api/batch/" + "0" * 32, token=token)[0] == 404


def test_explorer_intake_opens_one_file_or_a_folder_as_a_batch(enterprise_server, tmp_path):
    base, state = enterprise_server
    token = state.token
    folder = tmp_path / "Входящие"
    (folder / "Архив").mkdir(parents=True)
    (folder / "a.txt").write_text(TEXT, encoding="utf-8")
    (folder / "Архив" / "b.csv").write_text("ФИО;Телефон\nСапарова Айгерим;+7 701 555 01 19\n", encoding="utf-8")
    (folder / "image.png").write_bytes(b"\x89PNG")
    status, _, body = call(base, "POST", "/api/intake", json.dumps(
        {"mode": "protect", "paths": [str(folder)]}).encode(), token)
    assert status == 200 and json.loads(body) == {"ok": True, "files": 2, "skipped": 1}
    status, _, body = call(base, "POST", "/api/intake", json.dumps(
        {"mode": "protect", "paths": [str(folder / "a.txt")]}).encode(), token)
    entries = json.loads(call(base, "GET", "/api/intake", token=token)[2])["entries"]
    assert [entry["kind"] for entry in entries] == ["batch", "single"]
    opened = json.loads(call(base, "POST", f"/api/intake/{entries[0]['id']}/open", b"", token)[2])
    assert {item["folder"] for item in opened["batch"]["items"]} == {"Входящие", "Входящие/Архив"}
    status, _, body = call(base, "POST", f"/api/intake/{entries[1]['id']}/open", b"", token)
    view = wait(base, token, json.loads(body)["job"])["result"]
    assert view["name"] == "a.txt" and view["items"]
    assert json.loads(call(base, "POST", "/api/ping", b"", token)[2])["intake"] == 0
    for bad in ({"mode": "protect", "paths": ["relative.txt"]}, {"mode": "delete", "paths": [str(folder)]},
                {"mode": "protect", "paths": []}):
        assert call(base, "POST", "/api/intake", json.dumps(bad).encode(), token)[0] == 400


def test_explorer_intake_names_a_missing_file_and_refuses_an_endless_folder(enterprise_server, tmp_path, monkeypatch):
    # QA-1.22: a file deleted before the hand-over was reported as an unsupported type, and a folder
    # with many other files was listed in full while the window waited.
    from privacyguard.app import enterprise

    base, state = enterprise_server
    gone = {"mode": "protect", "paths": [str(tmp_path / "удалённый.docx")]}
    status, _, body = call(base, "POST", "/api/intake", json.dumps(gone).encode(), state.token)
    assert status == 400 and json.loads(body)["error"]["code"] == "FILE_UNREADABLE"
    (tmp_path / "picture.png").write_bytes(b"\x89PNG")
    status, _, body = call(base, "POST", "/api/intake", json.dumps(
        {"mode": "protect", "paths": [str(tmp_path / "picture.png")]}).encode(), state.token)
    assert json.loads(body).get("error", {}).get("code") != "FILE_UNREADABLE"  # an existing file is read
    folder = tmp_path / "many"
    folder.mkdir()
    for index in range(30):
        (folder / f"{index}.bin").write_bytes(b"")
    monkeypatch.setattr(enterprise, "MAX_WALK_ENTRIES", 20)
    status, _, body = call(base, "POST", "/api/intake", json.dumps(
        {"mode": "inspect", "paths": [str(folder)]}).encode(), state.token)
    assert status == 413 and json.loads(body)["error"]["code"] == "BATCH_LIMIT"


def test_administrator_draft_test_export_and_local_policy(enterprise_server, tmp_path):
    base, state = enterprise_server
    token = state.token
    admin = json.loads(call(base, "GET", "/api/admin", token=token)[2])
    assert admin["can_apply_local"] and admin["organization"]["source"] == "built-in"
    draft = admin["draft"]
    draft["dictionary"]["terms"] = [{"term": "Проект Альфа-Север", "category": "CORPORATE_PROJECT", "forms": True}]
    assert call(base, "POST", "/api/admin/draft", json.dumps(draft).encode(), token)[0] == 200
    status, _, body = call(base, "POST", "/api/admin/terms", json.dumps(
        {"text": "Береке Агро;ORGANIZATION\nab\nДОГОВОР КУПЛИ\nБереке Агро;ORGANIZATION", "category": "CORPORATE_TERM",
         "forms": False}).encode(), token)
    assert json.loads(body)["added"] == 2 and json.loads(body)["invalid"] == 1
    sample = PROJECT_TEXT + " Телефон: +7 701 555 01 19"
    findings = json.loads(call(base, "POST", "/api/admin/test", json.dumps({"text": sample}).encode(),
                               token)[2])["findings"]
    assert {"dictionary", "builtin"} <= {finding["source"] for finding in findings}
    download = json.loads(call(base, "POST", "/api/admin/export", b'{"kind":"deploy"}', token)[2])
    assert download["name"] == "PrivacyGuard-policy.json"
    deployed = call(base, "GET", f"/api/downloads/{download['download']}", token=token)[2]
    assert "Береке".encode() not in deployed and parse_policy(deployed, "managed").dictionary_entries == 3
    # Apply for this account: new analyses use the dictionary.
    organization = json.loads(call(base, "POST", "/api/admin/apply", b"", token)[2])
    assert organization["source"] == "local" and organization["dictionary_entries"] == 3
    session = state.workspace.analyze_text(PROJECT_TEXT)
    assert any(item.entity_type == "CORPORATE_PROJECT" for item in session.items.values())
    assert json.loads(call(base, "POST", "/api/admin/remove-local", b"", token)[2])["source"] == "built-in"
    # Invalid drafts are refused with plain codes; a managed policy cannot be replaced from the window.
    draft["profiles"][0]["categories"]["CREDIT_CARD"] = "optional"
    status, _, body = call(base, "POST", "/api/admin/draft", json.dumps(draft).encode(), token)
    assert status == 400 and json.loads(body)["error"]["code"] == "ORG_POLICY_WEAKENS_LOCKED"
    state.workspace.set_policy(ActivePolicy(BUILT_IN, None, "C:/ProgramData/PrivacyGuard/policy.json", False))
    status, _, body = call(base, "POST", "/api/admin/apply", b"", token)
    assert status == 403 and json.loads(body)["error"]["code"] == "ORG_POLICY_MANAGED"
    status, _, body = call(base, "POST", "/api/settings", b'{"profile":"hr"}', token)
    assert status == 400  # the built-in policy offers no HR profile


def test_audit_api_filters_reports_and_exports(enterprise_server):
    base, state = enterprise_server
    token = state.token
    session = state.workspace.analyze_text(TEXT)
    state.workspace.protect(session.session_id)
    page = json.loads(call(base, "GET", "/api/audit?event=protect&outcome=ok", token=token)[2])
    assert page["total"] == 1 and page["entries"][0]["mode"] == "reversible"
    assert json.loads(call(base, "GET", "/api/audit/report", token=token)[2])["operations"]["analyze"]["ok"] == 1
    assert json.loads(call(base, "GET", "/api/audit/verify", token=token)[2])["ok"]
    for bad in ("?event=x", "?from=abc", "?offset=-1", "?a=1", "?event=protect&event=analyze"):
        assert call(base, "GET", f"/api/audit{bad}", token=token)[0] == 400
    download = json.loads(call(base, "POST", "/api/audit/export", b'{"event":"protect"}', token)[2])
    content = call(base, "GET", f"/api/downloads/{download['download']}", token=token)[2].decode("utf-8-sig")
    assert content.count("\r\n") == 2 and "Сапарова" not in content and download["left_out"] == 0


def test_a_long_audit_log_exports_its_latest_entries_and_says_what_is_missing(enterprise_server, monkeypatch):
    """A folder job of 100,000 documents writes 200,000 entries: the file held only the oldest, silently."""
    base, state = enterprise_server
    monkeypatch.setattr(audit, "MAX_EXPORT", 3)
    for index in range(5):
        state.workspace.audit.record("analyze", format="txt", kept=index)
    download = json.loads(call(base, "POST", "/api/audit/export", b'{"event":"analyze"}', state.token)[2])
    content = call(base, "GET", f"/api/downloads/{download['download']}", token=state.token)[2].decode("utf-8-sig")
    rows = [line.split(",") for line in content.splitlines()[1:]]
    assert download["left_out"] == 2 and [int(row[0]) for row in rows] == [3, 4, 5]


def test_organization_view_and_restore_rights_in_the_window(enterprise_server, monkeypatch):
    base, state = enterprise_server
    token = state.token
    state.workspace.set_policy(active(policy_from_source(source(restore={"mode": "none"}))))
    view = json.loads(call(base, "GET", "/api/organization", token=token)[2])
    assert view["source"] == "local" and not view["restore"]["allowed"] and len(view["profiles"]) == 7
    assert json.loads(call(base, "POST", "/api/settings", b'{"profile":"hr"}', token)[2])["profile"] == "hr"
    status, _, body = call(base, "POST", "/api/analyze-text", json.dumps({"text": TEXT}).encode(), token)
    result = wait(base, token, json.loads(body)["job"])["result"]
    assert result["profile"]["id"] == "hr"
    assert all(item["locked"] for item in result["items"] if item["category"] == "PERSON")
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps(
        {"text": "[ИМЯ-1]", "record": "a" * 32}).encode(), token)
    assert status == 403 and json.loads(body)["error"]["code"] == "RESTORE_FORBIDDEN"


def test_window_errors_and_categories_in_three_languages(enterprise_server):
    base, state = enterprise_server
    token = state.token
    for language, word in (("kk", "Аты-жөні"), ("en", "Name"), ("ru", "Имя")):
        call(base, "POST", "/api/settings", json.dumps({"language": language}).encode(), token)
        categories = json.loads(call(base, "GET", "/api/categories", token=token)[2])
        assert next(item for item in categories if item["id"] == "PERSON")["label"] == word


# Administration command line -----------------------------------------------------------------

def test_admin_command_validates_and_publishes_a_policy(tmp_path, capsys):
    from privacyguard import admin

    document = compile_source(source())
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    assert admin.main(["validate", "--file", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["policy_id"] == "organization"
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    assert admin.main(["validate", "--file", str(bad)]) == admin.EXIT_INVALID
    target = tmp_path / "ProgramData" / "PrivacyGuard" / "policy.json"
    summary = admin.install_policy(path.read_bytes(), target, secure=False)
    assert summary["dictionary_entries"] == 2 and parse_policy(target.read_bytes(), "managed").version == 1
    if os.name == "nt" and not admin._elevated():
        assert admin.main(["install-policy", "--file", str(path)]) == admin.EXIT_NOT_ELEVATED
    report = admin.diagnostics(tmp_path / "home")
    text = json.dumps(report, ensure_ascii=False)
    assert report["version"] and "checks" in report and "Альфа" not in text


@pytest.mark.skipif(os.name != "nt", reason="Windows icacls")
def test_policy_folder_permissions_leave_the_policy_readable_and_use_commands_icacls_accepts(tmp_path, monkeypatch):
    """Before 1.22.1 one icacls call combined /grant:r with /setowner (refused, exit 87), and its /T gave
    policy.json an empty DACL that nobody could read. The grant and reset run for real here; changing
    the owner to Administrators needs an elevated account (hosted lifecycle qualification)."""
    import subprocess

    from privacyguard import admin, organization

    folder = tmp_path / "PrivacyGuard"
    folder.mkdir()
    policy = folder / "policy.json"
    policy.write_text("{}", encoding="utf-8")
    real, calls = subprocess.run, []

    def run(command, **kwargs):
        calls.append(command)
        if "/setowner" in command:
            return subprocess.CompletedProcess(command, 0)
        return real(command, **kwargs)

    monkeypatch.setattr(admin.subprocess, "run", run)
    admin._protect_folder(folder)
    assert [command[1:] for command in calls] == [
        [str(folder), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F",
         "*S-1-5-32-545:(OI)(CI)RX", "/C", "/Q"],
        [str(folder / "*"), "/reset", "/T", "/C", "/Q"],
        [str(folder), "/setowner", "*S-1-5-32-544", "/T", "/C", "/Q"]]
    assert real(calls[2], capture_output=True).returncode != 87  # A command icacls parses.
    assert policy.read_text(encoding="utf-8") == "{}"  # Readable by Users (the empty DACL was not).
    trusted = {"S-1-5-18", "S-1-5-32-544", "S-1-5-32-545"}
    _, folder_aces = organization._security(folder)
    _, file_aces = organization._security(policy)
    assert not any(flags & 0x10 for _, flags, _, _ in folder_aces)  # Nothing inherited from above.
    assert trusted <= {sid for _, _, _, sid in folder_aces} and trusted <= {sid for _, _, _, sid in file_aces}
    users = [mask for _, _, mask, sid in folder_aces + file_aces if sid == "S-1-5-32-545"]
    assert users and not any(mask & organization._FILE_WRITE for mask in users)
    combined = real(["icacls.exe", str(tmp_path), "/grant:r", "*S-1-5-32-545:(OI)(CI)RX", "/setowner",
                     "*S-1-5-32-544"], capture_output=True)
    assert combined.returncode == 87  # The form used before 1.22.1.


def test_batch_paths_are_cleaned_for_archives():
    from privacyguard.app.enterprise import safe_relative

    assert safe_relative("../../a/./b:c/CON/x.txt") == ("a", "b_c", "_CON", "x.txt")
    assert safe_relative("C:\\Users\\me\\doc.txt") == ("C_", "Users", "me", "doc.txt")
    with pytest.raises(ProtectionError):
        safe_relative("/".join(["d"] * 20))


def test_intake_admission_preserves_pending_files(enterprise_server, tmp_path, monkeypatch):
    from privacyguard.app import enterprise

    _, state = enterprise_server
    path = tmp_path / "sample.txt"
    path.write_bytes(b"sample")
    monkeypatch.setattr(enterprise, "MAX_INTAKE", 1)
    state.add_intake("protect", [str(path)])
    before = state.intake.pending()
    with pytest.raises(ProtectionError, match="APP_BUSY"):
        state.add_intake("inspect", [str(path)])
    assert not state.batches._batches
    key = before[0]["id"]
    with pytest.raises(ProtectionError, match="APP_BUSY"):
        with state.intake.take(key):
            raise ProtectionError("APP_BUSY")
    assert state.intake.pending() == before
    with state.intake.take(key) as entry:
        assert entry.blob == b"sample"
    with pytest.raises(ProtectionError, match="JOB_NOT_FOUND"):
        with state.intake.take(key):
            pytest.fail("duplicate admission")
    monkeypatch.setattr(enterprise, "MAX_BATCHES", 1)
    state.add_intake("inspect", [str(path)])
    original = state.intake.pending()[0]["batch"]
    with pytest.raises(ProtectionError, match="APP_BUSY"):
        state.add_intake("inspect", [str(path)])
    assert state.batches.get(original).pending_intake


def test_startup_and_lifetime_are_independent(tmp_path):
    from contextlib import ExitStack
    from privacyguard.app.__main__ import _claim

    with ExitStack() as owner, ExitStack() as sender:
        assert _claim(owner, tmp_path, "server.lock")
        assert _claim(sender, tmp_path, "startup.lock")
        assert not _claim(sender, tmp_path, "server.lock")
    with ExitStack() as restarted:
        assert _claim(restarted, tmp_path, "server.lock")


@pytest.fixture
def private_folder(tmp_path):
    path = tmp_path / "private"
    path.mkdir()
    if os.name == "nt":
        import subprocess

        for options in (["/reset"], ["/grant:r", os.environ["USERNAME"] + ":(OI)(CI)F"], ["/inheritance:r"]):
            subprocess.run(["icacls", str(path), *options], check=True, capture_output=True)
    return path


def test_folder_export_resume_duplicate_and_conflict(workspace, private_folder, monkeypatch):
    from privacyguard.app import bulk

    tmp_path = private_folder
    source, output = tmp_path / "input", tmp_path / "output"
    source.mkdir()
    output.mkdir()
    for name, content in (("a", TEXT), ("b", TEXT), ("c", TEXT + " 2")):
        (source / (name + ".txt")).write_text(content, encoding="utf-8")
    args = workspace, source, output, tmp_path, SEALER
    states = []

    def report(index, total, status):
        assert total == 3
        states.append(status)

    with monkeypatch.context() as patch:
        patch.setattr(bulk, "LIMIT", 2)
        with pytest.raises(ProtectionError, match="BATCH_LIMIT"):
            bulk.export(*args, report)
    with pytest.raises(KeyboardInterrupt):
        bulk.export(*args, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    first = output / "000001.txt"
    original = first.read_bytes()
    assert b"example.kz" not in original
    with monkeypatch.context() as patch:
        patch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError(28, "full")))
        assert bulk.export(*args, report) == 1
        assert states == ["resumed", "duplicate", "failed"]
    assert bulk.export(*args, report) == 0
    assert states[-3:] == ["resumed", "duplicate", "saved"]
    assert first.read_bytes() == original and len(list(output.iterdir())) == 2
    first.write_bytes(b"conflict")
    assert bulk.export(*args, report) == 1
    assert first.read_bytes() == b"conflict"
    (source / "a.txt").unlink()
    codes = []
    assert bulk.export(*args, report, detail=lambda *row: codes.append(row[3])) == 1
    assert states[-3:] == ["failed", "failed", "resumed"] and codes == ["OUTPUT_UNVERIFIED", "OUTPUT_UNVERIFIED", None]


def test_folder_manifest_limit_without_reading_contents(monkeypatch):
    from privacyguard.app import bulk

    class Entry:
        is_symlink = is_junction = staticmethod(lambda: False)
        is_dir = staticmethod(lambda follow_symlinks: False)

        def __init__(self, name):
            self.name = name

    def entries(count):
        return lambda _folder: contextlib.nullcontext(Entry(f"{i:06}.txt") for i in range(count))

    monkeypatch.setattr(bulk.os, "scandir", entries(100_000))
    assert len(bulk._files(Path("input"))) == 100_000
    monkeypatch.setattr(bulk.os, "scandir", entries(100_001))
    with pytest.raises(ProtectionError, match="BATCH_LIMIT"):
        bulk._files(Path("input"))


def test_folder_snapshot_and_recovery(workspace, private_folder, monkeypatch):
    from privacyguard.app import bulk

    root, out = private_folder / "in", private_folder / "out"
    (root / "nested").mkdir(parents=True)
    out.mkdir()
    first, second = root / "a.txt", root / "nested" / "a.txt"
    first.write_text(TEXT, encoding="utf8")
    second.write_text(TEXT, encoding="utf8")
    args = workspace, root, out, private_folder, SEALER
    states = []

    def report(i, total, status):
        states.append(status)

    with pytest.raises(ProtectionError, match="INPUT_INVALID"):
        bulk.export(workspace, root, second.parent, private_folder, SEALER, report)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", lambda *_a, **_k: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            bulk.export(*args, report)
    assert len(list(out.glob("*.partial"))) == 1
    second.write_text(TEXT + " changed", encoding="utf8")
    assert bulk.export(*args, report) == 1
    assert states == ["resumed", "failed"]
    assert not list(out.glob("*.partial"))
    second.write_text(TEXT, encoding="utf8")
    assert bulk.export(*args, report) == 0
    assert states[-2:] == ["resumed", "duplicate"]
    with sqlite3.connect(next(private_folder.glob("*.db"))) as db:
        db.execute("UPDATE saved SET receipt=zeroblob(32) WHERE id=0")
    with pytest.raises(ProtectionError, match="BULK_OTHER_RULES"):
        bulk.export(*args, report)


def test_folder_missing_pending_and_policy(workspace, private_folder, monkeypatch):
    from privacyguard.app import bulk

    root, out = private_folder / "in", private_folder / "out"
    root.mkdir()
    out.mkdir()
    for i in range(3):
        (root / f"{i}.txt").write_text(TEXT + str(i), encoding="utf8")
    args = workspace, root, out, private_folder, SEALER
    with pytest.raises(KeyboardInterrupt):
        bulk.export(*args, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    (root / "1.txt").unlink()
    states, codes = [], []
    assert bulk.export(*args, lambda *row: states.append(row[-1]), detail=lambda *row: codes.append(row[3])) == 1
    assert states == ["resumed", "failed", "saved"] and codes == [None, "SOURCE_MISSING", None]
    monkeypatch.setattr(bulk, "load_active_policy", lambda _: active(None))
    with pytest.raises(ProtectionError, match="ORG_POLICY_INVALID"):
        bulk.export(*args, lambda *_: None, live=True)


@pytest.mark.parametrize("actual", [b"a", b"abc"])
def test_read_file_rejects_size_change(tmp_path, monkeypatch, actual):
    from privacyguard.app import enterprise

    path = tmp_path / "input.txt"
    path.write_bytes(b"ab")
    monkeypatch.setattr(enterprise, "open", lambda *_: io.BytesIO(actual), raising=False)
    with pytest.raises(ProtectionError, match="FILE_UNREADABLE"):
        enterprise.read_file(path)


def test_folder_parallel_workers_order_duplicates_and_resume(workspace, private_folder):
    from privacyguard.app import bulk

    root, out = private_folder / "in_par", private_folder / "out_par"
    root.mkdir()
    out.mkdir()
    for i in range(12):
        # Files 2 and 7 share identical content with file 0 to test inflight and committed dedup.
        body = TEXT + ("0" if i in (0, 2, 7) else str(i))
        (root / f"{i:02d}.txt").write_text(body, encoding="utf8")
    events = []

    def report(index, total, status):
        events.append((index, total, status))
        if len(events) == 5:
            raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        bulk.export(workspace, root, out, private_folder, SEALER, report, workers=4)
    assert [idx for idx, _, _ in events] == [1, 2, 3, 4, 5]
    assert events[2][2] == "duplicate"

    resumed = []
    rc = bulk.export(workspace, root, out, private_folder, SEALER, lambda i, t, s: resumed.append((i, s)), workers=4)
    assert rc == 0
    assert [idx for idx, _ in resumed] == list(range(1, 13))
    assert resumed[0][1] == "resumed"
    assert resumed[2][1] == "duplicate"
    assert resumed[7][1] == "duplicate"
    assert sum(1 for _, s in resumed if s == "saved") == 6
    assert len(list(out.glob("*.txt"))) == 10  # 12 files minus 2 duplicates

    with pytest.raises(ProtectionError, match="INPUT_INVALID"):
        bulk.export(workspace, root, out, private_folder, SEALER, lambda *_: None, workers=0)


def test_folder_parallel_recovery_disk_full_worker_failure_and_policy(workspace, private_folder, monkeypatch):
    from privacyguard.app import bulk

    root, out = private_folder / "in_rec", private_folder / "out_rec"
    root.mkdir()
    out.mkdir()
    for i in range(6):
        (root / f"{i:02d}.txt").write_text(TEXT + f" rec-{i}", encoding="utf8")

    # 1. Disk exhaustion during parallel publish leaves no .partial files and recovers on retry.
    real_link = os.link
    calls = {"n": 0}

    def flaky_link(src, dst):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError(28, "No space left on device")
        return real_link(src, dst)

    states = []
    with monkeypatch.context() as patch:
        patch.setattr(os, "link", flaky_link)
        rc = bulk.export(workspace, root, out, private_folder, SEALER, lambda i, t, s: states.append((i, s)), workers=3)
    assert rc == 1
    assert states[2] == (3, "failed")
    assert not list(out.glob("*.partial"))

    # 2. Worker failure on the retryable item reports failed without corrupting earlier files.
    real_protect = bulk._protect_one
    with monkeypatch.context() as patch:
        patch.setattr(bulk, "_protect_one", lambda *a, **k: (_ for _ in ()).throw(ProtectionError("PARSER_FAILED")))
        retry_states = []
        rc = bulk.export(workspace, root, out, private_folder, SEALER, lambda i, t, s: retry_states.append((i, s)), workers=3)
    assert rc == 1
    assert retry_states[2] == (3, "failed")
    assert all(s == "resumed" for idx, s in retry_states if idx != 3)

    # 3. Clean recovery finishes the remaining item.
    done_states = []
    assert bulk.export(workspace, root, out, private_folder, SEALER, lambda i, t, s: done_states.append((i, s)), workers=3) == 0
    assert done_states[2] == (3, "saved")

    # 4. Mid-run policy invalidation inside _drain_one aborts immediately (never swallowed as per-file failure).
    root2, out2 = private_folder / "in_pol", private_folder / "out_pol"
    root2.mkdir()
    out2.mkdir()
    for i in range(4):
        (root2 / f"{i:02d}.txt").write_text(TEXT + f" pol-{i}", encoding="utf8")
    pol_calls = {"n": 0}

    def drop_policy(_home):
        pol_calls["n"] += 1
        if pol_calls["n"] >= 3:
            return active(None)
        return workspace.policy

    with monkeypatch.context() as patch:
        patch.setattr(bulk, "load_active_policy", drop_policy)
        with pytest.raises(ProtectionError, match="ORG_POLICY_INVALID"):
            bulk.export(workspace, root2, out2, private_folder, SEALER, lambda *_: None, live=True, workers=2)

