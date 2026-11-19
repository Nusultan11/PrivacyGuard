"""Core-side projection policy, authorization and durable dispatch reservation."""

import hashlib
import hmac
import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from uuid import uuid4

from . import policies
from ._llm_protocol import MAX_FIELDS, PURPOSE, REQUEST_LIMIT, SUMMARY_QUESTIONS, encode, safe_text
from ._vault_store import VaultError, _mac, _open, _seal
from .computation import Operation
from .document_ir import EXTRACTION_VERSION, Path, ValueKind
from .policies import Action, Channel, PolicyContext, PolicyEngine, Profile
from .segments import Segment
from .tokenization import Text, TokenRef, _valid_id
from .vault import (
    Permission, Scope, TrustedContext, Vault, _authorize, _check_active, _original, _projection, _space,
)

GATE_POLICY_VERSION = "stage7.v1"
RIGHTS = Permission.TOKENIZE | Permission.EGRESS
_REPLY_TEXT_LIMIT = 2048


@dataclass(frozen=True, slots=True)
class GatewayPolicy:
    """Immutable operator decisions. Exact literals are approved for one purpose."""
    public_fields: tuple[tuple[Path, str], ...] = field(default=(), repr=False)
    public_questions: frozenset[str] = field(default=SUMMARY_QUESTIONS, repr=False)
    profile: Profile = Profile.FINANCIAL_ANALYSIS

    def __post_init__(self) -> None:
        if (
            type(self.profile) is not Profile
            or type(self.public_fields) is not tuple or len(self.public_fields) > MAX_FIELDS
            or any(type(item) is not tuple or len(item) != 2
                   or type(item[0]) is not tuple or not item[0]
                   or any(type(part) is not str or not part for part in item[0])
                   or not safe_text(item[1], _REPLY_TEXT_LIMIT) for item in self.public_fields)
            or len(dict(self.public_fields)) != len(self.public_fields)
            or type(self.public_questions) is not frozenset or len(self.public_questions) > MAX_FIELDS
            or any(not safe_text(value, _REPLY_TEXT_LIMIT) for value in self.public_questions)
        ):
            raise VaultError("POLICY_CONFIG_INVALID")

    def fingerprint(self) -> bytes:
        return hashlib.sha256(encode([
            GATE_POLICY_VERSION, policies.POLICY_VERSION, policies.COMPUTATION_POLICY_VERSION,
            EXTRACTION_VERSION, self.profile, sorted(self.public_fields), sorted(self.public_questions),
        ])).digest()


@dataclass(frozen=True, slots=True, repr=False)
class Dispatch:
    job_id: str
    projection_id: str
    question: str
    route: str
    round: int
    operation: str | None


@dataclass(frozen=True, slots=True, repr=False)
class Prepared:
    payload: bytes
    refs: tuple[TokenRef, ...]


@dataclass(frozen=True, slots=True, repr=False)
class Permit:
    nonce: str
    expires: int
    signature: bytes


class SecurityGate:
    def __init__(self, vault: Vault, policy: GatewayPolicy, route: str) -> None:
        if type(policy) is not GatewayPolicy or not re.fullmatch(r"(?:mock:[0-9a-f]{64}|https:[0-9a-f]{64}:[0-9a-f]{64})", route):
            raise VaultError("ROUTE_BLOCKED")
        self._vault = vault
        self._policy = policy
        self._route = route

    @property
    def policy(self) -> GatewayPolicy:
        return self._policy

    def authorize(self, scope: Scope, context: TrustedContext, permission: Permission = RIGHTS) -> None:
        with self._vault._store.transaction() as tx:
            _, _, access = _authorize(tx, scope, context, permission)
            _check_active(access)

    def _safe_literal(self, engine: PolicyEngine, text: str) -> bool:
        decision = engine.evaluate(
            Segment("gateway-literal", text), profile=self._policy.profile,
            context=PolicyContext(channel=Channel.EXTERNAL, access_granted=True, coverage_complete=True,
                                  projection_approved=True, public_field=True),
        )
        return decision.action is Action.ALLOW

    def validate_text(self, text: str) -> None:
        if not safe_text(text, _REPLY_TEXT_LIMIT) or not self._safe_literal(PolicyEngine(), text):
            raise VaultError("AGENT_RESPONSE_INVALID")

    def _build(self, tx, tag, access, dispatch: Dispatch) -> Prepared:
        if (
            type(dispatch) is not Dispatch or dispatch.route != self._route
            or not _valid_id(dispatch.job_id) or type(dispatch.round) is not int
            or dispatch.round not in (1, 2) or (dispatch.round == 2 and dispatch.operation is not None)
            or (dispatch.operation is not None and (
                type(dispatch.operation) is not str or dispatch.operation not in Operation
            ))
            or not safe_text(dispatch.question, _REPLY_TEXT_LIMIT)
        ):
            raise VaultError("DISPATCH_INVALID")
        space = _space(tx, tag, access)
        projection = _projection(tx, tag, space, dispatch.projection_id, max_bytes=16 * 1024 * 1024)
        if (
            projection.policy_version != policies.POLICY_VERSION
            or projection.extraction_version != EXTRACTION_VERSION
            or projection.profile is not self._policy.profile
        ):
            raise VaultError("POLICY_STALE")
        if dispatch.round == 2:
            first = self._read_reservation(tx, tag, dispatch.job_id, 1)
            if first is None or first[:4] != [dispatch.route, GATE_POLICY_VERSION, dispatch.projection_id,
                                              self._policy.fingerprint().hex()] or first[4] is None:
                raise VaultError("TOOL_NOT_ALLOWED")
        if len(projection.elements) > MAX_FIELDS:
            raise VaultError("RESOURCE_LIMIT")
        engine = PolicyEngine()
        question = None
        if (dispatch.question in self._policy.public_questions
                and not any(marker in dispatch.question for marker in ("@", "＠"))
                and self._safe_literal(engine, dispatch.question)):
            question = dispatch.question
        else:
            # Scan the private field too. Unapproved literals never enter the payload.
            decision = engine.evaluate(Segment("question", dispatch.question), profile=self._policy.profile,
                                       context=PolicyContext(channel=Channel.LOCAL, access_granted=True))
            if decision.action is Action.BLOCK:
                raise VaultError("QUESTION_BLOCKED")

        allowed_fields = dict(self._policy.public_fields)
        aliases: dict[TokenRef, int] = {}
        fields = []
        private_values = set()
        public_values = set() if question is None else {question}
        for element in projection.elements:
            fragments = element.fragments
            expected = allowed_fields.get(element.locator.path)
            if (
                expected is not None and element.value_kind is ValueKind.TEXT and not element.locator.hidden
                and fragments == (Text(expected),)
                and not any(char in "@＠" or unicodedata.category(char).startswith("N") for char in expected)
                and self._safe_literal(engine, expected)
            ):
                public_values.add(expected)
                fields.append([{"text": expected}])
                continue
            for fragment in fragments:
                if type(fragment) is Text and fragment.text.strip():
                    private_values.add(fragment.text.strip())
                elif type(fragment) is TokenRef:
                    private_values.add(_original(tx, tag, space, fragment))
            if (
                len(fragments) == 1 and type(fragments[0]) is TokenRef
                and element.value_kind is ValueKind.TEXT and not element.locator.hidden
                and fragments[0].category not in {"COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS"}
            ):
                ref = fragments[0]
                alias = aliases.setdefault(ref, len(aliases) + 1)
                fields.append([{"ref": alias}])
            else:
                fields.append([{"mask": True}])

        # Reject literal overlap with hidden values even if the literal was approved.
        if any(value.casefold() in public.casefold() for value in private_values for public in public_values):
            raise VaultError("PROJECTION_CONFLICT")
        payload = encode({
            "purpose": PURPOSE, "round": dispatch.round, "question": question, "document": fields,
            "tool": dispatch.operation, "tool_receipt": "accepted" if dispatch.round == 2 else None,
        })
        if len(payload) > REQUEST_LIMIT:
            raise VaultError("RESOURCE_LIMIT")
        return Prepared(payload, tuple(aliases))

    def _binding(self, tx, tag, access, dispatch: Dispatch, payload: bytes) -> bytes:
        return _mac(
            tx.index, b"llm-dispatch-v1", _space(tx, tag, access), self._policy.fingerprint(),
            encode([dispatch.job_id, dispatch.projection_id, dispatch.route, PURPOSE, dispatch.round]),
            payload,
        )

    def issue(self, scope: Scope, context: TrustedContext, dispatch: Dispatch) -> tuple[Prepared, Permit]:
        with self._vault._store.transaction() as tx:
            permission = RIGHTS
            if type(dispatch) is Dispatch and (dispatch.operation is not None or dispatch.round == 2):
                permission |= Permission.COMPUTE
            tag, _, access = _authorize(tx, scope, context, permission)
            prepared = self._build(tx, tag, access, dispatch)
            binding = self._binding(tx, tag, access, dispatch, prepared.payload)
            nonce = uuid4().hex
            expires = min(time.time_ns() + 15_000_000_000, access.expires_at * 1_000_000_000)
            signature = _mac(tx.index, b"llm-permit-v1", binding, encode([nonce, expires]))
            _check_active(access)
        return prepared, Permit(nonce, expires, signature)

    def consume(self, scope: Scope, context: TrustedContext, dispatch: Dispatch, payload: bytes,
                permit: Permit, *, checkpoint=None) -> None:
        if (
            type(payload) is not bytes or len(payload) > REQUEST_LIMIT or type(permit) is not Permit
            or not _valid_id(permit.nonce) or type(permit.expires) is not int
            or type(permit.signature) is not bytes
        ):
            raise VaultError("PERMIT_INVALID")
        with self._vault._store.transaction() as tx:
            permission = RIGHTS
            if type(dispatch) is Dispatch and (dispatch.operation is not None or dispatch.round == 2):
                permission |= Permission.COMPUTE
            tag, _, access = _authorize(tx, scope, context, permission)
            if time.time_ns() >= permit.expires:
                raise VaultError("PERMIT_EXPIRED")
            canonical = self._build(tx, tag, access, dispatch)
            binding = self._binding(tx, tag, access, dispatch, payload)
            signature = _mac(tx.index, b"llm-permit-v1", binding, encode([permit.nonce, permit.expires]))
            if not hmac.compare_digest(canonical.payload, payload) or not hmac.compare_digest(signature, permit.signature):
                raise VaultError("PERMIT_INVALID")
            if checkpoint is not None:
                checkpoint(tx, tag, access)
            self._audit_table(tx)
            slot = self._slot(tx, tag, dispatch.job_id, dispatch.round)
            state = _seal(tx.authority, tx.auth_aad("llm-dispatch", slot), encode([
                dispatch.route, GATE_POLICY_VERSION, dispatch.projection_id, self._policy.fingerprint().hex(),
                dispatch.operation, time.time_ns(), binding.hex(),
            ]))
            cursor = tx.db.execute("INSERT OR IGNORE INTO main.llm_dispatch VALUES (?,?)", (slot, state))
            if cursor.rowcount != 1:
                raise VaultError("DISPATCH_REPLAYED")
            if time.time_ns() >= permit.expires:
                raise VaultError("PERMIT_EXPIRED")
            _check_active(access)

    @staticmethod
    def _audit_table(tx) -> None:
        tx.db.execute("""CREATE TABLE IF NOT EXISTS main.llm_dispatch (
                      slot BLOB PRIMARY KEY, state BLOB NOT NULL
                      ) STRICT, WITHOUT ROWID""")

    @staticmethod
    def _slot(tx, tag: bytes, job_id: str, round_number: int) -> bytes:
        return _mac(tx.index, b"llm-slot-v1", tag, encode([job_id, round_number]))

    def _read_reservation(self, tx, tag, job_id: str, round_number: int) -> list | None:
        self._audit_table(tx)
        slot = self._slot(tx, tag, job_id, round_number)
        row = tx.db.execute("SELECT state FROM main.llm_dispatch WHERE slot=?", (slot,)).fetchone()
        if row is None:
            return None
        state = json.loads(_open(tx.authority, tx.auth_aad("llm-dispatch", slot), row[0]))
        if type(state) is not list or len(state) != 7:
            raise VaultError("VAULT_INTEGRITY")
        return state

    def verify_reservation(self, scope: Scope, context: TrustedContext,
                           job_id: str, round_number: int) -> bool:
        """Authenticate a durable dispatch record. A reservation does not prove delivery."""
        with self._vault._store.transaction() as tx:
            tag, _, _ = _authorize(tx, scope, context, RIGHTS)
            return self._read_reservation(tx, tag, job_id, round_number) is not None
