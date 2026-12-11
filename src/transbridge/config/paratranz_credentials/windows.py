# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import os

from transbridge.application.security import SecretValue

from .contract import CredentialRef, CredentialStorageError, SecretStoreCapability


class WindowsCredentialStore:
    """Windows Credential Manager adapter implemented with the platform API."""

    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self) -> None:
        self._available = os.name == "nt"

    @property
    def capability(self) -> SecretStoreCapability:
        return SecretStoreCapability(self._available, self._available)

    @staticmethod
    def _api():
        if os.name != "nt":
            raise CredentialStorageError("Windows Credential Manager is unavailable")
        import ctypes

        return ctypes, ctypes.WinDLL("Advapi32.dll", use_last_error=True)

    def get(self, reference: CredentialRef) -> SecretValue | None:
        if not self._available:
            return None
        ctypes, api = self._api()
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        pointer = ctypes.POINTER(Credential)()
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        api.CredReadW.restype = wintypes.BOOL
        if not api.CredReadW(reference.target_name, self._CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == 1168:  # ERROR_NOT_FOUND
                return None
            raise CredentialStorageError("secure credential read failed")
        try:
            record = pointer.contents
            raw = ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize)
            return SecretValue(raw.decode("utf-16-le")) if raw else None
        except (UnicodeDecodeError, ValueError) as exc:
            raise CredentialStorageError("secure credential data is invalid") from exc
        finally:
            api.CredFree(pointer)

    def set(self, reference: CredentialRef, value: SecretValue) -> None:
        ctypes, api = self._api()
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        raw = value._reveal_for_request().encode("utf-16-le")
        blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        credential = Credential(
            0,
            self._CRED_TYPE_GENERIC,
            reference.target_name,
            None,
            wintypes.FILETIME(),
            len(raw),
            ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte)),
            self._CRED_PERSIST_LOCAL_MACHINE,
            0,
            None,
            None,
            reference.account,
        )
        api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        if not api.CredWriteW(ctypes.byref(credential), 0):
            raise CredentialStorageError("secure credential write failed")

    def delete(self, reference: CredentialRef) -> None:
        ctypes, api = self._api()
        from ctypes import wintypes

        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        if not api.CredDeleteW(reference.target_name, self._CRED_TYPE_GENERIC, 0):
            if ctypes.get_last_error() != 1168:
                raise CredentialStorageError("secure credential delete failed")
