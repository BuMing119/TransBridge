# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a single launch's binary credential. No account credentials or fallback store."""

import ctypes
from ctypes import wintypes
import os
from struct import Struct

from ._pipe import validate_launch_id

CRED_TYPE_GENERIC = 1
CRED_PERSIST_SESSION = 1
ERROR_NOT_FOUND = 1168
SECRET_SIZE = 32
LAUNCH_BLOB = Struct(f"!d{SECRET_SIZE}s")


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def target(launch_id: str) -> str:
    validate_launch_id(launch_id)
    return f"TransBridge.Workbench:{launch_id}"


def credential_api():
    if os.name != "nt":
        raise OSError("Workbench credentials require Windows")
    return ctypes.WinDLL("advapi32.dll", use_last_error=True)


def read(launch_id: str) -> tuple[float, bytes]:
    name = target(launch_id)
    api = credential_api()
    pointer = ctypes.POINTER(Credential)()
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(type(pointer))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    if not api.CredReadW(name, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            raise FileNotFoundError("Workbench credential unavailable. Start a new connection.")
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = pointer.contents
        if (
            entry.Persist != CRED_PERSIST_SESSION
            or entry.CredentialBlobSize != LAUNCH_BLOB.size
            or not entry.CredentialBlob
        ):
            raise PermissionError("Invalid workbench credential")
        return LAUNCH_BLOB.unpack(ctypes.string_at(entry.CredentialBlob, LAUNCH_BLOB.size))
    finally:
        api.CredFree(pointer)
