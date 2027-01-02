# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find a desktop window or start the GUI belonging to this isolated SDK installation."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from ._pipe_security import SecurityAttributes, current_user_sid, security_attributes
from .protocol import WorkbenchError

if os.name == "nt":
    import _winapi

_LOG = logging.getLogger(__name__)
_PREFIX = r"Local\TransBridge.Workbench"
_ERROR_ALREADY_EXISTS = 183
_MAX_WAIT_MS = 0xFFFFFFFE  # WaitForSingleObject treats 0xFFFFFFFF as infinite.


def _mutex(role: str) -> tuple[int, bool]:
    # Local\ scopes the name to the logon session. Only this token's user gets access.
    sid = current_user_sid()
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateMutexW
    create.argtypes = [ctypes.POINTER(SecurityAttributes), wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    with security_attributes(f"D:P(A;;GA;;;{sid})") as attributes:
        ctypes.set_last_error(0)
        handle = create(attributes, False, f"{_PREFIX}.{role}.{sid}")
        error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    return handle, error == _ERROR_ALREADY_EXISTS


@contextmanager
def running_window() -> Iterator[None]:
    """Keep a shared presence marker for the GUI lifetime. Never wait for the SDK startup lock here."""
    handle = None
    if os.name == "nt":
        try:
            handle, _ = _mutex("Running")
        except OSError as exc:
            _LOG.warning("Cannot publish desktop presence (%s)", type(exc).__name__)
    try:
        yield
    finally:
        if handle is not None:
            try:
                _winapi.CloseHandle(handle)
            except OSError as exc:
                _LOG.warning("Cannot retire desktop presence (%s)", type(exc).__name__)


def _running() -> bool:
    handle, existed = _mutex("Running")
    _winapi.CloseHandle(handle)
    return existed


def _timeout() -> WorkbenchError:
    return WorkbenchError("STARTUP_TIMEOUT", "等待 TransBridge 工作台就绪超时。")


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise _timeout()
    return remaining


@contextmanager
def _startup_lock(deadline: float) -> Iterator[None]:
    handle, _ = _mutex("Startup")
    try:
        wait_ms = min(_MAX_WAIT_MS, math.ceil(_remaining(deadline) * 1000))
        result = _winapi.WaitForSingleObject(handle, wait_ms)
        if result == _winapi.WAIT_TIMEOUT:
            raise _timeout()
        # A previous script may have exited after starting the GUI. Always rediscover under the lock.
        if result not in (_winapi.WAIT_OBJECT_0, _winapi.WAIT_ABANDONED_0):
            raise OSError("Unable to acquire the desktop startup mutex")
        try:
            yield
        finally:
            release = ctypes.WinDLL("kernel32", use_last_error=True).ReleaseMutex
            release.argtypes = [wintypes.HANDLE]
            release.restype = wintypes.BOOL
            if not release(handle):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _winapi.CloseHandle(handle)


def _gui_command() -> list[str]:
    """Resolve the installed application or this development venv without consulting PATH or the workspace."""
    python = Path(sys.executable)
    directory = python.parent
    package = Path(__file__).parent.parent
    if python.is_absolute() and python.name.casefold() == "python.exe" and python.is_file():
        if (
            directory.name.casefold() == "automation"
            and directory.parent.name.casefold() == "_internal"
            and package == directory / "transbridge"
        ):
            program = directory.parent.parent / "TransBridge.exe"
            if program.is_file():
                return [str(program), "gui"]
        elif (
            directory.name.casefold() == "scripts"
            and (directory.parent / "pyvenv.cfg").is_file()
            and (package / "cli.py").is_file()
        ):
            program = directory / "pythonw.exe"
            if program.is_file():
                return [str(program), "-I", "-m", "transbridge.cli", "gui"]
    raise WorkbenchError("STARTUP_FAILED", "未找到当前 SDK 对应的 TransBridge。")


@contextmanager
def _launch() -> Iterator[int]:
    command = _gui_command()
    # Use an absolute application name and its directory. No shell, script handles or parent console.
    process, thread, _, _ = _winapi.CreateProcess(
        command[0],
        subprocess.list2cmdline(command),
        None,
        None,
        False,
        _winapi.DETACHED_PROCESS | _winapi.CREATE_NEW_PROCESS_GROUP,
        None,
        str(Path(command[0]).parent),
        subprocess.STARTUPINFO(),
    )
    try:
        _winapi.CloseHandle(thread)
        yield process
    finally:
        # Releasing our handle neither waits for the GUI nor terminates it on timeout or script exit.
        _winapi.CloseHandle(process)


def _wait_for_window(discover: Callable[[], list[dict]], deadline: float, process: int | None = None) -> list[dict]:
    while True:
        if windows := discover():
            return windows
        if process is not None and _winapi.WaitForSingleObject(process, 0) == _winapi.WAIT_OBJECT_0:
            raise WorkbenchError("STARTUP_FAILED", "TransBridge 在工作台就绪前已退出。")
        sleep(min(0.1, _remaining(deadline)))


def ensure_windows(discover: Callable[[], list[dict]], *, timeout: float = 30.0) -> list[dict]:
    """Return all discovered windows. Only an external SDK caller may wait or request a cold start."""
    if type(timeout) not in (float, int) or not 0 <= timeout <= _MAX_WAIT_MS / 1000:
        raise WorkbenchError("INVALID_ARGUMENT", "启动超时必须是 Windows 支持的有限非负秒数。")
    deadline = monotonic() + timeout
    try:
        if windows := discover():
            return windows
        _remaining(deadline)
        with _startup_lock(deadline):
            if windows := discover():
                return windows
            running = _running()
            _remaining(deadline)
            if running:
                return _wait_for_window(discover, deadline)
            with _launch() as process:
                return _wait_for_window(discover, deadline, process)
    except OSError as exc:
        raise WorkbenchError("STARTUP_FAILED", "无法查找或启动 TransBridge。") from exc
