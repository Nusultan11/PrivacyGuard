"""OS-backed key storage for the trusted PrivacyGuard Core."""

import ctypes
import os
import tempfile
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Protocol
from uuid import UUID


class KeyStore(Protocol):
    """Store independent 32-byte keys durably. Version 0 is the index/authority root.

    `create` is idempotent and never replaces a previously provisioned key.
    `load` fails if its key is unavailable. Implementations must never log keys.
    """

    def create(self, vault_id: UUID, version: int) -> bytes: ...

    def load(self, vault_id: UUID, version: int) -> bytes: ...


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, entropy: bytes, *, protect: bool) -> bytes:
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    transform = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    blob_ptr = ctypes.POINTER(_Blob)
    transform.argtypes = [blob_ptr, ctypes.c_void_p, blob_ptr, ctypes.c_void_p,
                          ctypes.c_void_p, wintypes.DWORD, blob_ptr]
    transform.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    extra = (ctypes.c_ubyte * len(entropy)).from_buffer_copy(entropy)
    output = _Blob()
    try:
        # UI forbidden, user binding (CRYPTPROTECT_LOCAL_MACHINE is unset).
        if not transform(_Blob(len(source), source), None, _Blob(len(extra), extra),
                         None, None, 1, ctypes.byref(output)):
            raise OSError("KEY_UNAVAILABLE")
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(source, 0, len(source))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            kernel.LocalFree(output.data)


def dpapi_sealer(entropy: bytes) -> tuple[Callable[[bytes], bytes], Callable[[bytes], bytes]]:
    """Seal and unseal functions bound to the current Windows account and `entropy`."""
    return (lambda data: _dpapi(data, entropy, protect=True)), (lambda data: _dpapi(data, entropy, protect=False))


class WindowsKeyStore:
    """User-bound DPAPI envelopes in a pre-provisioned, service-private directory."""

    def __init__(self, directory: Path) -> None:
        if os.name != "nt" or not Path(directory).is_dir():
            raise OSError("KEY_UNAVAILABLE")
        self._directory = Path(directory).resolve(strict=True)

    def _location(self, vault_id: UUID, version: int) -> tuple[Path, bytes]:
        if type(vault_id) is not UUID or type(version) is not int or not 0 <= version < 2**63:
            raise OSError("KEY_UNAVAILABLE")
        name = f"{vault_id.hex}.{version}.dpapi"
        return self._directory / name, b"PrivacyGuard Vault v1\0" + name.encode("ascii")

    def load(self, vault_id: UUID, version: int) -> bytes:
        path, entropy = self._location(vault_id, version)
        try:
            with path.open("rb") as stream:
                envelope = stream.read(16_385)
            if not 0 < len(envelope) <= 16_384:
                raise OSError
            key = _dpapi(envelope, entropy, protect=False)
            if len(key) != 32:
                raise OSError
            return key
        except OSError:
            pass
        raise OSError("KEY_UNAVAILABLE")

    def create(self, vault_id: UUID, version: int) -> bytes:
        path, entropy = self._location(vault_id, version)
        try:
            if not path.exists():
                self._publish(path, _dpapi(os.urandom(32), entropy, protect=True))
            return self.load(vault_id, version)
        except OSError:
            pass
        raise OSError("KEY_UNAVAILABLE")

    @staticmethod
    def _publish(path: Path, envelope: bytes) -> None:
        # Only the protected envelope is ever written, including on interruption.
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        move.restype = wintypes.BOOL
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as stream:
            staging = Path(stream.name)
        try:
            with staging.open("wb") as stream:
                stream.write(envelope)
                stream.flush()
                os.fsync(stream.fileno())
            # MOVEFILE_WRITE_THROUGH, without MOVEFILE_REPLACE_EXISTING.
            if not move(str(staging), str(path), 8) and ctypes.get_last_error() not in (80, 183):
                raise OSError
        finally:
            staging.unlink(missing_ok=True)
