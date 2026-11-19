"""Exercise the public local computation path with synthetic documents."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
from uuid import UUID, uuid4

import pymupdf
import pytest

from privacyguard import computation as implementation
from privacyguard.computation import ComputationRef, Operation, SecureComputation, TableRef, TableSpec
from privacyguard.detection import DetectionContext
from privacyguard.ingestion import ingest_document
from privacyguard.policies import Channel, Profile
from privacyguard.vault import Permission, VaultError
from conftest import R, S, make_package, relationships
from test_documents import sandbox
from test_vault import ALL, analyze, change_db, context, enroll, local, make_scope, store


RIGHTS = ALL | Permission.COMPUTE


def code(expected, fn, *args, **kwargs):
    with pytest.raises(VaultError, match=f"^{expected}$") as caught:
        fn(*args, **kwargs)
    assert caught.value.code == expected


def source(store, blob, *, format="csv", select=None, profile=Profile.FINANCIAL_ANALYSIS,
           rights=RIGHTS, classify=False, scope=None):
    control, vault, _, _ = store
    scope = make_scope() if scope is None else scope
    ctx = enroll(control, scope, rights)
    document = local(scope, blob, format)
    select = select or (lambda path: path[-1] == "cell.2")
    paths = tuple(item.locator.path for item in document.elements if select(item.locator.path))
    options = {"trusted_fields": {path: DetectionContext(field_name="unit price") for path in paths}} if classify else {}
    projection = vault.tokenize(scope, ctx, analyze(document, profile=profile, **options))
    return SecureComputation(vault), scope, ctx, document, projection.projection_id, paths


def register(source_parts, *operations, **kwargs):
    compute, scope, ctx, document, projection, paths = source_parts
    spec = TableSpec(paths, frozenset(operations), **kwargs)
    table = compute.register(scope, ctx, document, projection, spec)
    return compute, scope, ctx, table


def evaluate(compute, scope, ctx, table, operation):
    request = compute.issue(scope, ctx, table, operation)
    return compute.execute(scope, ctx, request)


@pytest.mark.parametrize(("operation", "oracle", "unit"), [
    (Operation.ADD, lambda a, b: a + b, "scalar"),
    (Operation.SUBTRACT, lambda a, b: a - b, "scalar"),
    (Operation.MULTIPLY, lambda a, b: a * b, "scalar"),
    (Operation.DIVIDE, lambda a, b: a / b, "scalar"),
    (Operation.PERCENTAGE_CHANGE, lambda a, b: (b - a) * 100 / a, "percent"),
    (Operation.SUM, lambda a, b: a + b, "scalar"),
    (Operation.AVERAGE, lambda a, b: (a + b) / 2, "scalar"),
    (Operation.MIN, min, "scalar"),
    (Operation.MAX, max, "scalar"),
    (Operation.COUNT, lambda a, b: Fraction(2), "scalar"),
])
def test_arithmetic_against_rational_oracle(store, operation, oracle, unit):
    a, b = "12340007000.12345678901", "-19304.37212310501"
    parts = source(store, f"x,{a}\ny,{b}\n".encode())
    args = register(parts, operation, release_approved=True)
    result = args[0].restore(*args[1:3], evaluate(*args, operation))
    exact = oracle(Fraction(a), Fraction(b))
    if operation in {Operation.DIVIDE, Operation.AVERAGE, Operation.PERCENTAGE_CHANGE}:
        exact = round(exact, 12)
    assert Fraction(result.value) == exact
    assert result.unit == unit
    assert a not in repr(result)


@pytest.mark.parametrize(("a", "b", "expected"), [
    ("1", "8", "0.12"), ("3", "8", "0.38"), ("-3", "8", "-0.38"),
    ("-1", "1000", "0.00"), ("1", "3", "0.33"), ("1349999999.99999999999", "10000000000", "0.13"),
])
def test_rounding_and_ambient_decimal_context(store, a, b, expected):
    args = register(source(store, f"x,{a}\ny,{b}\n".encode()), Operation.DIVIDE,
                    release_approved=True, division_scale=2)
    with localcontext() as ambient:
        ambient.prec = 3
        result = args[0].restore(*args[1:3], evaluate(*args, Operation.DIVIDE))
    assert str(result.value) == expected


@pytest.mark.parametrize(("op", "values", "failure"), [
    (Operation.DIVIDE, "x,7.1\ny,-0.0\n", "DIVISION_BY_ZERO"),
    (Operation.PERCENTAGE_CHANGE, "x,-1.2\ny,0\n", "INVALID_BASE"),
])
def test_failure_also_consumes_request(store, op, values, failure):
    compute, scope, ctx, table = register(source(store, values.encode()), op)
    request = compute.issue(scope, ctx, table, op)
    code(failure, compute.execute, scope, ctx, request)
    code("REQUEST_REPLAYED", compute.execute, scope, ctx, request)


@pytest.mark.parametrize("format", ["pdf", "docx", "xlsx", "csv"])
def test_tabular_projection_from_each_parser(store, word_bytes, format):
    if format == "pdf":
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((90, 80), "0.10")
            page.insert_text((90, 140), "0.20")
            blob = pdf.tobytes()
        select = lambda p: p[-1].startswith("block.")
        expected = "0.30"
    elif format == "docx":
        rows = "".join(f"<w:tr><w:tc><w:p><w:r><w:t>{v}</w:t></w:r></w:p></w:tc></w:tr>"
                       for v in ("0.10", "0.20"))
        blob = word_bytes(extra=f"<w:tbl>{rows}</w:tbl>")
        select = lambda p: "item.3" in p and p[-1] == "paragraph"
        expected = "0.30"
    elif format == "xlsx":
        main, sheet = "xl/workbook.xml", "xl/worksheets/sheet1.xml"
        blob = make_package({
            main: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
                  '<sheet name="Amounts" sheetId="1" r:id="rId1"/></sheets></workbook>',
            sheet: f'<worksheet xmlns="{S}"><sheetData>'
                   '<row><c><v>1.00E-1</v></c></row><row><c><v>0.20</v></c></row>'
                   '</sheetData></worksheet>',
            "xl/_rels/workbook.xml.rels": relationships(
                ("rId1", "worksheet", "worksheets/sheet1.xml", ""),
            ),
        }, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml"}, main)
        select = lambda p: p[-1] == "cell.1"
        expected = "0.300"
    else:
        blob = b"a,0.10\nb,0.20\n"
        select = None
        expected = "0.30"
    args = register(source(store, blob, format=format, select=select), Operation.SUM,
                    unit="KZT", release_approved=True)
    result = args[0].restore(*args[1:3], evaluate(*args, Operation.SUM))
    assert str(result.value) == expected
    assert result.unit == "KZT"


@pytest.mark.parametrize("blob", [
    b"x,\n", b"x,0012\n", b"x,NaN\n", b"x,Infinity\n", b'x,"1,23"\n', b"x,12%\n",
    b"x,0.0000000000001\n", b"x,1000000000000000000000000.00\n",
    b"x,1e2\n", b"x, 1.23\n", b"x,contact@example.test\n",
])
def test_invalid_operand_formats(store, blob):
    parts = source(store, blob)
    code("INVALID_OPERANDS", register, parts, Operation.SUM)


def test_reject_masked_profile_visibility_and_other_columns(store, xlsx_bytes):
    parts = source(store, b"x,1.00\n", profile=Profile.STRICT)
    code("POLICY_BLOCKED", register, parts, Operation.SUM)
    parts = source(store, b"1.00,2.00\n", select=lambda p: p[-1].startswith("cell."))
    code("INVALID_OPERANDS", register, parts, Operation.SUM)
    parts = source(store, xlsx_bytes(), format="xlsx",
                   select=lambda p: p == ("workbook", "sheet.1", "row.2", "cell.1"))
    code("INVALID_OPERANDS", register, parts, Operation.SUM)
    parts = source(store, b"a,3.00\n")
    code("OPERATION_BLOCKED", register, parts, Operation.SUBTRACT)
    code("INVALID_OPERANDS", register, (*parts[:-1], ()), Operation.SUM)
    code("RESOURCE_LIMIT", register, (*parts[:-1], parts[-1] * 10_001), Operation.SUM)


def test_authorization_and_no_external_release(store):
    args = register(source(store, b"x,1.20\ny,3.60\n"), Operation.SUM, release_approved=True)
    compute, scope, ctx, table = args
    control, _, _, _ = store
    request = compute.issue(scope, ctx, table, Operation.SUM)
    code("OPERATION_BLOCKED", compute.issue, scope, ctx, table, Operation.COUNT)
    code("POLICY_BLOCKED", compute.execute, scope, ctx, request, channel=Channel.EXTERNAL)
    code("COMPUTATION_INVALID", compute.execute, scope, ctx, replace(request, operation=Operation.COUNT))
    code("COMPUTATION_INVALID", compute.execute, scope, ctx, replace(request, operation="sum"))
    for key in ("tenant_id", "user_id", "session_id"):
        code("AUTH_SCOPE_INVALID", compute.execute, scope, replace(ctx, **{key: "other"}), request)
    other = replace(scope, document_id=str(uuid4()))
    other_ctx = enroll(control, other, RIGHTS)
    code("REFERENCE_INVALID", compute.issue, other, other_ctx, table, Operation.SUM)
    code("COMPUTATION_INVALID", compute.execute, other, other_ctx, request)
    ref = compute.execute(scope, ctx, request)
    assert repr(ref) == "ComputationRef()"
    code("POLICY_BLOCKED", compute.restore, scope, ctx, ref, channel=Channel.EXTERNAL)
    code("REFERENCE_INVALID", compute.issue, scope, ctx, ref, Operation.SUM)
    code("REFERENCE_INVALID", compute.issue, scope, ctx, TableRef(ref.ref_id), Operation.SUM)
    code("REFERENCE_INVALID", compute.restore, scope, ctx, ComputationRef(table.ref_id))
    next_scope = replace(scope, document_version=2)
    enroll(control, next_scope, RIGHTS)
    code("AUTH_SCOPE_INVALID", compute.restore, scope, ctx, ref)


def test_compute_and_local_release_are_distinct(store):
    parts = source(store, b"x,1.23\n", rights=RIGHTS & ~Permission.COMPUTE)
    code("AUTH_SCOPE_INVALID", register, parts, Operation.SUM)
    args = register(source(store, b"x,1.23\n", rights=RIGHTS & ~Permission.RESTORE),
                    Operation.SUM, release_approved=True)
    code("AUTH_SCOPE_INVALID", args[0].restore, *args[1:3], evaluate(*args, Operation.SUM))
    args = register(source(store, b"x,1.23\n"), Operation.SUM)
    code("POLICY_BLOCKED", args[0].restore, *args[1:3], evaluate(*args, Operation.SUM))
    store[0].set_access(args[1], args[2].authz_epoch, RIGHTS)
    code("AUTH_SCOPE_INVALID", args[0].issue, *args[1:], Operation.SUM)
    code("REFERENCE_INVALID", args[0].issue, args[1], context(args[1], 2), args[3], Operation.SUM)


def test_one_commit_for_parallel_replay_and_durable_ledger(store, tmp_path):
    args = register(source(store, b"x,1.23450\n"), Operation.SUM, release_approved=True)
    compute, scope, ctx, table = args
    control, _, data, _ = store
    before = tmp_path / "before.db"
    control.backup_data(before)
    request = compute.issue(scope, ctx, table, Operation.SUM)

    def run(_):
        try:
            return compute.execute(scope, ctx, request)
        except VaultError as error:
            return error.code

    with ThreadPoolExecutor(12) as pool:
        outcomes = list(pool.map(run, range(24)))
    (ref,) = [value for value in outcomes if type(value) is ComputationRef]
    assert outcomes.count("REQUEST_REPLAYED") == 23
    assert compute.restore(scope, ctx, ref).value == Decimal("1.23450")
    assert b"1.23450" not in data.read_bytes()
    assert control.rotate_keys() == 2
    control.verify_data()
    assert compute.restore(scope, ctx, ref).value == Decimal("1.23450")
    code("VAULT_INTEGRITY", control.restore_data_offline, before)


def test_data_rollback_keeps_budget_and_replay_fence(store, tmp_path, monkeypatch):
    current = [int(implementation.time.time())]
    monkeypatch.setattr(implementation.time, "time", lambda: current[0])
    args = register(source(store, b"x,1.23450\n"), Operation.SUM, release_approved=True)
    compute, scope, ctx, table = args
    control = store[0]
    before = tmp_path / "before.db"
    control.backup_data(before)
    request = compute.issue(scope, ctx, table, Operation.SUM)
    ref = compute.execute(scope, ctx, request)
    control.restore_data_offline(before)
    code("REQUEST_REPLAYED", compute.execute, scope, ctx, request)
    code("REFERENCE_INVALID", compute.restore, scope, ctx, ref)
    for _ in range(31):
        evaluate(*args, Operation.SUM)
    sibling = replace(scope, session_id="different")
    sibling_args = register(source(store, b"x,1.23450\n", scope=sibling), Operation.SUM)
    code("RESOURCE_LIMIT", evaluate, *sibling_args, Operation.SUM)
    current[0] += 60
    code("REQUEST_EXPIRED", compute.execute, scope, ctx, request)
    assert type(evaluate(*sibling_args, Operation.SUM)) is ComputationRef


def test_corruption_rollback_and_expiry(store, monkeypatch):
    current = [int(implementation.time.time())]
    monkeypatch.setattr(implementation.time, "time", lambda: current[0])
    parts = source(store, b"x,14.98 KZT\n", classify=True)
    args = register(parts, Operation.SUM, release_approved=True, unit="KZT")
    compute, scope, ctx, table = args
    request = compute.issue(scope, ctx, table, Operation.SUM)
    with monkeypatch.context() as fault:
        def fail(*args):
            raise sqlite3.OperationalError("private details")
        fault.setattr(implementation, "_write_record", fail)
        code("VAULT_UNAVAILABLE", compute.execute, scope, ctx, request)
    ref = compute.execute(scope, ctx, request)
    change_db(store[2], "UPDATE records SET payload=zeroblob(length(payload)) WHERE kind=1")
    code("VAULT_INTEGRITY", compute.restore, scope, ctx, ref)
    code("VAULT_INTEGRITY", store[0].verify_data)


def test_source_binding_and_currency(store):
    parts = source(store, b"x,10.25 KZT\ny,20.35 KZT\n", classify=True)
    compute, scope, ctx, document, projection, paths = parts
    spec = TableSpec(paths, frozenset({Operation.SUM}), unit="KZT", release_approved=True)
    forged = local(scope, b"x,999.1 KZT\ny,20.35 KZT\n")
    code("DOCUMENT_VERSION_CONFLICT", compute.register, scope, ctx, forged, projection, spec)
    code("INVALID_OPERANDS", register, parts, Operation.SUM, unit="USD")
    code("OPERATION_BLOCKED", register, parts, Operation.MULTIPLY, unit="KZT")
    table = compute.register(scope, ctx, document, projection, spec)
    assert compute.register(scope, ctx, document, projection, spec) == table
    ref = evaluate(compute, scope, ctx, table, Operation.SUM)
    assert compute.restore(scope, ctx, ref).value == Decimal("30.60")


def test_real_parser_to_vault_to_secure_computation(store, sandbox):
    control, vault, _, _ = store
    scope = make_scope()
    ctx = enroll(control, scope, RIGHTS)
    ir = ingest_document(b"label,999\na,0.1\nb,0.2\n", "csv", sandbox=sandbox, delimiter=",",
                         first_row_header=True, document_id=UUID(scope.document_id), document_version=1)
    projection = vault.tokenize(scope, ctx, analyze(ir))
    compute = SecureComputation(vault)
    operations = frozenset({Operation.SUM})
    paths = tuple(("table", f"row.{row}", "cell.2") for row in (1, 2, 3))
    code("INVALID_OPERANDS", compute.register, scope, ctx, ir, projection.projection_id,
         TableSpec(paths, operations))
    ref = compute.register(scope, ctx, ir, projection.projection_id, TableSpec(paths[1:], operations,
                                                                             release_approved=True))
    result = compute.restore(scope, ctx, evaluate(compute, scope, ctx, ref, Operation.SUM))
    assert result.value == Decimal("0.3")


def test_result_lifetime_and_stage5_database_migration(store, monkeypatch):
    current = [int(implementation.time.time())]
    monkeypatch.setattr(implementation.time, "time", lambda: current[0])
    parts = source(store, b"x,8.12\n")
    control, vault, data, _ = store
    with sqlite3.connect(data) as db:
        db.executescript("""
            ALTER TABLE records RENAME TO current_records;
            CREATE TABLE records (scope BLOB NOT NULL, space BLOB NOT NULL,
                kind INTEGER NOT NULL CHECK(kind IN (1,2)), id BLOB NOT NULL CHECK(length(id)=16),
                lookup BLOB NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(scope, space, kind, id),
                UNIQUE(scope, space, kind, lookup)) STRICT, WITHOUT ROWID;
            INSERT INTO records SELECT * FROM current_records;
            DROP TABLE current_records;
            PRAGMA user_version=0;
        """)
    args = register(parts, Operation.SUM, release_approved=True)
    assert vault.restore_document(*parts[1:3], parts[4]).elements[-1].text == "8.12"
    control.verify_data()
    with monkeypatch.context() as shorter:
        shorter.setattr(implementation, "_RESULT_TTL", 5)
        ref = evaluate(*args, Operation.SUM)
    current[0] += 5
    code("REFERENCE_EXPIRED", args[0].restore, *args[1:3], ref)
    assert control.purge_expired() == 1
    code("REFERENCE_INVALID", args[0].restore, *args[1:3], ref)
