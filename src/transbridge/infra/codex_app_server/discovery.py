# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find installed Codex executables without invoking a shell or querying a running chat."""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path
import sys

_LOG = logging.getLogger(__name__)
_PACKAGE_FAMILY = "OpenAI.Codex_2p2nqsd0c76g0"
_INSUFFICIENT_BUFFER = 122


def _windows_package_roots() -> tuple[Path, ...]:
    """Resolve the current user's registered MSIX even outside a Codex terminal."""
    kernel = ctypes.WinDLL("kernel32")
    packages = kernel.GetPackagesByPackageFamily
    package_path = kernel.GetPackagePathByFullName
    size_ptr = ctypes.POINTER(ctypes.c_uint32)
    text = ctypes.c_wchar_p
    packages.argtypes = [text, size_ptr, ctypes.POINTER(text), size_ptr, text]
    package_path.argtypes = [text, size_ptr, text]
    count = ctypes.c_uint32()
    length = ctypes.c_uint32()
    status = packages(_PACKAGE_FAMILY, count, None, length, None)
    if status == 0 and not count.value:
        return ()
    if status != _INSUFFICIENT_BUFFER:
        raise ctypes.WinError(status)
    names = (text * count.value)()
    buffer = ctypes.create_unicode_buffer(length.value)
    if status := packages(_PACKAGE_FAMILY, count, names, length, buffer):
        raise ctypes.WinError(status)
    roots = []
    for name in names[: count.value]:
        size = ctypes.c_uint32()
        status = package_path(name, size, None)
        if status != _INSUFFICIENT_BUFFER:
            _LOG.debug("Cannot query Codex package path length (Windows error %d)", status)
            continue
        path = ctypes.create_unicode_buffer(size.value)
        if status := package_path(name, size, path):
            _LOG.debug("Cannot resolve Codex package path (Windows error %d)", status)
            continue
        roots.append(Path(path.value))
    return tuple(roots)


def _desktop_directories() -> tuple[Path, ...]:
    if sys.platform == "win32":
        try:
            return tuple(root / "app/resources" for root in _windows_package_roots())
        except (AttributeError, OSError) as exc:
            _LOG.debug("Codex package lookup unavailable, checking PATH: %s", exc)
    if sys.platform == "darwin":
        return tuple(base / "Applications/Codex.app/Contents/Resources" for base in (Path("/"), Path.home()))
    return ()


def _bundled_directory(directory: Path) -> bool:
    # A running desktop app can supply its resources directory on PATH even
    # when the system's package query is unavailable.
    if sys.platform == "win32":
        return directory.match("WindowsApps/OpenAI.Codex_*/app/resources")
    return sys.platform == "darwin" and directory.match("Codex.app/Contents/Resources")


def cli_candidates() -> tuple[str, ...]:
    """Return absolute desktop CLIs first, retaining PATH order for standalone CLIs."""
    desktop = list(_desktop_directories())
    standalone = []
    for item in os.get_exec_path():
        directory = Path(item.strip('"'))
        if directory.is_absolute():
            (desktop if _bundled_directory(directory) else standalone).append(directory)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        standalone.append(Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin")

    executable = "codex.exe" if sys.platform == "win32" else "codex"
    cwd = Path.cwd().resolve()
    candidates: dict[Path, str] = {}
    for directory in (*desktop, *standalone):
        path = directory / executable
        try:
            if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
                continue
            if directory.resolve() == cwd:
                continue
            resolved = path.resolve()
        except (OSError, RuntimeError) as exc:
            _LOG.debug("Skipping inaccessible Codex candidate: %s", exc)
            continue
        if resolved.parent != cwd:
            candidates.setdefault(resolved, str(path))
    return tuple(candidates.values())
