"""Checks the untrusted plan and local-only delivery boundary."""

import json
from types import SimpleNamespace

import pytest

from privacyguard import agent_plan, cli, llm_gateway
from privacyguard.document_ir import DocumentFormat
from test_stage9_acceptance import CONTACT, NUMBERS, PRIVATE, TOTAL, fixture, offline_images
from test_vault import TestKeyStore


def _plan(operation: str) -> str:
    return json.dumps({"schema": agent_plan.PLAN_VERSION, "operation": operation})


@pytest.mark.parametrize("operation", list(agent_plan.AgentOperation))
def test_public_entry_point_emits_only_closed_plan(monkeypatch, capsys, operation):
    monkeypatch.setattr(agent_plan.sys, "argv", ["privacyguard-agent", "plan", operation.value])
    assert agent_plan.main() == 0
    captured = capsys.readouterr()
    assert agent_plan.parse_plan(captured.out.encode("ascii")) is operation
    assert captured.err == ""


def test_public_entry_point_does_not_echo_unknown_input(monkeypatch, capsys):
    monkeypatch.setattr(agent_plan.sys, "argv", ["privacyguard-agent", "plan", PRIVATE])
    assert agent_plan.main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert PRIVATE not in captured.err


@pytest.mark.parametrize("raw", [
    b'{"schema":"privacyguard.local-plan.v1","operation":"sum","operation":"summary"}',
    b'{"schema":"privacyguard.local-plan.v1","operation":"sum","path":"input.csv"}',
    b'{"schema":"privacyguard.local-plan.v1","operation":"sum","args":[]}',
    b'{"schema":"privacyguard.local-plan.v1","operation":"sum","ref":1}',
    b'{"schema":"privacyguard.local-plan.v1","operation":"sum","route":"https"}',
    b'{"schema":"privacyguard.local-plan.v1","operation":["sum"]}',
    b'{"schema":"privacyguard.local-plan.v1","operation":"restore"}',
    b'{"schema":"privacyguard.local-plan.v2","operation":"sum"}',
    b'{}' + b' ' * 256,
    b'\xff',
])
def test_closed_plan_rejects_data_arguments_and_unknown_versions(raw):
    with pytest.raises(ValueError, match="^AGENT_PLAN_INVALID$"):
        agent_plan.parse_plan(raw)


def _configure_cli(monkeypatch, source, vault, kind, parser, provider, *options):
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(cli.sys, "argv", [
        "privacyguard-chat", str(source), "--format", kind.value, "--vault", str(vault),
        "--parser-image", parser, "--provider-image", provider, "--agent-plan", *options,
    ])


@pytest.mark.parametrize(("responses", "options", "code"), [
    (["private command"], [], "AGENT_PLAN_INVALID"),
    ([_plan("sum")], [], "SUM_TABLE_AND_RESTORE_REQUIRED"),
    ([_plan("summary"), "no"], [], "AGENT_PLAN_DECLINED"),
    ([], ["--policy", "policy.json"], "AGENT_PLAN_OFFLINE_REQUIRED"),
    ([], ["--https"], "ROUTE_UNQUALIFIED"),
])
def test_operator_preflight_fails_before_accessing_document_or_vault(
    monkeypatch, tmp_path, capsys, responses, options, code,
):
    image = "sha256:" + "1" * 64
    _configure_cli(monkeypatch, tmp_path / "missing.csv", tmp_path / "missing-vault",
                   DocumentFormat.CSV, image, image, *options)
    inputs = iter(responses)
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(inputs))
    assert cli.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == code


@pytest.mark.parametrize("kind", list(DocumentFormat))
@pytest.mark.parametrize("operation", ["summary", "sum"])
def test_agent_plan_to_local_result_with_actual_workers(
    monkeypatch, tmp_path, capsys, offline_images, kind, operation,
):
    sandbox, provider = offline_images
    source = tmp_path / f"synthetic.{kind.value}"
    closed_values = ("Mirabel Voss", "14 Juniper Crescent", "Kestrel Harbor Cooperative", *NUMBERS)
    blob, paths = fixture(kind, private=" / ".join(closed_values[:3]))
    source.write_bytes(blob)
    vault = tmp_path / "vault"
    vault.mkdir()
    options = []
    if operation == "sum":
        spec = tmp_path / "sum.json"
        spec.write_text(json.dumps({"paths": paths, "unit": "scalar"}), encoding="utf-8")
        options = ["--sum-table", str(spec), "--restore"]
    _configure_cli(monkeypatch, source, vault, kind, sandbox.image_id, provider.image_id, *options)
    if cli.sys.platform != "win32":
        monkeypatch.setattr(cli, "WindowsKeyStore", lambda _: TestKeyStore())
    monkeypatch.setattr(cli.secrets, "token_hex", lambda _: "8a6e1c0f")
    inputs = iter((_plan(operation), "8a6e1c0f"))
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(inputs))
    payloads = []
    real_worker = llm_gateway.run_isolated

    def observe(image, header, payload, **kwargs):
        assert image == provider.image_id and header == b"" and kwargs["networked"] is False
        payloads.append(payload)
        return real_worker(image, header, payload, **kwargs)

    monkeypatch.setattr(llm_gateway, "run_isolated", observe)

    assert cli.main() == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert "SUCCEEDED" in lines
    assert all(secret not in captured.out for secret in closed_values)
    assert len(payloads) == (2 if operation == "sum" else 1)
    for payload in payloads:
        assert all(secret.encode() not in payload for secret in (*closed_values, CONTACT, str(TOTAL)))
        assert all(field in ([{"ref": 1}], [{"mask": True}]) for field in json.loads(payload)["document"])
    if operation == "sum":
        assert json.loads(lines[-2]) == f"Approved document summary: {CONTACT}"
        assert json.loads(lines[-1]) == {"value": str(TOTAL), "unit": "scalar"}
    else:
        assert json.loads(lines[-1]) == "Approved document summary: [REF]"
        assert CONTACT not in captured.out and str(TOTAL) not in captured.out
