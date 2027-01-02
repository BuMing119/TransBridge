# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Publish and retire a workbench session's private discovery record on Windows."""

import ctypes
from ctypes import wintypes
from pathlib import Path

from transbridge.sdk import _credentials, _discovery
from transbridge.sdk._pipe import validate_launch_id, validate_secret
from transbridge.sdk._pipe_security import SecurityAttributes, current_user_sid, security_attributes


def _create_private_directory(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    create_directory = ctypes.WinDLL("kernel32", use_last_error=True).CreateDirectoryW
    create_directory.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SecurityAttributes)]
    create_directory.restype = wintypes.BOOL
    # Do not inherit rights from an existing, possibly more permissive parent.
    with security_attributes(f"D:P(A;OICI;FA;;;{current_user_sid()})") as attributes:
        if not create_directory(str(path), attributes):
            raise ctypes.WinError(ctypes.get_last_error())


def _store(launch_id: str, secret: bytes) -> None:
    api = _credentials.credential_api()
    try:
        _credentials.read(launch_id)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError("Workbench credential already registered")
    blob = ctypes.create_string_buffer(secret, len(secret))
    entry = _credentials.Credential(
        Type=_credentials.CRED_TYPE_GENERIC,
        TargetName=_credentials.target(launch_id),
        CredentialBlobSize=len(secret),
        CredentialBlob=ctypes.addressof(blob),
        Persist=_credentials.CRED_PERSIST_SESSION,
    )
    api.CredWriteW.argtypes = [ctypes.POINTER(_credentials.Credential), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    if not api.CredWriteW(ctypes.byref(entry), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def publish(launch_id: str, secret: bytes, *, window: bool = False, owner: str | None = None) -> None:
    """Reserve this launch exclusively. A failed publication leaves no usable record."""
    validate_secret(secret)
    if owner is not None:
        validate_launch_id(owner)
    path = _discovery.record_path(launch_id, window=window)
    data = _discovery.record(launch_id)
    _create_private_directory(path.parent)
    pending = path.with_suffix(".pending")
    try:
        if owner is not None:
            # Keep the wake route beside this launch, out of the shared workspace.
            with path.with_name("window").open("xb") as stream:
                stream.write(owner.encode("ascii"))
        # Discovery can run concurrently with startup. Never advertise a partial JSON frame.
        with pending.open("xb") as stream:
            stream.write(data)
        pending.rename(path)
        _store(launch_id, secret)
    except BaseException:
        if owner is not None:
            path.with_name("window").unlink(missing_ok=True)
        pending.unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        path.parent.rmdir()
        raise


def revoke(launch_id: str, *, window: bool = False) -> None:
    """Retire the credential even if the discovery file has already disappeared."""
    name = _credentials.target(launch_id)
    try:
        api = _credentials.credential_api()
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        if not api.CredDeleteW(name, _credentials.CRED_TYPE_GENERIC, 0):
            if ctypes.get_last_error() != _credentials.ERROR_NOT_FOUND:
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        path = _discovery.record_path(launch_id, window=window)
        path.unlink(missing_ok=True)
        if not window:
            path.with_name("window").unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except FileNotFoundError:
            pass
