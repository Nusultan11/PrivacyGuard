"""Worker-side Linux checks and an additional syscall filter, before input."""

import ctypes
import errno
import os
import platform
import resource
import signal
import socket
import stat
from pathlib import Path


from ._parser_protocol import CPU_SECONDS, MEMORY_LIMIT, WALL_SECONDS


class _Instruction(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
        ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint),
    ]


class _Program(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(_Instruction))]


def _restrict_syscalls() -> None:
    # Native audit architecture and syscall numbers from Linux UAPI. An alternate
    # ABI (including x32 on amd64) is rejected before the number is matched.
    architectures = {
        "x86_64": (0xC000003E, (41, 42, 53, 56, 57, 58, 59, 322)),
        "aarch64": (0xC00000B7, (198, 199, 203, 220, 221, 281)),
    }
    architecture, calls = architectures[platform.machine()]
    deny = 0x00050000 | errno.EPERM
    code = [
        (0x20, 0, 0, 4),             # Load seccomp_data.arch.
        (0x15, 1, 0, architecture),  # Require the native ABI.
        (0x06, 0, 0, 0x80000000),
        (0x20, 0, 0, 0),             # Load seccomp_data.nr.
        (0x35, 0, 1, 0x40000000),
        (0x06, 0, 0, deny),
    ]
    for call in (*calls, 425, 426, 427, 435):  # io_uring and clone3
        code.extend(((0x15, 0, 1, call), (0x06, 0, 0, deny)))
    code.append((0x06, 0, 0, 0x7FFF0000))
    instructions = (_Instruction * len(code))(*(_Instruction(*item) for item in code))
    program = _Program(len(code), instructions)
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    prctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong)
    if prctl(22, 2, ctypes.byref(program), 0, 0) != 0:  # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise RuntimeError


def verify_isolation(*, networked: bool = False) -> None:
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    if (
        os.getpid() != 1 or os.getuid() != 65534 or os.getgid() != 65534
        or status["NoNewPrivs"].strip() != "1" or status["Seccomp"].strip() != "2"
        or any(int(status[key], 16) for key in ("CapEff", "CapPrm", "CapBnd", "CapInh", "CapAmb"))
    ):
        raise RuntimeError
    root = next(line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()
                if line.split()[4] == "/")
    if "ro" not in root[5].split(","):
        raise RuntimeError
    if set(os.listdir("/sys/class/net")) != ({"lo", "eth0"} if networked else {"lo"}):
        raise RuntimeError
    if Path("/var/run/docker.sock").exists() or os.access("/tmp", os.W_OK):
        raise RuntimeError
    cgroup = Path("/sys/fs/cgroup")
    if (
        (cgroup / "memory.max").read_text().strip() != str(MEMORY_LIMIT)
        or (cgroup / "memory.swap.max").read_text().strip() != "0"
        or (cgroup / "pids.max").read_text().strip() != "1"
        or (cgroup / "cpu.max").read_text().split() != ["100000", "100000"]
    ):
        raise RuntimeError
    if sorted(int(fd) for fd in os.listdir("/proc/self/fd")) != [0, 1, 2, 3]:
        raise RuntimeError
    for fd in (0, 1, 2):
        if not (stat.S_ISFIFO(os.fstat(fd).st_mode) or stat.S_ISCHR(os.fstat(fd).st_mode)):
            raise RuntimeError
    if not stat.S_ISFIFO(os.fstat(0).st_mode) or not stat.S_ISFIFO(os.fstat(1).st_mode):
        raise RuntimeError
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS + 1))
    signal.alarm(WALL_SECONDS)
    if not networked:
        seal_network()


def seal_network() -> None:
    _restrict_syscalls()
    for family in (socket.AF_INET, socket.AF_INET6, socket.AF_UNIX, socket.AF_VSOCK):
        try:
            channel = socket.socket(family)
        except PermissionError as error:
            if error.errno != errno.EPERM:
                raise RuntimeError from None
        else:
            channel.close()
            raise RuntimeError
