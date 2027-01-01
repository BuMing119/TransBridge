# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find exactly one named launch, independently of the script's working directory."""

import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import stat
import time

from . import _credentials
from ._pipe import pipe_name, validate_launch_id
from .protocol import VERSION


def _local_data() -> Path:
    if os.name != "nt":
        raise OSError("Workbench discovery requires Windows")
    # Ask Windows for the user's LocalAppData, not a path supplied by a workspace.
    get_folder = ctypes.WinDLL("shell32").SHGetFolderPathW
    get_folder.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
    get_folder.restype = ctypes.HRESULT
    folder = ctypes.create_unicode_buffer(260)
    if get_folder(None, 0x001C, None, 0, folder) != 0:  # CSIDL_LOCAL_APPDATA
        raise OSError("Windows local application data is unavailable")
    return Path(folder.value).resolve(strict=True)


def _require_local_volume(root: Path) -> None:
    if not root.is_absolute() or len(root.drive) != 2:
        raise PermissionError("Local workbench discovery directory required")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    api.GetDriveTypeW.restype = wintypes.UINT
    if api.GetDriveTypeW(root.anchor) != 3:  # DRIVE_FIXED
        raise PermissionError("Local workbench discovery volume required")
    flags = wintypes.DWORD()
    api.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPDWORD,
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    api.GetVolumeInformationW.restype = wintypes.BOOL
    if not api.GetVolumeInformationW(root.anchor, None, 0, None, None, ctypes.byref(flags), None, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    if not flags.value & 0x00000008:  # FILE_PERSISTENT_ACLS
        raise PermissionError("Workbench discovery requires Windows access control lists")


def record_path(launch_id: str) -> Path:
    validate_launch_id(launch_id)
    root = _local_data()
    _require_local_volume(root)
    path = root
    for name in ("TransBridge", "workbench-api", launch_id, "endpoint.json"):
        path /= name
        try:
            attributes = path.lstat().st_file_attributes
        except FileNotFoundError:
            continue
        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise PermissionError("Redirected workbench discovery path")
    return path


def record(launch_id: str, expires_at: float) -> bytes:
    return json.dumps(
        {"endpoint": pipe_name(launch_id), "protocol": VERSION[0], "expires_at": float(expires_at)}, allow_nan=False
    ).encode("ascii")


def resolve(launch_id: str) -> bytes:
    """Verify all metadata against the local endpoint and protected expiry."""
    with record_path(launch_id).open("rb") as stream:
        data = stream.read(1024)
    expires_at, secret = _credentials.read(launch_id)
    if not math.isfinite(expires_at) or expires_at <= time.time():
        raise PermissionError("Workbench launch expired. Start a new connection.")
    if data != record(launch_id, expires_at):
        raise ValueError("Invalid or incompatible workbench discovery record")
    return secret
