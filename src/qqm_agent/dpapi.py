"""Current-user Windows DPAPI, with UI suppressed and field-specific entropy."""

import ctypes
import sys
from ctypes import wintypes
from functools import lru_cache

from .errors import CliError

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    @classmethod
    def from_bytes(cls, value: bytes):
        buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        return cls(len(value), buffer)


@lru_cache(maxsize=1)
def libraries():
    if sys.platform != "win32":
        raise CliError("AUTH_STORAGE_UNAVAILABLE")
    try:
        crypt = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    except OSError:
        raise CliError("AUTH_STORAGE_UNAVAILABLE") from None
    blob = ctypes.POINTER(DataBlob)
    common = [blob, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob]
    crypt.CryptProtectData.argtypes = [blob, wintypes.LPCWSTR, *common]
    crypt.CryptUnprotectData.argtypes = [blob, ctypes.c_void_p, *common]
    crypt.CryptProtectData.restype = crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    return crypt, kernel


def crypt_data(value: bytes, purpose: str, *, protect: bool) -> bytes:
    crypt, kernel = libraries()
    data = DataBlob.from_bytes(value)
    entropy = DataBlob.from_bytes(("qqmusic-agent:auth:v1:" + purpose).encode("ascii"))
    result = DataBlob()
    operation = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    try:
        if not operation(ctypes.byref(data), None, ctypes.byref(entropy), None, None,
                         CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result)):
            raise CliError("AUTH_STORAGE_ERROR")
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        if result.pbData:
            ctypes.memset(result.pbData, 0, result.cbData)
            kernel.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))
        if protect:
            ctypes.memset(data.pbData, 0, data.cbData)


def seal(value: bytes, purpose: str) -> bytes:
    return crypt_data(value, purpose, protect=True)


def unseal(value: bytes, purpose: str) -> bytes:
    return crypt_data(value, purpose, protect=False)
