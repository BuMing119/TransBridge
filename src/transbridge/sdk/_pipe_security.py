# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Current process token and non-inheritable Win32 security attributes."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os


class SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", wintypes.LPVOID),
        ("bInheritHandle", wintypes.BOOL),
    ]


_AttributesPtr = ctypes.POINTER(SecurityAttributes)


if os.name == "nt":
    import _winapi

    _security = ctypes.WinDLL("advapi32", use_last_error=True)
    _security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.PHANDLE]
    _security.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPDWORD,
    ]
    _security.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    _security.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        wintypes.LPDWORD,
    ]
    _free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    _free.argtypes = [wintypes.HLOCAL]
    _free.restype = wintypes.HLOCAL


def current_user_sid() -> str:
    """Use TokenUser, not an account name supplied by the process environment."""
    if os.name != "nt":
        raise OSError("Windows access token required")
    token = wintypes.HANDLE()
    if not _security.OpenProcessToken(_winapi.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        token_user = 1
        _security.GetTokenInformation(token, token_user, None, 0, ctypes.byref(size))
        if ctypes.get_last_error() != 122:  # ERROR_INSUFFICIENT_BUFFER
            raise ctypes.WinError(ctypes.get_last_error())
        user = ctypes.create_string_buffer(size.value)
        if not _security.GetTokenInformation(token, token_user, user, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        # TOKEN_USER begins with SID_AND_ATTRIBUTES, whose first field is PSID.
        sid = wintypes.LPVOID.from_buffer(user)
        value = wintypes.LPWSTR()
        if not _security.ConvertSidToStringSidW(sid, ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return value.value
        finally:
            _free(value)
    finally:
        _winapi.CloseHandle(token.value)


@contextmanager
def security_attributes(sddl: str) -> Iterator[_AttributesPtr]:
    if os.name != "nt":
        raise OSError("Windows security descriptor required")
    descriptor = wintypes.LPVOID()
    if not _security.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield ctypes.pointer(SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False))
    finally:
        _free(descriptor)
