"""Local Docker worker runner. Only a verified configuration receives input."""

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from ._parser_protocol import MEMORY_LIMIT, READY, WALL_SECONDS
from .document_ir import MAX_OUTPUT, IngestionError, Issue


@dataclass(frozen=True, slots=True)
class ParserSandbox:
    """Trusted deployment configuration: an immutable, locally built parser image ID."""

    image_id: str

    def __post_init__(self) -> None:
        if (
            type(self.image_id) is not str
            or re.fullmatch("sha256:[0-9a-f]{64}", self.image_id) is None
        ):
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)


@dataclass(frozen=True, slots=True)
class WindowsSandbox:
    """A private runtime directory granted only to the PrivacyGuard AppContainer."""

    runtime: Path

    def __post_init__(self) -> None:
        if os.name != "nt" or not isinstance(self.runtime, Path) or not (self.runtime / "python.exe").is_file():
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)


Sandbox = ParserSandbox | WindowsSandbox


def _docker() -> tuple[list[str], dict[str, str]]:
    if os.name == "nt":
        host = "npipe:////./pipe/dockerDesktopLinuxEngine"
        # Subprocess on Windows needs SystemRoot. No credentials or Docker overrides.
        names = ("SystemRoot", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
    elif os.name == "posix" and Path("/var/run/docker.sock").is_socket():
        host = "unix:///var/run/docker.sock"
        names = ("HOME",)
    else:
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
    executable = "docker.exe" if os.name == "nt" else "docker"
    for entry in os.get_exec_path():
        directory = Path(entry)
        if directory.is_absolute() and (resolved := shutil.which(str(directory / executable))):
            return [resolved, "--host", host], {name: os.environ[name] for name in names if name in os.environ}
    raise IngestionError(Issue.SANDBOX_UNAVAILABLE)


def _control(command: list[str], env: dict[str, str], *args: str) -> bytes:
    try:
        result = subprocess.run(
            [*command, *args], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=8, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
    return result.stdout


def _inspect(command: list[str], env: dict[str, str], ident: str) -> dict:
    try:
        raw = _control(command, env, "container", "inspect", "--format", "{{json .}}", ident)
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None


def _verify(details: dict, image_id: str, network: str = "none") -> None:
    host, config = details["HostConfig"], details["Config"]
    expected = {
        "NetworkMode": network, "IpcMode": "none", "CgroupnsMode": "private",
        "ReadonlyRootfs": True, "Privileged": False, "Memory": MEMORY_LIMIT,
        "MemorySwap": MEMORY_LIMIT, "NanoCpus": 1_000_000_000, "PidsLimit": 1,
        "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges:true"],
        "PidMode": "", "UTSMode": "", "PublishAllPorts": False,
    }
    environ = {entry.split("=", 1)[0] for entry in config["Env"]}
    if (
        details["Image"] != image_id or details["Mounts"] or config["Volumes"]
        or config["User"] != "65534:65534" or config["Tty"] or not config["OpenStdin"]
        or not config["StdinOnce"] or details["State"]["Status"] != "created"
        or not environ <= {"PATH", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256"}
        or any(host.get(key) != value for key, value in expected.items())
        or any(host.get(key) for key in (
            "Binds", "Mounts", "VolumesFrom", "Tmpfs", "Devices", "DeviceCgroupRules",
            "DeviceRequests", "CapAdd", "PortBindings", "GroupAdd", "ExtraHosts", "Links",
            "Sysctls", "OomKillDisable", "Init", "AutoRemove",
        ))
        or host["LogConfig"]["Type"] != "none" or host["RestartPolicy"]["Name"] != "no"
        or host["Ulimits"] != [{"Name": "core", "Hard": 0, "Soft": 0}]
    ):
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE)


def _exchange(
    command: list[str], env: dict[str, str], ident: str, header: bytes, blob: bytes,
    *, output_limit: int | None = None, deadline: float | None = None,
    before_send: Callable[[], None] | None = None, ready: bytes = READY,
) -> bytes:
    if output_limit is None:
        output_limit = MAX_OUTPUT
    start = time.monotonic()
    if deadline is None:
        deadline = start + WALL_SECONDS + 3
    messages: queue.Queue = queue.Queue()
    sent: queue.Queue[bool] = queue.Queue(maxsize=1)
    process = subprocess.Popen(
        [*command, "container", "start", "--attach", "--interactive", ident], env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )

    def receive() -> None:
        try:
            messages.put(process.stdout.readline(len(ready) + 1))
            messages.put(process.stdout.read(output_limit + 1))
        except OSError:
            messages.put(None)

    def send() -> None:
        try:
            with process.stdin:
                process.stdin.write(header)
                process.stdin.write(blob)
        except OSError:
            sent.put(False)
        else:
            sent.put(True)

    receiver = threading.Thread(target=receive, daemon=True)
    sender = threading.Thread(target=send, daemon=True)
    receiver.start()
    try:
        try:
            greeting = messages.get(timeout=max(0, min(8, deadline - time.monotonic())))
        except queue.Empty:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
        if greeting != ready:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
        if before_send is not None:
            before_send()
        sender.start()
        payload = messages.get(timeout=max(0, deadline - time.monotonic()))
        if payload is None:
            raise IngestionError(Issue.PARSER_FAILED)
        if len(payload) > output_limit:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        process.wait(timeout=max(0, deadline - time.monotonic()))
        if process.returncode or not payload or not sent.get(timeout=max(0, deadline - time.monotonic())):
            raise IngestionError(Issue.PARSER_FAILED)
        return payload
    except (queue.Empty, subprocess.TimeoutExpired):
        raise IngestionError(Issue.PARSER_TIMEOUT) from None
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)
        receiver.join(3)
        if sender.ident is not None:
            sender.join(3)
        else:
            process.stdin.close()
        process.stdout.close()


def parse_isolated(sandbox: Sandbox, header: bytes, blob: bytes) -> bytes:
    if type(sandbox) is WindowsSandbox:
        from ._win_sandbox import run_contained

        return run_contained(sandbox.runtime, ["-m", "privacyguard._parser_worker"], header, blob)
    if type(sandbox) is not ParserSandbox:
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
    return run_isolated(sandbox.image_id, header, blob)


def run_isolated(image_id: str, header: bytes, blob: bytes, *, output_limit: int = MAX_OUTPUT,
                 deadline: float | None = None, before_send: Callable[[], None] | None = None,
                 networked: bool = False, ready: bytes = READY) -> bytes:
    command, env = _docker()
    name = "privacyguard-worker-" + uuid4().hex
    network = "bridge" if networked else "none"
    completed = False
    try:
        created = _control(
            command, env, "container", "create", "--name", name, "--interactive", "--attach", "stdin",
            "--attach", "stdout", "--pull", "never", "--network", network, "--ipc", "none",
            "--cgroupns", "private", "--read-only", "--user", "65534:65534", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--pids-limit", "1", "--cpus", "1",
            "--memory", str(MEMORY_LIMIT), "--memory-swap", str(MEMORY_LIMIT), "--ulimit", "core=0:0",
            "--no-healthcheck", "--log-driver", "none", "--restart", "no", image_id,
        )
        ident = created.decode("ascii").strip()
        if not re.fullmatch("[0-9a-f]{64}", ident):
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
        _verify(_inspect(command, env, ident), image_id, network)
        if deadline is not None and time.monotonic() >= deadline:
            raise IngestionError(Issue.PARSER_TIMEOUT)
        try:
            payload = _exchange(command, env, ident, header, blob,
                                output_limit=output_limit, deadline=deadline, before_send=before_send, ready=ready)
        except IngestionError as error:
            if error.code is Issue.PARSER_FAILED:
                state = _inspect(command, env, ident)["State"]
                if state["OOMKilled"] or state["ExitCode"] == 152:
                    raise IngestionError(Issue.RESOURCE_LIMIT) from None
                if state["ExitCode"] == 142:
                    raise IngestionError(Issue.PARSER_TIMEOUT) from None
            raise
        state = _inspect(command, env, ident)["State"]
        if state["Status"] != "exited" or state["ExitCode"] or state["OOMKilled"]:
            raise IngestionError(Issue.PARSER_FAILED)
        completed = True
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
    finally:
        try:
            _control(command, env, "container", "rm", "--force", "--volumes", name)
        except IngestionError:
            if completed:
                raise
    return payload
