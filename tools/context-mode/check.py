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
                "ctx_index": ["content"], "ctx_search": ["queries"]}
            for name, args in [
                ("ctx_execute", {"code": "forbiddenprobe"}),
                ("ctx_batch", {"commands": ["forbiddenprobe"]}),
                ("ctx_index", {"path": ".env"}),
                ("ctx_index", {"url": "https://example.invalid"}),
                ("ctx_index", {"content": "safe", "path": "file"}),
                ("ctx_search", {"queries": ["password=forbiddenprobe"]}),
                *(("ctx_index", {"content": text + " forbiddenprobe"}) for text in (
                    "Vault", "token=x", "private dataset", "protected document",
                    "person@example.invalid", "-----BEGIN PRIVATE KEY-----", "ghp_" + "x" * 24)),
            ]:
                error = call(name, **args)["error"]
                assert error == {"code": -32602, "message": "Restricted Context Mode input"}
            marker = "isolationprobe 0.012345"

            def search():
                result = call("ctx_search", queries=["isolationprobe", "forbiddenprobe"])["result"]
                return result["content"][0]["text"]

            assert marker not in search()
            assert not call("ctx_index", content=marker)["result"]["isError"]
            text = search()
            assert marker in text and "Vault" not in text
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
