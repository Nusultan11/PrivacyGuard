"""Live Docker smoke test for both isolated Context Mode adapters."""

import json
from pathlib import Path
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[2]
SERVER = json.loads((ROOT / ".mcp.json").read_bytes())["mcpServers"]["context-mode"]


def check(*adapter):
    with subprocess.Popen([SERVER["command"], *SERVER["args"], *adapter],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        timer = threading.Timer(45, process.kill)
        timer.start()

        def rpc(method, **params):
            message = dict(method=method, params=params, jsonrpc="2.0")
            if method != "notifications/initialized":
                message["id"] = 1
            process.stdin.write(json.dumps(message).encode() + b"\n")
            process.stdin.flush()
            if "id" in message:
                return json.loads(process.stdout.readline())

        def call(name, **args):
            return rpc("tools/call", name=name, arguments=args)

        try:
            hello = rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                        clientInfo={"name": "fixture", "version": "1"})["result"]
            assert "instructions" not in hello
            rpc("notifications/initialized")
            tools = rpc("tools/list")["result"]["tools"]
            assert {t["name"]: list(t["inputSchema"]["properties"]) for t in tools} == {
                "ctx_index": ["content"], "ctx_search": ["queries", "reference"]}
            for tool in tools:
                assert tool["annotations"] == {"readOnlyHint": tool["name"] == "ctx_search",
                                               "openWorldHint": False}
            for name, args in [
                ("ctx_execute", {"code": "forbiddenprobe"}),
                ("ctx_batch", {"commands": ["forbiddenprobe"]}),
                ("ctx_index", {"path": ".env"}),
                ("ctx_index", {"url": "https://example.invalid"}),
                ("ctx_index", {"content": "safe", "path": "file"}),
                ("ctx_search", {"queries": ["password=forbiddenprobe"]}),
                ("ctx_search", {"queries": ["fixture"], "reference": "../.env"}),
                ("ctx_search", {"queries": ["fixture"], "source": "content"}),
                ("ctx_search", {"queries": ["x" * 257]}),
                ("ctx_search", {"queries": ["short"] * 13}),
                ("ctx_index", {"content": "fixture", "reference": "regex-2026.11.19"}),
                *(("ctx_index", {"content": text + " forbiddenprobe"}) for text in (
                    "Vault", "token=x", "private dataset", "protected document",
                    "person@example.invalid", "-----BEGIN PRIVATE KEY-----", "ghp_" + "x" * 24)),
            ]:
                error = call(name, **args)["error"]
                assert error == {"code": -32602, "message": "Restricted Context Mode input"}
            marker = "isolationprobe L42 WARNING failed=test_example exit=1 score=0.012345"

            def search():
                result = call("ctx_search", queries=["isolationprobe", "forbiddenprobe"])["result"]
                return result["content"][0]["text"]

            assert marker not in search()
            assert not call("ctx_index", content=marker)["result"]["isError"]
            text = search()
            assert marker in text and "Vault" not in text
            for ref, query, expected in [
                ("regex-2026.11.19", "fuzzy_counts", "604 The match object"),
                ("tqdm-4.70.1", "Minimum progress display update interval",
                 "411     Minimum progress display update interval [default: 0.1]"),
                ("regex-2026.11.19", "timeout", "1016 The matching methods"),
            ]:
                answer = call("ctx_search", queries=[query, "isolationprobe"], reference=ref)
                text = answer["result"]["content"][0]["text"]
                assert expected in text and marker not in text
            assert "604 The match object" not in str(call("ctx_search", queries=["fuzzy_counts"]))
        finally:
            process.stdin.close()
            try:
                assert process.wait(timeout=10) == 0
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()


if __name__ == "__main__":
    check()
    check("--codex")
    for data in (b"password=fixture", b"x" * (4 * 1024 * 1024 + 1), b""):
        result = subprocess.run([SERVER["command"], *SERVER["args"], "fixture"],
                                input=data, capture_output=True, timeout=15)
        assert result.returncode == 1 and not result.stdout and not result.stderr
    print("Context Mode isolation checks passed")
