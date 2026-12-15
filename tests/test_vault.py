"""Synthetic data only. Exercise persisted authorization and the local recovery boundary."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Event
from uuid import UUID, uuid4

import pytest

from privacyguard import vault as vault_module
from privacyguard._parser_worker import extract
from privacyguard.detection import DetectionContext, Detector, Rule, Validation
from privacyguard.document_ir import DocumentFormat, ValueKind, decode_ir
from privacyguard.ingestion import analyze_document, ingest_document
from privacyguard.policies import Action, CategoryRule, PolicyEngine, Profile
from privacyguard.tokenization import Mask, Text, TokenRef
from privacyguard.vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError
from privacyguard.vault_keys import WindowsKeyStore


ALL = Permission.TOKENIZE | Permission.RESTORE
EMAIL = "sensitive.contact@example.test"


class TestKeyStore:
    __test__ = False

    def __init__(self):
        self.values = {}

    def create(self, vault_id, version):
        return self.values.setdefault((vault_id, version), os.urandom(32))

    def load(self, vault_id, version):
        return self.values[vault_id, version]


@pytest.fixture
def store(tmp_path):
    keys = TestKeyStore()
    authority, data = tmp_path / "authority.db", tmp_path / "values.db"
    control = VaultAuthority(authority, data, keys)
    control.initialize()
    return control, Vault(authority, data, keys), data, keys


def make_scope():
    return Scope("tenant-id-private", "owner-id-private", "session-id-private", str(uuid4()), 1)


def context(scope, epoch=1):
    return TrustedContext(scope.tenant_id, scope.owner_user_id, scope.session_id, epoch)


def enroll(control, scope, rights=ALL, expiry=None):
    epoch = control.enroll(scope, rights, expires_at=int(time.time()) + 300 if expiry is None else expiry)
    return context(scope, epoch)


def local(scope, blob=None, format="csv"):
    if blob is None:
        blob = f"{EMAIL},{EMAIL}\n".encode()
    format = DocumentFormat(format)
    payload = json.loads(json.dumps(extract(blob, format, [None, "," if format is DocumentFormat.CSV else None, False])))
    return decode_ir(payload, scope.document_id, scope.document_version, format)


def analyze(document, profile=Profile.FINANCIAL_ANALYSIS, **kwargs):
    return analyze_document(document, access_granted=True, profile=profile, **kwargs)


def refs(projection):
    return tuple(node for item in projection.elements for node in item.fragments if type(node) is TokenRef)


def records(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT kind, count(*) FROM records GROUP BY kind ORDER BY kind").fetchall()


def change_db(path, sql, parameters=()):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql, parameters)


def test_exact_unicode_typed_fragments_and_literal_tokens(store, caplog):
    control, vault, data, keys = store
    scope = make_scope()
    ctx = enroll(control, scope)
    lines = '" 🙂e\u0301@example.test \r\n",é@example.test,🙂e\u0301@example.test,plain\r\n'
    # An emoji may delimit the email; the code points outside the detected span stay literal.
    document = local(scope, lines.encode())
    projection = vault.tokenize(scope, ctx, analyze(document))
    assert projection.external_action is Action.BLOCK
    found = refs(projection)
    assert len(found) == 3 and found[0] == found[2] and found[0] != found[1]
    assert found[0].category == "EMAIL_ADDRESS" and found[0].value_kind is ValueKind.TEXT
    restored = vault.restore_document(scope, ctx, projection.projection_id)
    assert [item.text.encode() for item in restored.elements] == [item.segment.text.encode() for item in document.elements]
    literal = "[EMAIL_ADDRESS_" + found[0].ref_id + "]"
    assert vault.restore_fragments(scope, ctx, projection.projection_id,
                                   (found[1], Text(literal), found[0], found[1])) == (
        "é@example.test" + literal + "e\u0301@example.test" + "é@example.test"
    )
    assert "example.test" not in repr((document, projection, restored, ctx, scope))
    assert "example.test" not in caplog.text
    for path in (data, data.with_name("authority.db")):
        contents = path.read_bytes()
        assert all(part not in contents for part in (b"example.test", b"tenant-id-private", b"session-id-private"))
        assert all(key not in contents for key in keys.values.values())


def test_token_like_value_restored_once(store):
    control, vault, _, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    text = "[EMAIL_ADDRESS_0123456789abcdef0123456789abcdef]"
    document = local(scope, f'"{text}",{EMAIL}\n'.encode())
    rule = Rule("custom.opaque.literal.v1", "COMMERCIAL_TERMS", re.escape(text), 1.0,
                validator=lambda _: Validation.STRUCTURE_VALID)
    projection = vault.tokenize(scope, ctx, analyze(document, engine=PolicyEngine(Detector(ner_model=None, extra_rules=(rule,)))))
    assert refs(projection)[0].category == "COMMERCIAL_TERMS"
    assert vault.restore_document(scope, ctx, projection.projection_id).elements[0].text == text


def test_masks_overlap_and_preserves_allow(store):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    document = local(scope, f"{EMAIL},plain\n".encode())
    projection = vault.tokenize(scope, ctx, analyze(
        document, trusted_fields={document.elements[0].locator.path: DetectionContext(field_name="contract terms")},
    ))
    assert projection.elements[0].fragments == (Mask(),)
    assert projection.elements[1].fragments == (Text("plain"),)
    assert records(data) == [(2, 1)]
    assert vault.restore_document(scope, ctx, projection.projection_id).elements[0].text == "[MASK]"
    strict = vault.tokenize(scope, ctx, analyze(document, Profile.STRICT))
    assert strict.elements[0].fragments == (Mask(),)
    assert len(refs(vault.tokenize(scope, ctx, analyze(document, Profile.BASIC_PII)))) == 1


def test_missing_results_incomplete_coverage_and_policy_block_never_commit(store, xlsx_bytes):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    document = local(scope, b"contract terms: top secret,ok\n")
    attempts = (
        analyze(document, Profile.BASIC_PII),
        analyze(document, required_rules=frozenset({"no-such-rule"})),
        analyze_document(document),
        replace(analyze(document), decisions=()),
        analyze(replace(document, elements=document.elements[1:])),
        analyze(local(scope, xlsx_bytes(cell='<c r="H2"><f>WEBSERVICE("https://example.test")</f></c>'), "xlsx")),
    )
    for attempt in attempts:
        with pytest.raises(VaultError, match="^POLICY_BLOCKED$"):
            vault.tokenize(scope, ctx, attempt)
    assert records(data) == []
    decision = analyze(document, Profile.BASIC_PII,
                       category_rules=(CategoryRule("COMMERCIAL_TERMS", Action.MASK),))
    assert vault.tokenize(scope, ctx, decision).elements[0].fragments[-1] == Mask()


def test_detector_report_without_mandatory_rules_fails_closed(store, monkeypatch):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    engine = PolicyEngine()
    scan = Detector.scan
    monkeypatch.setattr(Detector, "scan", lambda self, *args, **kwargs: replace(
        scan(self, *args, **kwargs), rules_run=frozenset(),
    ))
    analysis = analyze(local(scope), engine=engine)
    with pytest.raises(VaultError, match="POLICY_BLOCKED"):
        vault.tokenize(scope, ctx, analysis)
    assert records(data) == []


def test_scope_epochs_permissions_and_document_generation(store):
    control, vault, _, _ = store
    scope = make_scope()
    ctx = enroll(control, scope, Permission.RESTORE)
    analysis = analyze(local(scope))
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.tokenize(scope, ctx, analysis)
    ctx = context(scope, control.set_access(scope, 1, Permission.TOKENIZE))
    projection = vault.tokenize(scope, ctx, analysis)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(scope, ctx, projection.projection_id)
    current = context(scope, control.set_access(scope, 2, ALL))
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.tokenize(scope, ctx, analysis)
    with pytest.raises(VaultError, match="REFERENCE_INVALID"):
        vault.restore_document(scope, current, projection.projection_id)
    issued = vault.tokenize(scope, current, analysis)
    assert refs(issued) != refs(projection)
    for altered in (replace(current, tenant_id="other"), replace(current, user_id="other"),
                    replace(current, session_id="other")):
        with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
            vault.restore_document(scope, altered, issued.projection_id)
    with pytest.raises(VaultError, match="DOCUMENT_VERSION_CONFLICT"):
        vault.tokenize(scope, current, analyze(local(scope, b"new@example.test,plain\n")))
    for other in (replace(scope, tenant_id="other"), replace(scope, owner_user_id="other"),
                  replace(scope, session_id="other"), replace(scope, document_id=str(uuid4()))):
        other_context = enroll(control, other)
        other_projection = vault.tokenize(other, other_context, analyze(local(other)))
        assert refs(other_projection) != refs(issued)
        with pytest.raises(VaultError, match="REFERENCE_INVALID"):
            vault.restore_document(other, other_context, issued.projection_id)
    updated = replace(scope, document_version=2)
    next_context = enroll(control, updated)
    updated_projection = vault.tokenize(updated, next_context, analyze(local(updated)))
    assert refs(updated_projection) != refs(issued)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(scope, current, issued.projection_id)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        enroll(control, replace(scope, session_id="outdated"))


def test_forged_corrupted_and_unissued_reference_rejected_atomically(store):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    doc = local(scope, f"{EMAIL},second@example.test\n".encode())
    projection = vault.tokenize(scope, ctx, analyze(doc))
    first, second = refs(projection)
    masked = vault.tokenize(scope, ctx, analyze(doc, Profile.STRICT))
    with pytest.raises(VaultError, match="REFERENCE_INVALID"):
        vault.restore_fragments(scope, ctx, masked.projection_id, (first,))
    for invalid in (replace(first, ref_id="0" * 32), replace(first, ref_id=first.ref_id[:-1]),
                    replace(first, category="PERSON"), replace(first, value_kind=ValueKind.NUMBER), first.ref_id):
        with pytest.raises(VaultError, match="^REFERENCE_INVALID$") as failed:
            vault.restore_fragments(scope, ctx, projection.projection_id, (second, invalid))
        assert EMAIL not in str(failed.value)
    for invalid in ("0" * 32, projection.projection_id[:-1]):
        with pytest.raises(VaultError, match="REFERENCE_INVALID"):
            vault.restore_document(scope, ctx, invalid)
    change_db(data, "UPDATE records SET payload=(SELECT payload FROM records WHERE kind=1 AND id=?) "
                    "WHERE kind=1 AND id=?", (bytes.fromhex(first.ref_id), bytes.fromhex(second.ref_id)))
    with pytest.raises(VaultError, match="^VAULT_INTEGRITY$") as failed:
        vault.restore_document(scope, ctx, projection.projection_id)
    assert failed.value.__context__ is None
    with pytest.raises(VaultError, match="VAULT_INTEGRITY"):
        control.rotate_keys()


def test_parallel_retry_has_one_mapping_and_one_projection(store):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    analysis = analyze(local(scope))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: vault.tokenize(scope, ctx, analysis), range(24)))
    assert all(result == results[0] for result in results)
    assert records(data) == [(1, 1), (2, 1)]


@pytest.mark.parametrize("operation", ["tokenize", "restore"])
def test_delete_serializes_with_in_progress_operation(store, monkeypatch, operation):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    analysis = analyze(local(scope))
    projection = vault.tokenize(scope, ctx, analysis)
    entered, proceed, deleting, deleted = Event(), Event(), Event(), Event()
    name = "_materialize" if operation == "tokenize" else "_render"
    original = getattr(vault_module, name)

    def pause(*args):
        entered.set()
        assert proceed.wait(5)
        return original(*args)

    def delete():
        deleting.set()
        control.delete(scope, ctx.authz_epoch)
        deleted.set()

    monkeypatch.setattr(vault_module, name, pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        working = pool.submit(vault.tokenize, scope, ctx, analysis) if operation == "tokenize" else pool.submit(
            vault.restore_document, scope, ctx, projection.projection_id,
        )
        try:
            assert entered.wait(5)
            revoking = pool.submit(delete)
            assert deleting.wait(5)
            assert not deleted.wait(0.2)
        finally:
            proceed.set()
        working.result(5)
        revoking.result(5)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(scope, ctx, projection.projection_id)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.tokenize(scope, ctx, analysis)
    assert control.purge_expired() == 2 and records(data) == []


def test_projection_failure_rolls_back_writes_and_source_binding(store, monkeypatch):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    writer = vault_module._write_record

    def no_disk(tx, tag, space, kind, *args):
        if kind == 2:
            raise sqlite3.OperationalError("disk full: " + EMAIL)
        writer(tx, tag, space, kind, *args)

    with monkeypatch.context() as patch:
        patch.setattr(vault_module, "_write_record", no_disk)
        with pytest.raises(VaultError, match="^VAULT_UNAVAILABLE$") as error:
            vault.tokenize(scope, ctx, analyze(local(scope)))
        assert error.value.__context__ is None
        assert records(data) == []
    projection = vault.tokenize(scope, ctx, analyze(local(scope, b"retry@example.test,plain\n")))
    assert len(refs(projection)) == 1


def test_ttl_delete_revocation_and_restore_of_older_snapshot(store, tmp_path, monkeypatch):
    control, vault, data, _ = store
    now = int(time.time())
    monkeypatch.setattr(vault_module.time, "time", lambda: now)
    survivors, revoked, deleted, expiring = (make_scope() for _ in range(4))
    contexts = [enroll(control, scope, expiry=now + ttl)
                for scope, ttl in zip((survivors, revoked, deleted, expiring), (30, 30, 30, 3), strict=True)]
    scopes = survivors, revoked, deleted, expiring
    projections = [vault.tokenize(scope, ctx, analyze(local(scope)))
                   for scope, ctx in zip(scopes, contexts, strict=True)]
    snapshot = tmp_path / "encrypted-snapshot.db"
    control.backup_data(snapshot)
    assert EMAIL.encode() not in snapshot.read_bytes()
    assert control.set_access(revoked, 1, Permission.NONE) == 2
    control.delete(deleted, 1)
    now += 3
    assert control.purge_expired() == 6
    # Simulate loss of the data file with the live authority and keys intact.
    data.unlink()
    control.restore_data_offline(snapshot)
    assert vault.restore_document(survivors, contexts[0], projections[0].projection_id).elements[0].text == EMAIL
    for index in (1, 2, 3):
        with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
            vault.restore_document(scopes[index], contexts[index], projections[index].projection_id)
    now -= 3
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(expiring, contexts[3], projections[3].projection_id)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        enroll(control, deleted)
    assert control.purge_expired() == 6 and records(data) == [(1, 1), (2, 1)]


def test_rotation_missing_key_recovery_and_offline_acl(store, tmp_path):
    control, vault, data, keys = store
    scope = make_scope()
    ctx = enroll(control, scope)
    analysis = analyze(local(scope))
    projection = vault.tokenize(scope, ctx, analysis)
    old_snapshot = tmp_path / "old.db"
    control.backup_data(old_snapshot)
    assert control.rotate_keys() == 2
    assert vault.tokenize(scope, ctx, analysis) == projection
    with pytest.raises(VaultError, match="VAULT_INTEGRITY"):
        control.restore_data_offline(old_snapshot)
    assert vault.restore_document(scope, ctx, projection.projection_id).elements[0].text == EMAIL
    latest = tmp_path / "latest.db"
    control.backup_data(latest)
    ident = next(ident for ident, version in keys.values if version == 2)
    lost = keys.values.pop((ident, 2))
    with pytest.raises(VaultError, match="KEY_UNAVAILABLE"):
        vault.restore_document(scope, ctx, projection.projection_id)
    data.unlink()
    control.delete(scope, 1)
    keys.values[ident, 2] = lost
    control.restore_data_offline(latest)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(scope, ctx, projection.projection_id)


def test_scope_expires_before_release_even_when_authorized_at_start(store, monkeypatch):
    control, vault, _, _ = store
    now = int(time.time())
    monkeypatch.setattr(vault_module.time, "time", lambda: now)
    scope = make_scope()
    ctx = enroll(control, scope, expiry=now + 5)
    projection = vault.tokenize(scope, ctx, analyze(local(scope)))
    render = vault_module._render

    def expire(*args):
        nonlocal now
        output = render(*args)
        now += 5
        return output

    monkeypatch.setattr(vault_module, "_render", expire)
    with pytest.raises(VaultError, match="AUTH_SCOPE_INVALID"):
        vault.restore_document(scope, ctx, projection.projection_id)


def test_corrupted_acl_and_missing_mapping_fail_backup_verification(store, tmp_path):
    control, vault, data, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    projection = vault.tokenize(scope, ctx, analyze(local(scope)))
    change_db(data, "DELETE FROM records WHERE kind=1")
    destination = tmp_path / "incomplete.db"
    with pytest.raises(VaultError, match="REFERENCE_INVALID"):
        control.backup_data(destination)
    assert not destination.exists()
    assert list(tmp_path.glob(".vault-backup-*")) == []
    with pytest.raises(VaultError, match="REFERENCE_INVALID"):
        vault.restore_document(scope, ctx, projection.projection_id)
    change_db(data.with_name("authority.db"), "UPDATE scopes SET state=zeroblob(length(state))")
    with pytest.raises(VaultError, match="VAULT_INTEGRITY"):
        vault.tokenize(scope, ctx, analyze(local(scope)))


@pytest.mark.parametrize("format", list(DocumentFormat))
def test_document_formats_preserve_coordinates_and_semantics(store, request, format):
    control, vault, _, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    blob = f"{EMAIL},plain\n".encode() if format in (DocumentFormat.CSV, DocumentFormat.TEXT) else \
        request.getfixturevalue({"pdf": "pdf_bytes", "docx": "word_bytes", "xlsx": "xlsx_bytes", "pptx": "pptx_bytes"}[format])()
    document = local(scope, blob, format)
    # Format semantics are checked on rule findings only: an unreviewed model finding is masked.
    projection = vault.tokenize(scope, ctx, analyze(document, engine=PolicyEngine(Detector(ner_model=None))))
    assert refs(projection) and projection.format is format
    restored = vault.restore_document(scope, ctx, projection.projection_id)
    for source, protected, result in zip(document.elements, projection.elements, restored.elements, strict=True):
        assert source.locator == protected.locator == result.locator
        assert source.kind is result.value_kind is protected.value_kind
        assert source.segment.text.encode() == result.text.encode()
    if format is DocumentFormat.XLSX:
        assert any(item.value_kind is ValueKind.NUMBER and item.text == "12345678901234567890.1200"
                   for item in restored.elements)


@pytest.mark.docker_worker
@pytest.mark.parametrize("format", list(DocumentFormat))
def test_real_worker_to_vault(store, request, format, sandbox):
    control, vault, _, _ = store
    scope = make_scope()
    ctx = enroll(control, scope)
    blob = f"{EMAIL},plain\n".encode() if format in (DocumentFormat.CSV, DocumentFormat.TEXT) else \
        request.getfixturevalue({"pdf": "pdf_bytes", "docx": "word_bytes", "xlsx": "xlsx_bytes", "pptx": "pptx_bytes"}[format])()
    document = ingest_document(blob, format, sandbox=sandbox,
                               document_id=UUID(scope.document_id), document_version=scope.document_version)
    # Worker round trip on rule findings; an unreviewed model finding would be masked irreversibly.
    projection = vault.tokenize(scope, ctx, analyze(document, engine=PolicyEngine(Detector(ner_model=None))))
    restored = vault.restore_document(scope, ctx, projection.projection_id)
    assert refs(projection) and [item.text for item in restored.elements] == [e.segment.text for e in document.elements]


@pytest.mark.skipif(os.name != "nt", reason="user-bound Windows DPAPI")
def test_dpapi_restart_and_crash_in_write_transaction(tmp_path):
    home, authority, data = tmp_path / "keys", tmp_path / "authority.db", tmp_path / "values.db"
    home.mkdir()
    keys = WindowsKeyStore(home)
    control = VaultAuthority(authority, data, keys)
    control.initialize()
    scope = make_scope()
    ctx = enroll(control, scope)
    script = """
import json, os, sys
from pathlib import Path
from privacyguard import vault as v
from privacyguard._parser_worker import extract
from privacyguard.document_ir import DocumentFormat, decode_ir
from privacyguard.ingestion import analyze_document
from privacyguard.vault_keys import WindowsKeyStore

home, guard, data, *ids = sys.argv[1:]
scope = v.Scope(*ids, 1)
fmt = DocumentFormat.CSV
blob = b"crash@example.test,crash@example.test\\n"
wire = json.loads(json.dumps(extract(blob, fmt, [None, ",", False])))
doc = decode_ir(wire, scope.document_id, 1, fmt)
write = v._write_record

def interrupt(tx, tag, space, kind, *args):
    if kind == 2:
        os._exit(19)
    write(tx, tag, space, kind, *args)

v._write_record = interrupt
vault = v.Vault(Path(guard), Path(data), WindowsKeyStore(Path(home)))
vault.tokenize(scope, v.TrustedContext(*ids[:3], 1),
               analyze_document(doc, access_granted=True, profile="financial_analysis"))
"""
    # Import the same source or installed wheel as the parent process.
    location = str(vault_module.__file__).rsplit(os.sep, 2)[0]
    result = subprocess.run(
        [sys.executable, "-c", script, str(home), str(authority), str(data),
         scope.tenant_id, scope.owner_user_id, scope.session_id, scope.document_id],
        env={**os.environ, "PYTHONPATH": location}, capture_output=True, timeout=40, check=False,
    )
    assert result.returncode == 19, result.stderr.decode(errors="replace")
    restarted = Vault(authority, data, WindowsKeyStore(home))
    projection = restarted.tokenize(scope, ctx, analyze(local(scope)))
    assert records(data) == [(1, 1), (2, 1)]
    assert restarted.restore_document(scope, ctx, projection.projection_id).elements[0].text == EMAIL
    assert control.rotate_keys() == 2
    envelopes = list(home.glob("*.dpapi"))
    assert len(envelopes) == 3
    active = next(path for path in envelopes if path.name.endswith(".2.dpapi"))
    active.write_bytes(active.read_bytes()[:-1])
    with pytest.raises(VaultError, match="KEY_UNAVAILABLE"):
        restarted.restore_document(scope, ctx, projection.projection_id)


def test_projections_of_every_earlier_policy_version_stay_restorable():
    """Each detection.vN since v2 shares the wire format: an upgrade must never lock out a record
    (1.15.0-1.17.0 omitted v17-v19 from the compatible set)."""
    from privacyguard.policies import POLICY_VERSION
    from privacyguard.tokenization import COMPATIBLE_POLICY_VERSIONS, EXTRACTION_VERSION, _rebuild_document

    current = int(POLICY_VERSION.removeprefix("detection.v"))
    expected = {"stage3.v1", *(f"detection.v{n}" for n in range(2, current + 1))}
    assert COMPATIBLE_POLICY_VERSIONS == expected
    for policy in expected:
        assert _rebuild_document("ab" * 16, ["txt", EXTRACTION_VERSION, "strict", policy, []]).policy_version == policy
    with pytest.raises(ValueError):
        _rebuild_document("ab" * 16, ["txt", EXTRACTION_VERSION, "strict", f"detection.v{current + 1}", []])


def test_rollback_keeps_the_vault_open_beside_records_of_a_later_version(store, monkeypatch):
    """After `-AllowDowngrade` the older version meets projections of a later detection policy: they
    are authentic, so the Vault opens and every other record restores; those records are refused
    (1.19.0 refused the whole Vault after 1.22.0 protected one document)."""
    from privacyguard.policies import POLICY_VERSION
    from privacyguard.tokenization import _document_wire

    control, vault, _, _ = store
    later = f"detection.v{int(POLICY_VERSION.removeprefix('detection.v')) + 1}"
    older, newer = make_scope(), make_scope()
    older_context, newer_context = enroll(control, older), enroll(control, newer)
    kept = vault.tokenize(older, older_context, analyze(local(older)))
    monkeypatch.setattr(vault_module, "_document_wire", lambda document: (*_document_wire(document)[:3], later,
                                                                          _document_wire(document)[4]))
    written = vault.tokenize(newer, newer_context, analyze(local(newer)))
    monkeypatch.undo()
    control.verify_data()
    with pytest.raises(VaultError, match="VAULT_RECORD_NEWER"):
        vault.restore_document(newer, newer_context, written.projection_id)
    assert vault.restore_document(older, older_context, kept.projection_id).elements[0].text == EMAIL
    # A malformed or earlier version is still damage, never a later record.
    for policy in ("detection.v0", "detection.v01", "detection.vx", "detection.v1234567", 7):
        assert not vault_module.later_policy(["txt", "stage4.v1", "strict", policy, []])
    assert vault_module.later_policy(["txt", "stage4.v1", "strict", later, []])
