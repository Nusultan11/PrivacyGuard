"""Single-user console for a trusted Windows account with a private Vault directory."""

import argparse
import getpass
import json
import sys
import threading
import time
import unicodedata
from pathlib import Path
from uuid import uuid4

from .document_ir import MAX_INPUT, DocumentFormat
from .ingestion import ParserSandbox
from .llm_gate import RIGHTS, GatewayPolicy
from .llm_gateway import JobState, LLMGateway, ProviderGateway, Upload
from .vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError
from .vault_keys import WindowsKeyStore


def _display(text: str) -> str:
    # JSON escapes terminal controls, including escape sequences from restored values.
    literal = json.dumps(text, ensure_ascii=False)
    return "".join(ascii(char)[1:-1] if unicodedata.category(char).startswith("C") else char
                   for char in literal)


def _load_policy(path: Path | None) -> GatewayPolicy:
    if path is None:
        return GatewayPolicy()
    with path.open("rb") as stream:
        raw = stream.read(65537)
    from ._llm_protocol import decode

    data = decode(raw, 65536)
    if set(data) != {"public_fields", "public_questions"} or type(data["public_fields"]) is not list \
            or type(data["public_questions"]) is not list:
        raise VaultError("POLICY_CONFIG_INVALID")
    fields = tuple((tuple(path), value) for path, value in data["public_fields"] if type(path) is list)
    if len(fields) != len(data["public_fields"]):
        raise VaultError("POLICY_CONFIG_INVALID")
    return GatewayPolicy(fields, frozenset(data["public_questions"]))


def _run(args) -> int:
    policy = _load_policy(args.policy)
    if not sys.stdin.isatty():
        raise VaultError("INTERACTIVE_SESSION_REQUIRED")
    directory = args.vault.resolve(strict=True)
    keys = WindowsKeyStore(directory)
    authority_path, data_path = directory / "authority.db", directory / "data.db"
    authority = VaultAuthority(authority_path, data_path, keys)
    authority.initialize()
    vault = Vault(authority_path, data_path, keys)
    gateway = LLMGateway(vault, ParserSandbox(args.parser_image), ProviderGateway(args.provider_image), policy)
    scope = Scope("local", "owner", uuid4().hex, str(uuid4()), 1)
    permissions = RIGHTS | Permission.RESTORE if args.restore else RIGHTS
    epoch = authority.enroll(scope, permissions, expires_at=int(time.time()) + 300)
    context = TrustedContext(scope.tenant_id, scope.owner_user_id, scope.session_id, epoch)
    job_id = uuid4().hex
    try:
        with args.document.open("rb") as stream:
            blob = stream.read(MAX_INPUT + 1)
        question = getpass.getpass("Вопрос (ввод скрыт): ")
        gateway.submit(job_id, scope, context,
                       Upload(blob, DocumentFormat(args.format), question, args.first_row_header))
        del blob, question
        worker = threading.Thread(target=gateway.run, args=(job_id, scope, context))
        worker.start()
        previous = None
        try:
            while True:
                status = gateway.status(job_id, scope, context)
                if status != previous:
                    print(status.state if status.code is None else f"{status.state} {status.code}", flush=True)
                    previous = status
                if not worker.is_alive():
                    status = gateway.status(job_id, scope, context)
                    if status != previous:
                        print(status.state if status.code is None else f"{status.state} {status.code}", flush=True)
                    break
                worker.join(0.15)
        except KeyboardInterrupt:
            gateway.cancel(job_id, scope, context)
            worker.join()
            print("CANCELLED", flush=True)
            return 130
        if status.state is not JobState.SUCCEEDED:
            return 1
        answer = gateway.result(job_id, scope, context, restore=args.restore)
        print(_display(answer.text))
        return 0
    finally:
        authority.delete(scope, epoch)
        authority.purge_expired()


def main() -> int:
    parser = argparse.ArgumentParser(description="PrivacyGuard AI · локальный документ и mock-провайдер")
    parser.add_argument("document", type=Path)
    parser.add_argument("--format", required=True, choices=list(DocumentFormat))
    parser.add_argument("--vault", type=Path, required=True, help="Приватный каталог текущей учётной записи")
    parser.add_argument("--parser-image", required=True)
    parser.add_argument("--provider-image", required=True)
    parser.add_argument("--policy", type=Path, help="Утверждённый локальный JSON с публичными литералами")
    parser.add_argument("--first-row-header", action="store_true")
    parser.add_argument("--restore", action="store_true", help="Локальная выдача защищённых значений")
    try:
        return _run(parser.parse_args())
    except VaultError as error:
        print(error.code, file=sys.stderr)
    except (OSError, ValueError, TypeError, RecursionError):
        print("LOCAL_INPUT_UNAVAILABLE", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    except Exception:
        print("LOCAL_OPERATION_FAILED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
