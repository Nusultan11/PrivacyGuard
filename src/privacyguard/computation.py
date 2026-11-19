"""Bounded local computation over registered Vault projections."""

import hmac
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from decimal import Context, Decimal, localcontext
from enum import StrEnum

from ._vault_store import (
    _Transaction, _enable_computation, _mac, _open, _pack, _read_record, _record_aad, _seal, _unpack, _write_record,
)
from .document_ir import DocumentFormat, DocumentIR, Path, ValueKind
from .policies import Action, Channel, COMPUTATION_POLICY_VERSION, PolicyEngine
from .tokenization import SanitizedDocument, SanitizedElement, Text, TokenRef, _valid_id
from .vault import (
    Permission, Scope, TrustedContext, Vault, VaultError, _authorize, _bind_source, _check_active,
    _COMPUTE_GROUP, _COMPUTE_RESULT, _original, _projection, _space,
)

_MAX_ROWS = 10_000
_MAX_GROUPS = 64
_MAX_RESULTS = 192
_MAX_PROJECTION_BYTES = 16 * 1024 * 1024
_MAX_INPUT_LEXEME = 48
_MAX_RESULT_LEXEME = 80
_REQUEST_TTL = 60
_RESULT_TTL = 300
_WINDOW = 60
_MAX_REQUESTS = 32
_TEXT_NUMBER = re.compile(r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
_NATIVE_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,2})?")
_UNIT = re.compile(r"(?:scalar|[A-Z]{3})")
_COORDINATE = re.compile(r"(?:row|cell|page|block|sheet|part|item)\.[1-9][0-9]{0,8}")
_PATH_PART = re.compile(r"[a-z_]{1,28}(?:\.[1-9][0-9]{0,8})?")


class Operation(StrEnum):
    ADD = "add"
    SUBTRACT = "subtract"
    MULTIPLY = "multiply"
    DIVIDE = "divide"
    PERCENTAGE_CHANGE = "percentage_change"
    SUM = "sum"
    AVERAGE = "average"
    MIN = "min"
    MAX = "max"
    COUNT = "count"


_BINARY = frozenset({Operation.ADD, Operation.SUBTRACT, Operation.MULTIPLY, Operation.DIVIDE,
                     Operation.PERCENTAGE_CHANGE})


@dataclass(frozen=True, slots=True)
class ComputationRef:
    ref_id: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class TableRef:
    ref_id: str = field(repr=False)


@dataclass(frozen=True, slots=True, repr=False)
class ComputationRequest:
    request_id: str
    table: TableRef
    operation: Operation
    issued_at: int
    permit: bytes


@dataclass(frozen=True, slots=True)
class TableSpec:
    """Core-owned schema for one column of compatible quantities, in explicit row order."""

    paths: tuple[Path, ...] = field(repr=False)
    operations: frozenset[Operation]
    unit: str = "scalar"
    division_scale: int = 12
    release_approved: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class LocalResult:
    value: Decimal
    unit: str


@dataclass(frozen=True, slots=True, repr=False)
class _Group:
    projection: str
    indices: tuple[int, ...]
    operations: frozenset[Operation]
    unit: str
    scale: int
    release: bool

    def wire(self) -> list:
        return [COMPUTATION_POLICY_VERSION, self.projection, self.indices, sorted(self.operations),
                self.unit, self.scale, self.release]


def _valid_table(table: object) -> bool:
    return type(table) is TableRef and _valid_id(table.ref_id)


def _validate_spec(spec: TableSpec) -> None:
    if (type(spec) is not TableSpec or type(spec.paths) is not tuple
            or type(spec.operations) is not frozenset or not 1 <= len(spec.operations) <= len(Operation)
            or any(type(op) is not Operation for op in spec.operations)
            or type(spec.unit) is not str or len(spec.unit) > 6 or not _UNIT.fullmatch(spec.unit)
            or type(spec.division_scale) is not int or not 0 <= spec.division_scale <= 12
            or type(spec.release_approved) is not bool):
        raise VaultError("COMPUTATION_INVALID")
    if len(spec.paths) > _MAX_ROWS:
        raise VaultError("RESOURCE_LIMIT")
    if (not spec.paths or any(type(path) is not tuple or not 1 <= len(path) <= 12
                              or any(type(part) is not str or len(part) > 38 or not _PATH_PART.fullmatch(part)
                                     for part in path)
                              for path in spec.paths)
            or len(set(spec.paths)) != len(spec.paths)):
        raise VaultError("INVALID_OPERANDS")
    if ((spec.operations & _BINARY and len(spec.paths) != 2)
            or (Operation.MULTIPLY in spec.operations and spec.unit != "scalar")):
        raise VaultError("OPERATION_BLOCKED")


def _coordinate(part: str, role: str) -> bool:
    return part.startswith(role + ".") and _COORDINATE.fullmatch(part) is not None


def _column(document: DocumentIR, items: tuple[SanitizedElement, ...]) -> None:
    """Check physical cells. Semantic units and column membership come from the trusted schema."""
    inventory = {item.path: item.kind for item in document.coverage.inventory}
    docx_values = Counter(
        item.locator.path[:-2] for item in document.elements
        if item.locator.path[-1] in ("paragraph", "heading")
    ) if document.format is DocumentFormat.DOCX else {}
    column = None
    boxes = []
    for item in items:
        locator, kind = item.locator, item.value_kind
        path = locator.path
        if locator.hidden:
            raise VaultError("INVALID_OPERANDS")
        match document.format, path:
            case DocumentFormat.CSV, ("table", row, cell) if kind is ValueKind.TEXT:
                key = ("table", cell)
            case DocumentFormat.XLSX, ("workbook", sheet, row, cell) if kind is ValueKind.NUMBER:
                if not _coordinate(sheet, "sheet") or (*path, "style") in inventory:
                    raise VaultError("INVALID_OPERANDS")
                key = ("workbook", sheet, cell)
            case DocumentFormat.DOCX, (part, "body", table, "table", row, cell, paragraph, "paragraph") \
                    if kind is ValueKind.TEXT:
                if (not _coordinate(part, "part") or not _coordinate(table, "item")
                        or not _coordinate(paragraph, "item") or docx_values[path[:-2]] != 1
                        or inventory.get(path[:-4]) != "table" or inventory.get(path[:-2]) != "cell"):
                    raise VaultError("INVALID_OPERANDS")
                key = (*path[:-4], cell)
            case DocumentFormat.PDF, (page, block) if kind is ValueKind.TEXT:
                if (not _coordinate(page, "page") or not _coordinate(block, "block")
                        or locator.bbox is None or len(locator.fragments) != 1):
                    raise VaultError("INVALID_OPERANDS")
                boxes.append(locator.bbox)
                key = ("document", page)
                row = cell = None
            case _:
                raise VaultError("INVALID_OPERANDS")
        if row is not None and (not _coordinate(row, "row") or not _coordinate(cell, "cell")
                                or inventory.get(path[:-3] if document.format is DocumentFormat.DOCX
                                                 else path[:-1]) != "row"):
            raise VaultError("INVALID_OPERANDS")
        if column is not None and column != key:
            raise VaultError("INVALID_OPERANDS")
        column = key
    if boxes:
        boxes.sort(key=lambda box: box[1])
        if (any(left[3] > right[1] for left, right in zip(boxes, boxes[1:]))
                or min(max(box[i] for box in boxes) - min(box[i] for box in boxes) for i in (0, 2)) > 2):
            raise VaultError("INVALID_OPERANDS")


def _select(projection: SanitizedDocument, indices: tuple[int, ...]) -> tuple[SanitizedElement, ...]:
    if any(index >= len(projection.elements) for index in indices):
        raise VaultError("VAULT_INTEGRITY")
    return tuple(projection.elements[index] for index in indices)


def _read_projection(tx: _Transaction, tag: bytes, space: bytes, projection: str) -> SanitizedDocument:
    result = _projection(tx, tag, space, projection, max_bytes=_MAX_PROJECTION_BYTES)
    if PolicyEngine.computation_action(result.profile, Channel.LOCAL, restore=False,
                                       release_approved=False) is Action.BLOCK:
        raise VaultError("POLICY_BLOCKED")
    return result


def _read_operand(tx: _Transaction, tag: bytes, space: bytes,
                  item: SanitizedElement, unit: str) -> Decimal:
    match item.fragments:
        case (Text(text),):
            pass
        case (TokenRef(category="COMMERCIAL_AMOUNT") as ref,) if ref.value_kind is item.value_kind:
            text = _original(tx, tag, space, ref)
            suffix = " " + unit
            if unit != "scalar" and text.endswith(suffix):
                text = text[:-len(suffix)]
        case _:
            raise VaultError("INVALID_OPERANDS")
    pattern = _NATIVE_NUMBER if item.value_kind is ValueKind.NUMBER else _TEXT_NUMBER
    if len(text) > _MAX_INPUT_LEXEME or not pattern.fullmatch(text):
        raise VaultError("INVALID_OPERANDS")
    value = Decimal(text)
    digits = value.as_tuple()
    if (len(digits.digits) > 36 or not -12 <= digits.exponent <= 24
            or not -12 <= value.adjusted() < 24):
        raise VaultError("INVALID_OPERANDS")
    return value


def _decode_group(payload: bytes) -> _Group:
    version, projection, indices, operations, unit, scale, release = _unpack(payload)
    if version != COMPUTATION_POLICY_VERSION:
        raise VaultError("POLICY_BLOCKED")
    if (not _valid_id(projection) or type(indices) is not list or not 1 <= len(indices) <= _MAX_ROWS
            or any(type(index) is not int or index < 0 for index in indices)
            or len(set(indices)) != len(indices) or type(operations) is not list
            or not 1 <= len(operations) <= len(Operation)
            or type(unit) is not str or not _UNIT.fullmatch(unit)
            or type(scale) is not int or not 0 <= scale <= 12 or type(release) is not bool):
        raise VaultError("VAULT_INTEGRITY")
    allowed = frozenset(map(Operation, operations))
    if ((allowed & _BINARY and len(indices) != 2) or (Operation.MULTIPLY in allowed and unit != "scalar")
            or len(allowed) != len(operations)):
        raise VaultError("VAULT_INTEGRITY")
    return _Group(projection, tuple(indices), allowed, unit, scale, release)


def _group(tx: _Transaction, tag: bytes, space: bytes, table: TableRef) -> _Group:
    if not _valid_table(table):
        raise VaultError("REFERENCE_INVALID")
    row = _read_record(tx, tag, space, _COMPUTE_GROUP, ref=bytes.fromhex(table.ref_id))
    if row is None:
        raise VaultError("REFERENCE_INVALID")
    return _decode_group(row[1])


def _values(tx: _Transaction, tag: bytes, space: bytes, group: _Group,
            projection: SanitizedDocument) -> tuple[Decimal, ...]:
    return tuple(_read_operand(tx, tag, space, item, group.unit)
                 for item in _select(projection, group.indices))


def _rounded_ratio(numerator: Decimal, denominator: Decimal, scale: int) -> Decimal:
    """Round once from the exact rational quotient, including exact half-even ties."""
    if not denominator:
        raise VaultError("DIVISION_BY_ZERO")
    a, b = numerator.as_integer_ratio()
    c, d = denominator.as_integer_ratio()
    dividend, divisor = a * d * 10**scale, b * c
    whole, rest = divmod(abs(dividend), abs(divisor))
    twice = 2 * rest
    whole += twice > abs(divisor) or (twice == abs(divisor) and whole % 2 == 1)
    if (dividend < 0) != (divisor < 0):
        whole = -whole
    return Decimal(whole).scaleb(-scale)


def _calculate(op: Operation, values: tuple[Decimal, ...], group: _Group) -> LocalResult:
    unit = group.unit
    with localcontext(Context(prec=128)):
        match op:
            case Operation.ADD | Operation.SUM:
                value = sum(values, Decimal(0))
            case Operation.SUBTRACT:
                value = values[0] - values[1]
            case Operation.MULTIPLY:
                value = values[0] * values[1]
            case Operation.DIVIDE:
                value, unit = _rounded_ratio(*values, group.scale), "scalar"
            case Operation.PERCENTAGE_CHANGE:
                old, new = values
                if old <= 0:
                    raise VaultError("INVALID_BASE")
                value, unit = _rounded_ratio((new - old) * 100, old, group.scale), "percent"
            case Operation.AVERAGE:
                value = _rounded_ratio(sum(values, Decimal(0)), Decimal(len(values)), group.scale)
            case Operation.MIN:
                value = min(values)
            case Operation.MAX:
                value = max(values)
            case Operation.COUNT:
                value, unit = Decimal(len(values)), "scalar"
        return LocalResult(value.copy_abs() if value.is_zero() else value, unit)


def _permit(tx: _Transaction, space: bytes, request_id: str, table: TableRef, op: Operation, issued: int) -> bytes:
    return _mac(tx.index, b"computation-request", space,
                _pack([COMPUTATION_POLICY_VERSION, request_id, table.ref_id, op, issued]))


def _check_request_time(issued: int, now: int) -> None:
    if not issued <= now < issued + _REQUEST_TTL:
        raise VaultError("REQUEST_EXPIRED")


def _reserve(tx: _Transaction, scope: Scope, request: ComputationRequest, now: int) -> None:
    # Keep the replay fence in the live authority DB, which data-only restore never replaces.
    tx.db.execute("CREATE TABLE IF NOT EXISTS main.compute_budget "
                  "(actor BLOB PRIMARY KEY, state BLOB NOT NULL) STRICT, WITHOUT ROWID")
    actor = _mac(tx.index, b"computation-actor", _pack([scope.tenant_id, scope.owner_user_id]))
    aad = tx.auth_aad("computation-budget", actor)
    row = tx.db.execute("SELECT state FROM main.compute_budget WHERE actor=?", (actor,)).fetchone()
    entries = [] if row is None else _unpack(_open(tx.authority, aad, row[0]))
    if (type(entries) is not list or len(entries) > _MAX_REQUESTS
            or any(type(entry) is not list or len(entry) != 2 or not _valid_id(entry[0])
                   or type(entry[1]) is not int or entry[1] > now for entry in entries)):
        raise VaultError("VAULT_INTEGRITY")
    active = [(nonce, used) for nonce, used in entries if now - used < _WINDOW]
    if any(nonce == request.request_id for nonce, _ in active):
        raise VaultError("REQUEST_REPLAYED")
    if len(active) >= _MAX_REQUESTS:
        raise VaultError("RESOURCE_LIMIT")
    active.append((request.request_id, now))
    tx.db.execute("INSERT INTO main.compute_budget VALUES (?,?) ON CONFLICT(actor) "
                  "DO UPDATE SET state=excluded.state", (actor, _seal(tx.authority, aad, _pack(active))))


def _decode_result(payload: bytes) -> tuple[TableRef, int, LocalResult]:
    version, table_id, expiry, text, unit = _unpack(payload)
    if version != COMPUTATION_POLICY_VERSION:
        raise VaultError("POLICY_BLOCKED")
    if (not _valid_id(table_id) or type(expiry) is not int or expiry <= 0 or type(text) is not str
            or len(text) > _MAX_RESULT_LEXEME or not _TEXT_NUMBER.fullmatch(text)
            or type(unit) is not str or (unit != "percent" and not _UNIT.fullmatch(unit))):
        raise VaultError("VAULT_INTEGRITY")
    return TableRef(table_id), expiry, LocalResult(Decimal(text), unit)


def _verify_record(tx: _Transaction, tag: bytes, space: bytes, kind: int, clear: bytes) -> None:
    if kind == _COMPUTE_RESULT:
        # The independent scan also validates each group and its operand records.
        _group(tx, tag, space, _decode_result(clear)[0])
        return
    group = _decode_group(clear)
    projection = _read_projection(tx, tag, space, group.projection)
    _values(tx, tag, space, group, projection)


def _purge_results(tx: _Transaction, tag: bytes, space: bytes, now: float) -> int:
    rows = tx.db.execute("SELECT id, lookup, payload FROM data.records "
                         "WHERE scope=? AND space=? AND kind=?", (tag, space, _COMPUTE_RESULT))
    # Materialize the cursor before mutating its index.
    expired = []
    for ref, lookup, payload in rows:
        aad = _record_aad(tx, tag, space, _COMPUTE_RESULT, ref, lookup)
        _, expiry, _ = _decode_result(_open(tx.encryption, aad, payload))
        if expiry <= now:
            expired.append((tag, space, _COMPUTE_RESULT, ref))
    return tx.db.executemany("DELETE FROM data.records WHERE scope=? AND space=? AND kind=? AND id=?",
                             expired).rowcount


class SecureComputation:
    """Local Core API. Scope, identity, registration and permit issuance are Core-owned."""

    def __init__(self, vault: Vault) -> None:
        self._store = vault._store

    def register(self, scope: Scope, context: TrustedContext, document: DocumentIR,
                 projection_id: str, spec: TableSpec) -> TableRef:
        """Register fixed operands by provenance against a persisted local projection."""
        _validate_spec(spec)
        with self._store.transaction() as tx:
            tag, doc, access = _authorize(tx, scope, context, Permission.TOKENIZE | Permission.COMPUTE)
            space = _space(tx, tag, access)
            projection = _read_projection(tx, tag, space, projection_id)
            if (type(document) is not DocumentIR or not document.complete or document.format is not projection.format
                    or (document.document_id, document.document_version)
                    != (scope.document_id, scope.document_version)):
                raise VaultError("POLICY_BLOCKED")
            _bind_source(tx, doc, document)
            positions = {item.locator.path: i for i, item in enumerate(projection.elements)}
            if any(path not in positions for path in spec.paths):
                raise VaultError("REFERENCE_INVALID")
            indices = tuple(positions[path] for path in spec.paths)
            _column(document, _select(projection, indices))
            group = _Group(projection_id, indices, spec.operations, spec.unit, spec.division_scale,
                           spec.release_approved)
            _values(tx, tag, space, group, projection)
            _enable_computation(tx)
            packed = _pack(group.wire())
            lookup = _mac(tx.index, b"computation-group", space, packed)
            existing = _read_record(tx, tag, space, _COMPUTE_GROUP, lookup=lookup)
            if existing is None:
                count, = tx.db.execute("SELECT count(*) FROM data.records WHERE scope=? AND space=? AND kind=?",
                                       (tag, space, _COMPUTE_GROUP)).fetchone()
                if count >= _MAX_GROUPS:
                    raise VaultError("RESOURCE_LIMIT")
                ref = os.urandom(16)
                _write_record(tx, tag, space, _COMPUTE_GROUP, ref, lookup, packed)
            else:
                ref, saved = existing
                if not hmac.compare_digest(saved, packed):
                    raise VaultError("VAULT_INTEGRITY")
            _check_active(access)
        return TableRef(ref.hex())

    def issue(self, scope: Scope, context: TrustedContext, table: TableRef,
              operation: Operation) -> ComputationRequest:
        """Issue an expiring, one-use permit bound to the exact registered plan."""
        if type(operation) is not Operation:
            raise VaultError("COMPUTATION_INVALID")
        with self._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, Permission.COMPUTE)
            space = _space(tx, tag, access)
            group = _group(tx, tag, space, table)
            if operation not in group.operations:
                raise VaultError("OPERATION_BLOCKED")
            nonce, issued = os.urandom(16).hex(), int(time.time())
            request = ComputationRequest(nonce, table, operation, issued,
                                         _permit(tx, space, nonce, table, operation, issued))
            _check_active(access)
        return request

    def execute(self, scope: Scope, context: TrustedContext, request: ComputationRequest,
                *, channel: Channel = Channel.LOCAL) -> ComputationRef:
        """Compute inside Vault's transaction and release an opaque local result reference."""
        if channel is not Channel.LOCAL:
            raise VaultError("POLICY_BLOCKED")
        if (type(request) is not ComputationRequest or not _valid_id(request.request_id)
                or not _valid_table(request.table) or type(request.operation) is not Operation
                or type(request.issued_at) is not int or not 0 < request.issued_at < 2**63
                or type(request.permit) is not bytes or len(request.permit) != 32):
            raise VaultError("COMPUTATION_INVALID")
        failure = None
        with self._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, Permission.COMPUTE)
            space = _space(tx, tag, access)
            expected = _permit(tx, space, request.request_id, request.table, request.operation, request.issued_at)
            if not hmac.compare_digest(request.permit, expected):
                raise VaultError("COMPUTATION_INVALID")
            now = int(time.time())
            _check_request_time(request.issued_at, now)
            group = _group(tx, tag, space, request.table)
            if request.operation not in group.operations:
                raise VaultError("OPERATION_BLOCKED")
            _reserve(tx, scope, request, now)
            projection = _read_projection(tx, tag, space, group.projection)
            values = _values(tx, tag, space, group, projection)
            try:
                result = _calculate(request.operation, values, group)
            except VaultError as error:
                # Deterministic arithmetic failures spend the same one-use budget as success.
                failure = error.code
            else:
                text = format(result.value, "f")
                if len(text) > _MAX_RESULT_LEXEME:
                    raise VaultError("RESOURCE_LIMIT")
                count, = tx.db.execute("SELECT count(*) FROM data.records WHERE scope=? AND space=? AND kind=?",
                                       (tag, space, _COMPUTE_RESULT)).fetchone()
                if count >= _MAX_RESULTS and not _purge_results(tx, tag, space, now):
                    raise VaultError("RESOURCE_LIMIT")
                expiry = min(access.expires_at, now + _RESULT_TTL)
                ref = os.urandom(16)
                lookup = _mac(tx.index, b"computation-result", space, ref)
                _write_record(tx, tag, space, _COMPUTE_RESULT, ref, lookup,
                              _pack([COMPUTATION_POLICY_VERSION, request.table.ref_id, expiry, text, result.unit]))
            _check_request_time(request.issued_at, int(time.time()))
            _check_active(access)
        if failure is not None:
            raise VaultError(failure)
        return ComputationRef(ref.hex())

    def restore(self, scope: Scope, context: TrustedContext, ref: ComputationRef,
                *, channel: Channel = Channel.LOCAL) -> LocalResult:
        """Release the exact result to the approved local owner after checking its lineage."""
        if channel is not Channel.LOCAL:
            raise VaultError("POLICY_BLOCKED")
        if type(ref) is not ComputationRef or not _valid_id(ref.ref_id):
            raise VaultError("REFERENCE_INVALID")
        with self._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, Permission.COMPUTE | Permission.RESTORE)
            space = _space(tx, tag, access)
            row = _read_record(tx, tag, space, _COMPUTE_RESULT, ref=bytes.fromhex(ref.ref_id))
            if row is None:
                raise VaultError("REFERENCE_INVALID")
            table, expiry, result = _decode_result(row[1])
            if time.time() >= expiry:
                raise VaultError("REFERENCE_EXPIRED")
            group = _group(tx, tag, space, table)
            projection = _read_projection(tx, tag, space, group.projection)
            if PolicyEngine.computation_action(projection.profile, channel, restore=True,
                                               release_approved=group.release) is Action.BLOCK:
                raise VaultError("POLICY_BLOCKED")
            _values(tx, tag, space, group, projection)
            if time.time() >= expiry:
                raise VaultError("REFERENCE_EXPIRED")
            _check_active(access)
        return result
