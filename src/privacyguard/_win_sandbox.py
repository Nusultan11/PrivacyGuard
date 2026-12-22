"""Windows AppContainer worker: no capabilities, no network, no user files, Job limits.

The worker runs from a private runtime directory that the installer grants to a
dedicated AppContainer SID. Input and output use two anonymous pipes. The parent
verifies the child token and Job limits before any document byte is written.
"""

import ctypes
import itertools
import os
import queue
import threading
import time
from ctypes import wintypes
from pathlib import Path

from ._parser_protocol import CPU_SECONDS, MEMORY_LIMIT, READY, WALL_SECONDS
from .document_ir import MAX_OUTPUT, IngestionError, Issue


CONTAINER_NAME = "PrivacyGuard.DocumentWorker"
_ALREADY_EXISTS = 0x800700B7 - 2**32
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_ATTR_HANDLE_LIST = 0x00020002
_ATTR_SECURITY_CAPABILITIES = 0x00020009
_ATTR_JOB_LIST = 0x0002000D
_HANDLE_FLAG_INHERIT = 1
_TOKEN_QUERY = 0x0008
_TOKEN_IS_APP_CONTAINER = 29
_TOKEN_CAPABILITIES = 30
_JOB_EXTENDED = 9
_JOB_UI = 4
_LIMIT_PROCESS_TIME = 0x2
_LIMIT_ACTIVE_PROCESS = 0x8
_LIMIT_PROCESS_MEMORY = 0x100
_LIMIT_DIE_ON_UNHANDLED = 0x400
_LIMIT_KILL_ON_CLOSE = 0x2000
LIMIT_FLAGS = (_LIMIT_PROCESS_TIME | _LIMIT_ACTIVE_PROCESS | _LIMIT_PROCESS_MEMORY
               | _LIMIT_DIE_ON_UNHANDLED | _LIMIT_KILL_ON_CLOSE)
_UI_ALL = 0xFF
# Windows needs these to start a process. They carry no document or user data.
ENV_NAMES = ("SystemRoot", "LOCALAPPDATA")
_WORKER_ENV = frozenset({"SYSTEMROOT", "LOCALAPPDATA", "TEMP", "TMP"})
_STARTING = threading.Lock()
_DESKTOP_SEQ = itertools.count(1)
# Minimal desktop rights needed for user32.dll initialization inside an AppContainer child:
# READ_CONTROL | DESKTOP_READOBJECTS | DESKTOP_CREATEWINDOW | DESKTOP_WRITEOBJECTS | DESKTOP_ENUMERATE.
_DESKTOP_AC_RIGHTS = 0x000200C3
_DESKTOP_ALL = 0x000F01FF


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.c_void_p),
        ("CapabilityCount", wintypes.DWORD), ("Reserved", wintypes.DWORD),
    ]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
    ]


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_CACHED_API = None
_CACHED_USER32 = None
_CACHED_SID = None
_CACHED_SID_STR = None


def _api():
    global _CACHED_API
    if _CACHED_API is not None:
        return _CACHED_API
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel32.QueryInformationJobObject.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    kernel32.ResumeThread.argtypes = (wintypes.HANDLE,)
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CreatePipe.argtypes = (
        ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD)
    kernel32.SetHandleInformation.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)
    kernel32.InitializeProcThreadAttributeList.argtypes = (
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t))
    kernel32.UpdateProcThreadAttribute.argtypes = (
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_void_p)
    kernel32.DeleteProcThreadAttributeList.argtypes = (ctypes.c_void_p,)
    kernel32.CreateProcessW.argtypes = (
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
        wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
    kernel32.LocalFree.argtypes = (ctypes.c_void_p,)
    advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    advapi32.GetTokenInformation.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    advapi32.ConvertSidToStringSidW.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR))
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG))
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    advapi32.FreeSid.argtypes = (ctypes.c_void_p,)
    userenv.CreateAppContainerProfile.argtypes = (
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p))
    userenv.CreateAppContainerProfile.restype = ctypes.c_long
    userenv.DeriveAppContainerSidFromAppContainerName.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p))
    userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    _CACHED_API = (kernel32, advapi32, userenv)
    return _CACHED_API


def _user32():
    global _CACHED_USER32
    if _CACHED_USER32 is not None:
        return _CACHED_USER32
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateDesktopW.argtypes = (
        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    user32.CreateDesktopW.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
    user32.CloseDesktop.restype = wintypes.BOOL
    _CACHED_USER32 = user32
    return user32


def _cached_sid(kernel32, advapi32, userenv) -> tuple[ctypes.c_void_p, str]:
    """Process-lifetime cached AppContainer SID and SDDL string (caller holds `_STARTING`)."""
    global _CACHED_SID, _CACHED_SID_STR
    if _CACHED_SID is None:
        sid = _container_sid(userenv)
        try:
            sid_text = _sid_string(kernel32, advapi32, sid)
        except OSError:
            advapi32.FreeSid(sid)
            raise
        _CACHED_SID, _CACHED_SID_STR = sid, sid_text
    return _CACHED_SID, _CACHED_SID_STR


def _container_sid(userenv) -> ctypes.c_void_p:
    sid = ctypes.c_void_p()
    result = userenv.CreateAppContainerProfile(
        CONTAINER_NAME, "PrivacyGuard document worker", "Isolated document extraction",
        None, 0, ctypes.byref(sid))
    if result == _ALREADY_EXISTS:
        result = userenv.DeriveAppContainerSidFromAppContainerName(CONTAINER_NAME, ctypes.byref(sid))
    if result != 0 or not sid.value:
        raise OSError
    return sid


def _sid_string(kernel32, advapi32, sid) -> str:
    text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise OSError
    try:
        return text.value
    finally:
        kernel32.LocalFree(text)


def _create_worker_desktop(kernel32, advapi32, sid_text: str) -> tuple[wintypes.HANDLE | None, str | None]:
    """Create a dedicated empty desktop for one AppContainer worker (defense-in-depth for SR-02).

    A worker never shares the user's interactive desktop, and DLLs that link user32.dll
    (such as Python's _ctypes and OpenSSL's libcrypto) initialize reliably even when the
    caller runs on a restricted or non-default desktop whose DACL excludes AppContainers.
    """
    try:
        user32 = _user32()
        sddl = f"D:(A;;GA;;;OW)(A;;0x{_DESKTOP_AC_RIGHTS:08X};;;{sid_text})"
        sd = ctypes.c_void_p()
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
            return None, None
        try:
            sa = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)
            name = f"PrivacyGuard.Worker.{os.getpid()}.{next(_DESKTOP_SEQ)}"
            handle = user32.CreateDesktopW(name, None, None, 0, _DESKTOP_ALL, ctypes.byref(sa))
            return (handle, name) if handle else (None, None)
        finally:
            kernel32.LocalFree(sd)
    except OSError:
        return None, None


def _close_desktop(handle) -> None:
    if not handle:
        return
    try:
        _user32().CloseDesktop(handle)
    except OSError:
        pass


def container_sid_string() -> str:
    """The SID the installer grants read and execute on the private runtime."""
    kernel32, advapi32, userenv = _api()
    sid = _container_sid(userenv)
    try:
        return _sid_string(kernel32, advapi32, sid)
    finally:
        advapi32.FreeSid(sid)


def _token_dword(advapi32, token, kind: int) -> int:
    value = wintypes.DWORD()
    size = wintypes.DWORD()
    if not advapi32.GetTokenInformation(token, kind, ctypes.byref(value), 4, ctypes.byref(size)):
        raise OSError
    return value.value


def _token_capability_count(advapi32, token) -> int:
    buffer = ctypes.create_string_buffer(4096)
    size = wintypes.DWORD()
    if not advapi32.GetTokenInformation(token, _TOKEN_CAPABILITIES, buffer, len(buffer), ctypes.byref(size)):
        raise OSError
    return ctypes.c_uint32.from_buffer(buffer).value


def _job_limits(kernel32, job) -> _ExtendedLimits:
    info = _ExtendedLimits()
    if not kernel32.QueryInformationJobObject(job, _JOB_EXTENDED, ctypes.byref(info), ctypes.sizeof(info), None):
        raise OSError
    return info


def limits_valid(info: _ExtendedLimits) -> bool:
    basic = info.BasicLimitInformation
    return (
        basic.LimitFlags & LIMIT_FLAGS == LIMIT_FLAGS and basic.ActiveProcessLimit == 1
        and info.ProcessMemoryLimit == MEMORY_LIMIT
        and basic.PerProcessUserTimeLimit == CPU_SECONDS * 10_000_000
    )


def verify_worker_isolation() -> None:
    """Worker-side check: an AppContainer token without capabilities, inside the limited Job."""
    kernel32, advapi32, _ = _api()
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise RuntimeError
    try:
        if _token_dword(advapi32, token, _TOKEN_IS_APP_CONTAINER) != 1:
            raise RuntimeError
        if _token_capability_count(advapi32, token) != 0:
            raise RuntimeError
    finally:
        kernel32.CloseHandle(token)
    inside = wintypes.BOOL()
    if not kernel32.IsProcessInJob(kernel32.GetCurrentProcess(), None, ctypes.byref(inside)) or not inside:
        raise RuntimeError
    if not limits_valid(_job_limits(kernel32, None)):
        raise RuntimeError
    # Windows redirects the profile variables into the container's private folder.
    private = os.environ.get("LOCALAPPDATA", "").lower()
    if (not {name.upper() for name in os.environ} <= _WORKER_ENV
            or not private.endswith(rf"\packages\{CONTAINER_NAME.lower()}\ac")):
        raise RuntimeError


def _pipe(kernel32, child_reads: bool):
    attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
    read, write = wintypes.HANDLE(), wintypes.HANDLE()
    if not kernel32.CreatePipe(ctypes.byref(read), ctypes.byref(write), ctypes.byref(attributes), 0):
        raise OSError
    parent = write if child_reads else read
    if not kernel32.SetHandleInformation(parent, _HANDLE_FLAG_INHERIT, 0):
        kernel32.CloseHandle(read)
        kernel32.CloseHandle(write)
        raise OSError
    return read, write


def _pipe_stream(handles: list, handle, mode: str, flags: int):
    import msvcrt

    fd = msvcrt.open_osfhandle(handle.value, flags)
    handles.remove(handle)
    try:
        return os.fdopen(fd, mode)
    except OSError:
        os.close(fd)
        raise


def run_contained(runtime: Path, module_args: list[str], header: bytes, blob: bytes, *,
                  output_limit: int = MAX_OUTPUT, ready: bytes = READY) -> bytes:
    """Run `python -I -B -S <bootstrap>` from the runtime in the AppContainer and exchange once."""
    if os.name != "nt":
        raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
    # Creating the container profile and the suspended process is serialized: two jobs starting
    # workers at the same moment made one of these calls fail (SANDBOX_UNAVAILABLE). The
    # exchange with a started worker stays concurrent.
    with _STARTING:
        try:
            kernel32, advapi32, userenv = _api()
            python = runtime / "python.exe"
            if not python.is_file():
                raise OSError
            sid, sid_text = _cached_sid(kernel32, advapi32, userenv)
        except OSError:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
        handles: list = []
        job = process = thread = desktop = None
        attribute_list = None
        try:
            desktop, desktop_name = _create_worker_desktop(kernel32, advapi32, sid_text)
            if not desktop or not desktop_name:
                # Fail closed (SR-02): never silently fall back to the user's interactive desktop.
                raise OSError
            child_in, parent_in = _pipe(kernel32, child_reads=True)
            handles.extend((child_in, parent_in))
            parent_out, child_out = _pipe(kernel32, child_reads=False)
            handles.extend((parent_out, child_out))
            nul_attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
            child_err = kernel32.CreateFileW("NUL", 0x40000000, 3, ctypes.byref(nul_attributes), 3, 0, None)
            if child_err in (None, wintypes.HANDLE(-1).value):
                raise OSError
            child_err = wintypes.HANDLE(child_err)
            handles.append(child_err)

            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                raise OSError
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = LIMIT_FLAGS
            limits.BasicLimitInformation.ActiveProcessLimit = 1
            limits.BasicLimitInformation.PerProcessUserTimeLimit = CPU_SECONDS * 10_000_000
            limits.ProcessMemoryLimit = MEMORY_LIMIT
            ui = wintypes.DWORD(_UI_ALL)
            if (
                not kernel32.SetInformationJobObject(job, _JOB_EXTENDED, ctypes.byref(limits), ctypes.sizeof(limits))
                or not kernel32.SetInformationJobObject(job, _JOB_UI, ctypes.byref(ui), ctypes.sizeof(ui))
            ):
                raise OSError
            # The process is created inside its Job. Assigned afterwards, it stayed suspended for ever
            # when this process was killed between the two calls.
            jobs = (wintypes.HANDLE * 1)(job)
            capabilities = _SecurityCapabilities(sid, None, 0, 0)
            inherit = (wintypes.HANDLE * 3)(child_in, child_out, child_err)
            size = ctypes.c_size_t()
            kernel32.InitializeProcThreadAttributeList(None, 3, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not kernel32.InitializeProcThreadAttributeList(buffer, 3, 0, ctypes.byref(size)):
                raise OSError
            attribute_list = buffer
            for attribute, value, length in (
                (_ATTR_SECURITY_CAPABILITIES, ctypes.byref(capabilities), ctypes.sizeof(capabilities)),
                (_ATTR_HANDLE_LIST, inherit, ctypes.sizeof(inherit)),
                (_ATTR_JOB_LIST, jobs, ctypes.sizeof(jobs)),
            ):
                if not kernel32.UpdateProcThreadAttribute(attribute_list, 0, attribute, value, length, None, None):
                    raise OSError
            startup = _StartupInfoEx()
            startup.StartupInfo.cb = ctypes.sizeof(_StartupInfoEx)
            if desktop_name:
                startup.StartupInfo.lpDesktop = desktop_name
            startup.StartupInfo.dwFlags = 0x100  # STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput = child_in
            startup.StartupInfo.hStdOutput = child_out
            startup.StartupInfo.hStdError = child_err
            startup.lpAttributeList = ctypes.cast(attribute_list, ctypes.c_void_p)
            block = "".join(f"{name}={os.environ[name]}\0" for name in ENV_NAMES if name in os.environ) + "\0"
            environment = (ctypes.c_wchar * len(block))(*block)
            command = ctypes.create_unicode_buffer(
                " ".join(f'"{part}"' for part in (str(python), "-I", "-B", *module_args)))
            information = _ProcessInformation()
            if not kernel32.CreateProcessW(
                str(python), command, None, None, True,
                _EXTENDED_STARTUPINFO_PRESENT | _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_UNICODE_ENVIRONMENT,
                environment, str(runtime), ctypes.byref(startup), ctypes.byref(information),
            ):
                raise OSError
            process, thread = information.hProcess, information.hThread
            member = wintypes.BOOL()
            if (
                not kernel32.IsProcessInJob(process, job, ctypes.byref(member)) or not member.value
                or not limits_valid(_job_limits(kernel32, job))
            ):
                raise OSError
            token = wintypes.HANDLE()
            if not advapi32.OpenProcessToken(process, _TOKEN_QUERY, ctypes.byref(token)):
                raise OSError
            try:
                if (_token_dword(advapi32, token, _TOKEN_IS_APP_CONTAINER) != 1
                        or _token_capability_count(advapi32, token) != 0):
                    raise OSError
            finally:
                kernel32.CloseHandle(token)
            if kernel32.ResumeThread(thread) == 0xFFFFFFFF:
                raise OSError
            for handle in (child_in, child_out, child_err):
                kernel32.CloseHandle(handle)
                handles.remove(handle)
        except OSError:
            if process:
                kernel32.TerminateProcess(process, 1)
            _close(kernel32, handles, job, process, thread, attribute_list)
            _close_desktop(desktop)
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
    streams = []
    try:
        try:
            streams.append(_pipe_stream(handles, parent_in, "wb", 0))
            streams.append(_pipe_stream(handles, parent_out, "rb", os.O_RDONLY))
        except OSError:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE) from None
        writer, reader = streams
        return _exchange(kernel32, process, reader, writer, header, blob, output_limit, ready)
    finally:
        kernel32.TerminateProcess(process, 1)
        for stream in streams:
            try:
                stream.close()
            except OSError:
                pass
        _close(kernel32, handles, job, process, thread, attribute_list)
        _close_desktop(desktop)


def _close(kernel32, handles, job, process, thread, attribute_list) -> None:
    for handle in handles:
        kernel32.CloseHandle(handle)
    for handle in (thread, process, job):
        if handle:
            kernel32.CloseHandle(handle)
    if attribute_list is not None:
        kernel32.DeleteProcThreadAttributeList(attribute_list)


def _exchange(kernel32, process, reader, writer, header, blob, output_limit, ready) -> bytes:
    deadline = time.monotonic() + WALL_SECONDS + 3
    messages: queue.Queue = queue.Queue()
    sent: queue.Queue[bool] = queue.Queue(maxsize=1)

    def receive() -> None:
        try:
            messages.put(reader.readline(len(ready) + 1))
            messages.put(reader.read(output_limit + 1))
        except OSError:
            messages.put(None)

    def send() -> None:
        try:
            with writer:
                writer.write(header)
                writer.write(blob)
        except OSError:
            sent.put(False)
        else:
            sent.put(True)

    receiver = threading.Thread(target=receive, daemon=True)
    sender = threading.Thread(target=send, daemon=True)
    receiver.start()
    try:
        greeting = messages.get(timeout=max(0, min(15, deadline - time.monotonic())))
        if greeting != ready:
            raise IngestionError(Issue.SANDBOX_UNAVAILABLE)
        sender.start()
        payload = messages.get(timeout=max(0, deadline - time.monotonic()))
        if payload is None:
            raise IngestionError(Issue.PARSER_FAILED)
        if len(payload) > output_limit:
            raise IngestionError(Issue.RESOURCE_LIMIT)
        remaining = max(0, deadline - time.monotonic())
        if kernel32.WaitForSingleObject(process, int(remaining * 1000)) != 0:
            raise IngestionError(Issue.PARSER_TIMEOUT)
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(process, ctypes.byref(code)):
            raise IngestionError(Issue.PARSER_FAILED)
        if code.value or not payload or not sent.get(timeout=max(0, deadline - time.monotonic())):
            # No memory, a stack overflow, or the Job's processor time limit (0xC0000044).
            raise IngestionError(Issue.RESOURCE_LIMIT if code.value in (0xC0000017, 0xC0000044, 0xC00000FD)
                                 else Issue.PARSER_FAILED)
        return payload
    except queue.Empty:
        raise IngestionError(Issue.PARSER_TIMEOUT) from None
