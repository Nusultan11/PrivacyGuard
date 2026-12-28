"""Sync one client's local MCP settings from the shared project manifest."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import tomllib


ROOT = Path(__file__).resolve().parents[1]
TABLE_HEADER = re.compile(r"(?m)^[ \t]*\[\[?([\w-]+)[ \t]*(?=[.\]])[^\n]*$")
GENERATED_NOTICE = "# Generated MCP settings from .mcp.json by tools/sync_mcp.py."
SERENA_TOOLS = [
    "find_symbol", "find_referencing_symbols", "find_declaration",
    "find_implementations", "get_symbols_overview", "get_diagnostics_for_file",
    "initial_instructions",
]
CONTEXT_MODE_TOOLS = ["ctx_index", "ctx_search"]


def render_value(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(
            f"{json.dumps(key)} = {render_value(item)}" for key, item in value.items()
        ) + " }"
    return json.dumps(value, ensure_ascii=False)


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def compatible(previous, templates):
    return isinstance(previous, dict) and all(
        name in templates and isinstance(entry, dict)
        and entry.keys() == templates[name].keys()
        and entry.get("env") == templates[name].get("env")
        for name, entry in previous.items()
    )


def project_servers(root, on_demand):
    servers = json.loads((root / ".mcp.json").read_text(encoding="utf-8"),
                         object_pairs_hook=unique_keys)["mcpServers"]
    if not isinstance(servers, dict) or not servers:
        raise ValueError("Expected project MCP definitions")
    unknown = on_demand - servers.keys()
    if unknown:
        raise ValueError(f"Unknown project MCP server(s): {', '.join(sorted(unknown))}")

    tables = {}
    for name, source in servers.items():
        if not isinstance(source, dict) or not re.fullmatch(r"[\w-]+", name):
            raise ValueError("Invalid MCP server definition")
        transport = source.get("type", "stdio")
        if transport == "stdio":
            if (source.keys() - {"type", "command", "args", "env"}
                    or not isinstance(source.get("command"), str) or not source["command"].strip()
                    or not isinstance(source.get("args", []), list)
                    or not isinstance(source.get("env", {}), dict)
                    or not all(isinstance(v, str) for v in [*source.get("args", []),
                                                          *source.get("env", {}).values()])):
                raise ValueError(f"Invalid stdio settings for {name}")
            entry = {key: source[key] for key in ("command", "args", "env") if key in source}
            entry["cwd"] = str(root)
            entry["startup_timeout_sec"] = 120
        elif transport == "http":
            if (source.keys() != {"type", "url"}
                    or (name, source["url"]) not in (
                        ("structurizr", "http://127.0.0.1:3790/mcp"),
                        ("huggingface", "https://huggingface.co/mcp"),
                    )):
                raise ValueError(f"Invalid HTTP settings for {name}")
            entry = {"url": source["url"]}
        else:
            raise ValueError(f"Unsupported transport for {name}: {transport}")
        if name == "serena":
            entry["enabled_tools"] = SERENA_TOOLS
        if name == "context-mode":
            entry["args"] = [*entry["args"], "--codex"]
        if name == "playwright":
            entry["disabled_tools"] = ["browser_run_code_unsafe"]
        if name == "structurizr":
            entry["enabled_tools"] = ["validate", "inspect"]
        entry["enabled"] = name in on_demand
        tables[name] = entry
    return tables


def generate(root, current, on_demand):
    servers = project_servers(root, on_demand)
    existing = tomllib.loads(current)
    managed = existing.get("mcp_servers", {})
    if (not compatible(managed, {"github": {"enabled": False, "url": ""}, **servers})
            or (managed and GENERATED_NOTICE not in current.splitlines())):
        raise ValueError("Refusing to replace unmanaged MCP settings")
    current = current.replace(GENERATED_NOTICE + "\n", "")
    sections = list(TABLE_HEADER.finditer(current))
    retained = [current[:sections[0].start()] if sections else current]
    for index, section in enumerate(sections):
        if section.group(1) != "mcp_servers":
            end = sections[index + 1].start() if index + 1 < len(sections) else len(current)
            retained.append(current[section.start():end])
    prefix = "".join(retained).strip()
    existing.pop("mcp_servers", None)
    if tomllib.loads(prefix) != existing:
        raise ValueError("Cannot isolate MCP tables without changing other Codex settings")

    lines = [prefix, "", GENERATED_NOTICE]
    for name, entry in servers.items():
        lines.extend(("", f"[mcp_servers.{render_value(name)}]"))
        lines.extend(f"{key} = {render_value(value)}" for key, value in entry.items())
    if "github" not in servers:
        lines.extend(("", "[mcp_servers.github]", "enabled = false",
                      'url = "https://api.githubcopilot.com/mcp/"'))
    result = "\n".join(lines).lstrip() + "\n"
    tomllib.loads(result)
    return result


def antigravity(root, current, on_demand):
    tables = project_servers(root, on_demand)
    if "context-mode" in tables:
        cm = tables["context-mode"]
        cm["args"] = [arg for arg in cm["args"] if arg != "--codex"]
        cm["enabled_tools"] = CONTEXT_MODE_TOOLS
    for entry in tables.values():
        entry["disabled"] = not entry.pop("enabled")
        entry.pop("startup_timeout_sec", None)
        for key, alias in (("url", "serverUrl"), ("enabled_tools", "enabledTools"),
                           ("disabled_tools", "disabledTools")):
            if key in entry:
                entry[alias] = entry.pop(key)
    if current:
        previous = json.loads(current, object_pairs_hook=unique_keys)
        if not isinstance(previous, dict) or set(previous) != {"mcpServers"}:
            raise ValueError("Unexpected Antigravity settings")
        old = previous["mcpServers"]
        if not compatible(old, tables):
            raise ValueError("Refusing to replace unmanaged Antigravity settings")
    # ACP can start disabled entries during discovery. Omit them entirely.
    selected = {name: entry for name, entry in tables.items() if name in on_demand}
    return json.dumps({"mcpServers": selected}, indent=2, ensure_ascii=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=("codex", "antigravity"), default="codex")
    parser.add_argument("--enable", action="append", default=[], metavar="SERVER",
                        help="enable a server for this client until the next sync")
    parser.add_argument("--no-context-mode", action="store_true",
                        help="omit the default server on hosts without the reviewed image")
    parser.add_argument("--check", action="store_true", help="check without writing")
    args = parser.parse_args()
    relative, render = ((".agents/mcp_config.json", antigravity)
                        if args.client == "antigravity" else (".codex/config.toml", generate))
    path = ROOT / relative
    try:
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        selected = set(args.enable)
        if args.no_context_mode:
            if "context-mode" in selected:
                raise ValueError("Conflicting Context Mode options")
        else:
            selected.add("context-mode")
        result = render(ROOT, current, selected)
        if result == current:
            print(f"{relative} is up to date")
            return
        if args.check:
            parser.exit(1, f"{relative} is out of date\n")
        path.parent.mkdir(parents=True, exist_ok=True)
        # On Windows tempfile retries access denied as a filename collision.
        temporary = path.with_suffix(f".{secrets.token_hex(12)}.tmp")
        output = temporary.open("x", encoding="utf-8", newline="\n")
        try:
            with output:
                output.write(result)
            if (path.read_text(encoding="utf-8") if path.exists() else "") != current:
                raise ValueError("Client settings changed during sync")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"MCP sync failed: {error}\n")
    print(f"Updated {relative}")


if __name__ == "__main__":
    main()
