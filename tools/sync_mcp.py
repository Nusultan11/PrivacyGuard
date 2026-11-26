"""Generate the local Codex MCP configuration from the project MCP manifest."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile
import tomllib


ROOT = Path(__file__).resolve().parents[1]
TABLE_HEADER = re.compile(r"(?m)^[ \t]*\[\[?([\w-]+)[ \t]*(?=[.\]])[^\n]*$")
GENERATED_NOTICE = "# Generated MCP settings from .mcp.json by tools/sync_mcp.py."
SERENA_TOOLS = [
    "find_symbol", "find_referencing_symbols", "find_declaration",
    "find_implementations", "get_symbols_overview", "get_diagnostics_for_file",
    "initial_instructions",
]


def render_value(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(
            f"{json.dumps(key)} = {render_value(item)}" for key, item in value.items()
        ) + " }"
    return json.dumps(value, ensure_ascii=False)


def generate(root, current, on_demand):
    servers = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    settings = json.loads((root / ".claude/settings.json").read_text(encoding="utf-8"))
    defaults = set(settings["enabledMcpjsonServers"])
    unknown = (defaults | on_demand) - servers.keys()
    if unknown:
        raise ValueError(f"Unknown project MCP server(s): {', '.join(sorted(unknown))}")

    existing = tomllib.loads(current)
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
    approved = defaults | on_demand
    for name, source in servers.items():
        transport = source.get("type", "stdio")
        if transport == "stdio":
            entry = {key: source[key] for key in ("command", "args", "env") if key in source}
            entry["cwd"] = str(root)
            entry["startup_timeout_sec"] = 300 if name == "taskmaster" else 120
        elif transport == "http":
            entry = {"url": source["url"]}
            if "headers" in source:
                entry["http_headers"] = source["headers"]
        else:
            raise ValueError(f"Unsupported transport for {name}: {transport}")
        if name == "serena":
            entry["enabled_tools"] = SERENA_TOOLS
        if name == "playwright":
            entry["disabled_tools"] = ["browser_run_code_unsafe"]
        entry["enabled"] = name in approved
        lines.extend(("", f"[mcp_servers.{render_value(name)}]"))
        lines.extend(f"{key} = {render_value(value)}" for key, value in entry.items())
    if "github" not in servers:
        lines.extend(("", "[mcp_servers.github]", "enabled = false",
                      'url = "https://api.githubcopilot.com/mcp/"'))
    result = "\n".join(lines).lstrip() + "\n"
    tomllib.loads(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", action="append", default=[], metavar="SERVER",
                        help="enable an on-demand server in Codex until the next sync")
    parser.add_argument("--check", action="store_true", help="check without writing")
    args = parser.parse_args()
    path = ROOT / ".codex/config.toml"
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        result = generate(ROOT, current, set(args.enable))
        if result == current:
            print(".codex/config.toml is up to date")
            return
        if args.check:
            parser.exit(1, ".codex/config.toml is out of date\n")
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            output.write(result)
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    except (KeyError, ValueError, OSError) as error:
        parser.exit(1, f"MCP sync failed: {error}\n")
    print("Updated .codex/config.toml")


if __name__ == "__main__":
    main()
