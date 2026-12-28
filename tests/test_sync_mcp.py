"""Offline checks for project clients. No product fixtures or live servers."""

import hashlib
import json
import re
import runpy
import shutil
import subprocess
import sys
import tomllib

import pytest

from tools import sync_mcp as sync


def test_hook_command_checks_index_only(tmp_path):
    def git(*args, check=True):
        return subprocess.run(["git", "-c", "core.hooksPath=.no-hooks", *args],
                              cwd=tmp_path, capture_output=True,
                              check=check, timeout=15)

    git("init", "-q")
    # Exercise the exact command without requiring a POSIX shell in the sandbox.
    hook = (sync.ROOT / "tools/pre-commit").read_bytes()
    assert hook.startswith(b"#!/bin/sh\n")
    commands = [line for line in hook.decode().splitlines() if not line.startswith("#")]
    assert commands == ["exec git diff --cached --check"]
    check_index = commands[0].split()[2:]
    path = tmp_path / "example.txt"
    path.write_bytes(b"clean\n")
    git("add", "example.txt")
    path.write_bytes(b"bad \n")
    git(*check_index)
    for invalid in (b"bad \n", b"<<<<<<< branch\n"):
        path.write_bytes(invalid)
        git("add", "example.txt")
        path.write_bytes(b"clean\n")
        result = git(*check_index, check=False)
        assert result.returncode and b"example.txt:1" in result.stdout + result.stderr


def test_preserve_local_extensions():
    generated = sync.generate(sync.ROOT, "", set())
    for modified in (generated + "private = true\n",
                     generated.replace("env = {", 'env = { "LOCAL" = "value",')):
        with pytest.raises(ValueError, match="unmanaged"):
            sync.generate(sync.ROOT, modified, set())
    for current in ('{"mcpServers":{"serena":{"command":"custom"}}}',
                    '{"mcpServers":{}, "mcpServers":{}}'):
        with pytest.raises(ValueError):
            sync.antigravity(sync.ROOT, current, set())


def test_context_mode_is_local_and_can_be_disabled():
    root = sync.ROOT
    entry = sync.project_servers(root, set())["context-mode"]
    assert entry["command"] == "docker" and not entry["enabled"] and "env" not in entry
    args = entry["args"]
    assert args[:3] == ["run", "--rm", "-i"]
    assert set(args[3:-2]) == {
        "--network=none", "--read-only", "--pull=never", "--log-driver=none",
        "--security-opt=no-new-privileges", "--cap-drop=ALL", "--user=1000:1000",
        "--memory=384m", "--memory-swap=384m", "--cpus=1", "--pids-limit=48",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777",
    }
    assert args[-1] == "--codex"
    version = args[-2].removeprefix("pg-context-mode:")
    build = (root / "tools/context-mode/Dockerfile").read_text()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert f"/context-mode-{version}.tgz" in build
    assert len(re.findall(r"sha256:[a-f0-9]{64}\b", build)) == 2
    policy = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "ctx_search" in policy and "tools/context-mode/search.ps1" in policy
    for term in ("after compaction", "MUST discover", "ctx_index", "allowlist",
                 "Codex", "Claude Code", "Antigravity", "Never pipe unchecked logs"):
        assert term in policy


def test_public_reference_admission(tmp_path, monkeypatch):
    build = runpy.run_path(str(sync.ROOT / "tools/context-mode/build.py"))
    docs = build["references"]
    label = next(iter(build["PUBLIC"]))
    package = tmp_path / f"{label}.dist-info"
    package.mkdir()
    metadata = package / "METADATA"
    with pytest.raises(FileNotFoundError):
        docs(tmp_path)
    data = (b"Author: header@example.invalid\r\n\r\nFirst line\r\n* option\r\n"
            b"    default 0.012345\r\nhttps://example.invalid\r\nC:\\fixture\r\n"
            b"person@example.invalid\r\nLast line\r\nOutside review")
    metadata.write_bytes(data)
    with pytest.raises(ValueError, match="Unreviewed"):
        docs(tmp_path)
    review = (1, 7, hashlib.sha256(data).hexdigest())
    monkeypatch.setitem(docs.__globals__, "PUBLIC", {label: review})
    assert docs(tmp_path) == {label: "1 First line\n\n2 * option\n3     default 0.012345\n\n7 Last line"}
    (tmp_path / "installer").mkdir()
    (tmp_path / "installer/requirements.lock").write_text("other==1.0 \n")
    monkeypatch.setitem(docs.__globals__, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="Unreviewed"):
        docs(tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows agent shell")
def test_context_pipeline(tmp_path):
    folder = tmp_path / "tools/context-mode"
    folder.mkdir(parents=True)
    shutil.copy(sync.ROOT / "tools/context-mode/search.ps1", folder)
    shutil.copy(sync.ROOT / ".mcp.json", tmp_path)
    # Capture the invocation without depending on Docker Desktop or network access.
    script = """
    $ErrorActionPreference = 'Stop'
    function docker {
        $global:LASTEXITCODE = 0
        @($args) | ConvertTo-Json -Compress
        $input
    }
    $cmd = './tools/context-mode/search.ps1'
    'first','second' | & $cmd -Queries 'two words','next'
    'third' | & $cmd -Queries 'one' -Client claude-code
    'fourth' | & $cmd -Queries 'one' -Client antigravity
    foreach ($bad in @('', '--codex', ('x' * 257))) {
        try { 'safe' | & $cmd -Queries $bad; exit 2 }
        catch { if ($_.Exception.Message -ne 'Invalid search queries') { throw } }
    }
    function docker { $global:LASTEXITCODE = 125 }
    try { 'safe' | & $cmd -Queries 'one'; exit 3 }
    catch { if ($_.Exception.Message -notlike 'Context Mode failed*') { throw } }
    exit 0
    """
    shell = shutil.which("pwsh") or "powershell.exe"
    run = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                         cwd=tmp_path, capture_output=True, timeout=20)
    assert run.returncode == 0, run.stderr
    codex, first, second, claude, third, agy, fourth = run.stdout.splitlines()
    launch = json.loads((tmp_path / ".mcp.json").read_bytes())["mcpServers"]["context-mode"]["args"]
    assert json.loads(codex) == [*launch, "--codex", "two words", "next"]
    assert json.loads(claude) == [*launch, "one"]
    assert json.loads(agy) == [*launch, "one"]
    assert [first, second, third, fourth] == [b"first", b"second", b"third", b"fourth"]


def test_project_defaults_and_session_scope():
    root = sync.ROOT
    assert (root / "CLAUDE.md").read_text().strip() == "@AGENTS.md"
    settings = json.loads((root / ".claude/settings.json").read_text(encoding="utf-8"))
    assert settings["enabledMcpjsonServers"] == []
    assert not settings.get("enableAllProjectMcpServers")
    assert {"mcp__playwright__browser_run_code_unsafe", "mcp__structurizr__parse"} <= set(
        settings["permissions"]["deny"]
    )
    project = (root / ".serena/project.yml").read_text(encoding="utf-8")
    assert "read_only: true" in project and "ignore_all_files_in_gitignore: true" in project
    fixed = project.split("fixed_tools:\n")[1].split("default_modes:")[0]
    assert re.findall(r"^- (\w+)$", fixed, re.M) == sync.SERENA_TOOLS
    original = 'model = "local"\n[features]\nexample = false\n'
    default = sync.generate(root, original, set())
    assert default == sync.generate(root, default, set())
    assert not any(s["enabled"] for s in tomllib.loads(default)["mcp_servers"].values())
    manifest = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert set(manifest) == {"context7", "playwright", "serena", "structurizr",
                             "huggingface", "context-mode"}
    for name, source in manifest.items():
        active = sync.generate(root, default, {name})
        config = tomllib.loads(active)
        servers = config.pop("mcp_servers")
        assert config == tomllib.loads(original)
        assert [k for k, v in servers.items() if v["enabled"]] == [name]
        if name == "context-mode":
            source = dict(source, args=[*source["args"], "--codex"])
        assert all(servers[name][k] == v for k, v in source.items() if k != "type")
        assert servers["serena"]["enabled_tools"] == sync.SERENA_TOOLS
        assert servers["playwright"]["disabled_tools"] == ["browser_run_code_unsafe"]
        assert servers["structurizr"]["enabled_tools"] == ["validate", "inspect"]
        assert sync.generate(root, active, set()) == default
    assert "--isolated" in manifest["playwright"]["args"]
    assert "--block-service-workers" in manifest["playwright"]["args"]
    assert manifest["serena"]["env"]["SERENA_USAGE_REPORTING"] == "false"


@pytest.mark.parametrize("source", [None, {}, {"command": "cmd", "args": "bad"},
                                    {"type": "http", "url": "http://external"},
                                    {"type": "sse"}])
def test_invalid_manifest(tmp_path, source):
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": source}}))
    with pytest.raises(ValueError):
        sync.generate(tmp_path, "", set())


@pytest.mark.parametrize("current", ["[broken", "[mcp_servers.private]", "mcp_servers = {}"])
def test_preserve_unmanaged_or_invalid_config(current):
    with pytest.raises(ValueError):
        sync.generate(sync.ROOT, current, set())


def test_check_failure_and_recovery(tmp_path, monkeypatch, capsys):
    (tmp_path / ".mcp.json").write_bytes((sync.ROOT / ".mcp.json").read_bytes())
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    path = tmp_path / ".codex/config.toml"
    for args in (["--enable", "unknown"], ["--check"],
                 ["--no-context-mode", "--enable", "context-mode"]):
        monkeypatch.setattr(sys, "argv", ["sync", *args])
        with pytest.raises(SystemExit) as error:
            sync.main()
        assert error.value.code == 1 and not path.exists()
        diagnostic = capsys.readouterr()
        assert not diagnostic.out and len(diagnostic.err.splitlines()) == 1
        assert len(diagnostic.err) < 120
    monkeypatch.setattr(sys, "argv", ["sync"])
    sync.main()
    before = path.read_bytes()
    entries = tomllib.loads(before.decode())["mcp_servers"]
    assert [name for name, server in entries.items() if server["enabled"]] == ["context-mode"]
    monkeypatch.setattr(sys, "argv", ["sync", "--no-context-mode"])
    sync.main()
    assert not any(v["enabled"] for v in tomllib.loads(path.read_text())["mcp_servers"].values())
    monkeypatch.setattr(sys, "argv", ["sync"])
    sync.main()
    assert path.read_bytes() == before
    monkeypatch.setattr(sys, "argv", ["sync", "--enable", "serena"])
    for failure in (PermissionError, KeyboardInterrupt):
        def interrupt(*args):
            raise failure()

        with monkeypatch.context() as patch:
            patch.setattr(sync.os, "replace", interrupt)
            with pytest.raises(SystemExit if failure is PermissionError else KeyboardInterrupt):
                sync.main()
        assert path.read_bytes() == before
        assert list(path.parent.iterdir()) == [path]
    sync.main()
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--check"])
    sync.main()
    assert tomllib.loads(path.read_text(encoding="utf-8"))["mcp_servers"]["serena"]["enabled"]


def test_exclusive_creation_and_concurrent_edit(tmp_path, monkeypatch):
    (tmp_path / ".mcp.json").write_bytes((sync.ROOT / ".mcp.json").read_bytes())
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["sync"])
    path = tmp_path / ".codex/config.toml"
    path.parent.mkdir()
    other = path.with_suffix(".other.tmp")
    other.write_text("busy")
    monkeypatch.setattr(sync.secrets, "token_hex", lambda size: "other")
    with pytest.raises(SystemExit):
        sync.main()
    assert other.read_text() == "busy" and not path.exists()

    def concurrent_edit(size):
        path.write_text("# changed")
        return "ours"

    monkeypatch.setattr(sync.secrets, "token_hex", concurrent_edit)
    with pytest.raises(SystemExit):
        sync.main()
    assert path.read_text() == "# changed"
    assert not path.with_suffix(".ours.tmp").exists()


def test_antigravity_workspace_only(tmp_path, monkeypatch):
    (tmp_path / ".mcp.json").write_bytes((sync.ROOT / ".mcp.json").read_bytes())
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    args = ["sync", "--client", "antigravity"]
    monkeypatch.setattr(sys, "argv", args)
    sync.main()
    path = tmp_path / ".agents/mcp_config.json"
    default = path.read_bytes()
    assert list(json.loads(default)["mcpServers"]) == ["context-mode"]
    monkeypatch.setattr(sys, "argv", [*args, "--no-context-mode"])
    sync.main()
    assert json.loads(path.read_bytes()) == {"mcpServers": {}}
    names = set(sync.project_servers(tmp_path, set()))
    servers = json.loads(sync.antigravity(tmp_path, "", names))["mcpServers"]
    assert set(servers) == names
    manifest = json.loads((tmp_path / ".mcp.json").read_bytes())["mcpServers"]
    assert servers["context-mode"]["command"] == "docker"
    assert servers["context-mode"]["args"] == manifest["context-mode"]["args"]
    assert "--codex" not in servers["context-mode"]["args"]
    assert servers["context-mode"]["enabledTools"] == sync.CONTEXT_MODE_TOOLS
    assert "env" not in servers["context-mode"]
    assert servers["serena"]["cwd"] == str(tmp_path)
    assert servers["serena"]["enabledTools"] == sync.SERENA_TOOLS
    assert servers["playwright"]["disabledTools"] == ["browser_run_code_unsafe"]
    assert servers["structurizr"]["enabledTools"] == ["validate", "inspect"]
    assert servers["structurizr"]["serverUrl"] == "http://127.0.0.1:3790/mcp"
    # Upgrade a previously generated file that listed all disabled servers.
    for server in servers.values():
        server["disabled"] = True
    path.write_text(json.dumps({"mcpServers": servers}))
    monkeypatch.setattr(sys, "argv", [*args, "--enable", "context-mode"])
    sync.main()
    active = json.loads(path.read_bytes())["mcpServers"]
    assert list(active) == ["context-mode"] and not active["context-mode"]["disabled"]
    assert active["context-mode"]["enabledTools"] == sync.CONTEXT_MODE_TOOLS
    monkeypatch.setattr(sys, "argv", [*args, "--enable", "serena"])
    sync.main()
    active = json.loads(path.read_bytes())["mcpServers"]
    assert set(active) == {"context-mode", "serena"} and not active["serena"]["disabled"]
    monkeypatch.setattr(sys, "argv", args)
    sync.main()
    assert path.read_bytes() == default and not (tmp_path / ".codex").exists()
    for other in ("{}", '{"mcpServers":{"other":{}}}', '{"mcpServers":{"serena":{"extra":1}}}'):
        path.write_text(other)
        with pytest.raises(SystemExit):
            sync.main()
        assert path.read_text() == other
