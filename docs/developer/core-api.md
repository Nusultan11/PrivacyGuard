# PrivacyGuard Lower-Level Library

[Developer guide](api.md) · [Architecture](../ARCHITECTURE.md) · [Security model](../security-model.md) · [Policy](../policies.md)

Type: reference. This document describes the lower-level modules that `Workspace` is built on and the operator console. Load these classes only in the trusted process ([`SR-16`](../security-model.md#sr-16-scoped-authorization)). Resource limits are listed in [ARCHITECTURE.md §7](../ARCHITECTURE.md#7-resource-limits). Verification status is in [STATE.md](../STATE.md).

## Ingestion

| Function | Contract |
| --- | --- |
| `ingest_document(blob, format, *, sandbox, document_id=None, document_version=1, encoding=None, delimiter=None, first_row_header=False)` | Extracts one document in a verified worker and returns `DocumentIR`. `encoding` applies to CSV and TXT, `delimiter` to CSV, `first_row_header` to CSV and XLSX. Fatal errors raise `IngestionError` with an `Issue` code |
| `analyze_document(document, *, access_granted, profile, language="mixed", trusted_fields=None, category_rules=(), required_categories=frozenset(), required_rules=frozenset(), checkpoint=None)` | Applies the policy to every element in the local channel. `trusted_fields` maps structural paths to `DetectionContext` from an approved schema. Incomplete coverage returns `BLOCK` with `COVERAGE_INCOMPLETE` and keeps per-element decisions. `external_action` is always `BLOCK` |
| `apply_review(analysis, *, keep, added, partial=False)` | Applies review decisions ([`PR-08`](../policies.md#pr-08-human-review)) |
| `write_document(blob, format, edits, *, sandbox, encoding=None, delimiter=None, first_row_header=False)` | Writes replacement spans into a copy in a worker. The result is untrusted until the caller extracts it again and compares every element ([`SR-04`](../security-model.md#sr-04-output-verification)) |

DocumentIR rules:

- Text positions are half-open Unicode code-point ranges. `Locator.fragments` holds `(ordinal, start, end)` triples for Word runs, PDF lines, and Excel rich-text runs. A CSV `source_range` is a range in the decoded text after BOM removal and includes outer quotes.
- The trusted process assigns segment IDs from the document UUID, version, and ordinal. A new source file or extraction profile requires a new document version.
- The required inventory is compared with processed and unsupported entries by unique structural path. `OMITTED_BY_DESIGN` is reserved and not used. A result with unsupported elements has `complete == False`.
- A missing XLSX cell differs from an explicitly empty one. An OOXML number keeps its exact lexeme, including sign and trailing zeros; `DocumentElement.decimal` is built from that lexeme.

## Vault

```python
from privacyguard.vault import Permission, Scope, TrustedContext, Vault, VaultAuthority
from privacyguard.vault_keys import WindowsKeyStore

keys = WindowsKeyStore(vault_dir / "keys")
authority = VaultAuthority(vault_dir / "authority.db", vault_dir / "data.db", keys)
authority.initialize()                                   # Once per Vault.
scope = Scope("tenant", "user", "session", document.document_id, document.document_version)
epoch = authority.enroll(scope, Permission.TOKENIZE | Permission.RESTORE, expires_at=unix_expiry)
context = TrustedContext("tenant", "user", "session", epoch)
vault = Vault(vault_dir / "authority.db", vault_dir / "data.db", keys)
projection = vault.tokenize(scope, context, analysis)    # analysis from analyze_document or apply_review
restored = vault.restore_document(scope, context, projection.projection_id)
```

| Operation | Contract |
| --- | --- |
| `VaultAuthority.enroll(scope, permissions, expires_at=…)` | Registers a scope with independent rights `TOKENIZE`, `RESTORE`, `COMPUTE`, `EGRESS` and an expiry in Unix seconds. Returns the authorization epoch |
| `VaultAuthority.set_access(scope, expected_epoch, permissions)` | Changes rights and issues a new epoch with a fresh random namespace. `Permission.NONE` revokes access |
| `VaultAuthority.delete(scope, expected_epoch)` | Writes a permanent tombstone separate from the mapping rows |
| `VaultAuthority.purge_expired()` | Removes unreachable ciphertext and records expired scopes. Run at start after verification, after deletion, revocation, or version change, and periodically |
| `VaultAuthority.rotate_keys()` | Provisions a new key version, re-encrypts and verifies all records, and switches both databases atomically |
| `VaultAuthority.backup_data(destination)` / `restore_data_offline(snapshot)` / `verify_data()` | Verified encrypted snapshot of the data database only. Restoring requires all Core instances stopped, the live authority database, and the active key; then run `verify_data()` and `purge_expired()`. A snapshot with an old key version is rejected |
| `Vault.tokenize(scope, context, analysis)` | Requires `TOKENIZE`, complete coverage, and a verified analysis. `BLOCK` cancels the whole operation. Repeating the same plan returns the stored projection |
| `Vault.restore_document(scope, context, projection_id)` | Requires `RESTORE`; returns the local document. `Mask` renders as `[MASK]` |
| `Vault.restore_fragments(scope, context, projection_id, fragments)` | Selects, repeats, or reorders references of one stored projection. `Text` stays literal. All references are checked before one result is returned |

Storage and cryptography:

- Two SQLite files on one volume (`authority.db`, `data.db`) joined with `ATTACH`; rollback journal `DELETE`, `synchronous=EXTRA`, `secure_delete=ON`, temporary tables in memory. WAL is not supported.
- Values, ACLs, expiry, key versions, and record metadata are encrypted with AES-256-GCM. Each encryption derives the key and nonce from a fresh 256-bit salt by HMAC. The AAD binds the envelope to the Vault instance, domain, schema version, scope, record kind, identifier, and index.
- Repeated values are found by an HMAC index over scope, category, value kind, and exact UTF-8 bytes, and compared with the decrypted value before reuse. `ref_id` is a random 128-bit identifier.
- Volume, record counts, and equality of index values within a namespace are visible to someone who can read the files.
- `WindowsKeyStore` protects each key with the user's DPAPI and binds the envelope to the Vault ID and version. A Linux deployment needs its own `KeyStore` adapter.
- `VaultError.code` is a stable category; SQLite and key-store exception text is never passed on. Secret values are excluded from `repr`.

## Secure computation

```python
from privacyguard.computation import Operation, SecureComputation, TableSpec

compute = SecureComputation(vault)
spec = TableSpec(
    paths=(("table", "row.2", "cell.2"), ("table", "row.3", "cell.2")),
    operations=frozenset({Operation.SUM}),
    unit="KZT",
    division_scale=2,
    release_approved=True,
)
table = compute.register(scope, context, document, projection.projection_id, spec)
request = compute.issue(scope, context, table, Operation.SUM)
result_ref = compute.execute(scope, context, request)
local_result = compute.restore(scope, context, result_ref)   # LocalResult(Decimal value, unit)
```

| Step | Rights and checks |
| --- | --- |
| `register` | `TOKENIZE \| COMPUTE`. Complete coverage, document version binding, existing encrypted projection, coordinates, and every operand. Idempotent within an epoch |
| `issue`, `execute` | `COMPUTE`. A one-time permit binds the ID, table, operation, issue time, computation policy, and scope epoch. Arithmetic failures consume the permit and quota |
| `restore` | `COMPUTE \| RESTORE` and `release_approved=True`. Rechecks scope, epoch, document version, policy, expiry, source projection, and operands |

Admissible operands per format:

| Format | Operands |
| --- | --- |
| CSV | Fixed cells of one column at registered paths; headers excluded |
| DOCX | Physical cells of one column of one body table; each value is one paragraph |
| XLSX | Visible numeric OOXML cells of one column of one sheet; headers, styled cells, dates, formulas, and caches excluded |
| PDF | A column of one text page; one single-line block per record; non-overlapping vertical bounds; left or right edges aligned within two points |

An operand is a whole `Text` fragment or a whole `COMMERCIAL_AMOUNT` reference, optionally followed by a space and the registered currency code. Masks, partial fragments, other reference categories, gaps, and ambiguous lexemes block registration. Input lexemes are ASCII with a decimal point, at most 48 characters, 24 integer and 12 fractional digits, 36 significant digits. Semantics are defined in [`PR-12`](../policies.md#pr-12-local-computation). Error codes include `INVALID_OPERANDS`, `DIVISION_BY_ZERO`, `INVALID_BASE`, `REQUEST_REPLAYED`, `REQUEST_EXPIRED`, `REFERENCE_EXPIRED`, `RESOURCE_LIMIT`, and `VAULT_INTEGRITY`; none contains operands.

## LocalBatch

```python
from privacyguard.batch import LocalBatch
from privacyguard.policies import Profile

# vault, sandbox, batch_id and per-part scopes are created by the trusted caller.
batch = LocalBatch(vault, sandbox, profile=Profile.FINANCIAL_ANALYSIS)
summary = batch.run(batch_id, 100_000, manifest_parts(), persist_receipt, timeout=1_800)
assert summary.accepted == summary.processed + summary.rejected
assert summary.expected == summary.accepted + summary.unprocessed
```

- `run` accepts a batch ID, a total of 1 to 100,000 records, an iterator of `BatchPart`, and a receipt sink. Parts cover consecutive, non-overlapping ranges from position 0. `partition_document_id(batch_id, start)` gives the document ID for ACL pre-registration; register an ACL term that covers the part.
- Records: PDF one per page or text block; DOCX one per top-level body paragraph or table row; CSV and XLSX one per row. Header rows are excluded from the count but pass coverage and policy checks.
- A successful receipt holds the projection ID and, with `BatchComputation`, a result reference. A rejected part produces a receipt with a code and no references. Parser or Vault unavailability, receipt delivery failure, cancellation, and the deadline leave the current and later parts unprocessed.
- Only one part's working set is held in memory. A `LocalBatch` instance runs once. `summary.complete` is required for overall success.
- Vault operations are atomic per part. Repeating a part with the same scope, version, and bytes returns the same projection; changed content is a conflict. Make the receipt sink accept a repeated receipt keyed by `(batch_id, start)`. Combining results across scopes is not supported.

## LLM gateway and console

`LLMGateway` provides `submit`, `run`, `status`, `cancel`, and `result`. Only the offline mock provider is enabled ([`SR-09`](../security-model.md#sr-09-external-communication)).

- `submit(job_id, scope, context, upload)` takes an `Upload`, a scope, a trusted context, and a 32-character lowercase hex ID. The source file and question stay in memory; encrypted job metadata, the accepted answer, and result references are stored in the live authority database until the job TTL or scope expiry. After a restart before work began, `run` returns `UPLOAD_REQUIRED`; a repeated `submit` accepts only identical input.
- `run` executes the job under a transactional lease. Losing the executor after the lease expires yields `INTERRUPTED` before the reservation or `DELIVERY_UNKNOWN` after it. A full active-job limit returns `RESOURCE_LIMIT` before the lease; the job stays queued.
- Every round and result read requires `TOKENIZE | EGRESS`; exact values require `RESTORE`; a tool declaration and computation require `COMPUTE`. Policy and source version are rechecked at every sensitive transition.
- The provider response is exactly `{"answer":[...]}` or `{"tool":"sum"}`. Answer nodes are `{"text":"..."}`, `{"ref":1}`, and, only after the permitted tool, `{"result":true}`. UTF-8, sizes, duplicate keys, control characters, literals, and the reference registry are validated. Commands and network instructions in the response are not interpreted.
- A trusted caller can attach one `ComputePlan` (a `TableSpec` and an operation). The model can request only that operation; the second round receives a fixed receipt, and the arithmetic runs after the last round.

### Operator console

`privacyguard-chat` runs in an interactive Windows session with a private Vault directory accessible to the operator account only. It creates the Vault on first use, creates a short-lived scope per upload, and revokes it on exit. The question is read without echo; if the terminal cannot hide input, the console stops before reading it.

```powershell
docker build --pull=false --tag privacyguard-parser:1.0.0 --file containers/parser.Dockerfile .
docker build --pull=false --tag privacyguard-provider:1.0.0 --file containers/provider.Dockerfile .
$parser = docker image inspect privacyguard-parser:1.0.0 --format '{{.Id}}'
$provider = docker image inspect privacyguard-provider:1.0.0 --format '{{.Id}}'
privacyguard-chat .\document.csv --format csv --vault $privateVault --parser-image $parser --provider-image $provider
```

| Option | Meaning |
| --- | --- |
| `--format {pdf,docx,xlsx,csv,txt}` | Document format (required) |
| `--vault DIR`, `--parser-image ID`, `--provider-image ID` | Private Vault directory and immutable image IDs (required) |
| `--first-row-header` | First row is a header (CSV, XLSX) |
| `--restore` | Allow local substitution of original values |
| `--policy FILE` | Operator-approved JSON with public field literals and public questions |
| `--agent-plan` | Accept a public plan ([agent-integration.md](../agent-integration.md)) |
| `--sum-table FILE` | Local operand schema for a confirmed sum |
| `--https` | Request the HTTPS route; fails with `ROUTE_UNQUALIFIED` because the registry is empty |

A `--policy` file names approved public field literals and questions:

```json
{
  "public_fields": [[["table","row.1","cell.1"],"Department"]],
  "public_questions": ["Which contacts are available?"]
}
```

The Security Gate accepts a literal only when it equals a whole visible field, contains no digits, does not intersect protected values, and has no residual findings. The default policy accepts the exact questions «Кратко опиши документ», «Құжатты қысқаша сипатта», and "Summarize the document". Any other question is scanned and sent as `null`. Unapproved fields become masks or whole pseudonymous references. The projection reveals the order and number of fields, mask types, and equality of references within the job; it does not contain lengths of protected values, reference categories, file names, paths, or internal identifiers. Formulas and incomplete coverage block processing.
