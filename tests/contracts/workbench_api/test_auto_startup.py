# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise cold-start coordination without starting a GUI or touching a live workbench."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import os
import subprocess
from threading import Barrier, Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from transbridge.sdk import _startup
from transbridge.sdk.protocol import WorkbenchError

_WINDOWS = [{"id": "window-one"}, {"id": "window-two"}]
_win32 = pytest.mark.skipif(os.name != "nt", reason="Windows session mutex")


@pytest.fixture(autouse=True)
def isolate_mutex(monkeypatch):
    monkeypatch.setattr(_startup, "_PREFIX", rf"Local\TransBridge.Test.{uuid4().hex}")


@pytest.fixture
def process(monkeypatch):
    """Keep process handles private to the simulated Win32 calls, including on non-Windows CI."""
    api = SimpleNamespace(
        DETACHED_PROCESS=8,
        CREATE_NEW_PROCESS_GROUP=512,
        WAIT_OBJECT_0=0,
        CreateProcess=Mock(return_value=(123, 456, 1, 2)),
        CloseHandle=Mock(),
        WaitForSingleObject=Mock(return_value=258),
    )
    monkeypatch.setattr(_startup, "_winapi", api, raising=False)
    monkeypatch.setattr(_startup, "subprocess", SimpleNamespace(list2cmdline=subprocess.list2cmdline, STARTUPINFO=dict))
    monkeypatch.setattr(_startup, "_startup_lock", lambda _: nullcontext())
    monkeypatch.setattr(_startup, "_running", lambda: False)
    return api


def _layout(root, embedded, monkeypatch):
    if embedded:
        interpreter = root / "_internal/automation/python.exe"
        package = interpreter.parent / "transbridge"
        target = root / "TransBridge.exe"
        arguments = ["gui"]
    else:
        interpreter = root / ".venv/Scripts/python.exe"
        package = root / "src/transbridge"
        target = interpreter.with_name("pythonw.exe")
        arguments = ["-I", "-m", "transbridge.cli", "gui"]
    interpreter.parent.mkdir(parents=True)
    interpreter.touch()
    (package / "sdk").mkdir(parents=True)
    if not embedded:
        (package / "cli.py").touch()
        (root / ".venv/pyvenv.cfg").touch()
    monkeypatch.setattr(_startup, "sys", SimpleNamespace(executable=str(interpreter)))
    monkeypatch.setattr(_startup, "__file__", str(package / "sdk/_startup.py"))
    return target, arguments


@pytest.mark.parametrize("embedded", [True, False])
def test_starts_the_matching_installed_or_development_gui_without_the_workspace(
    process, tmp_path, monkeypatch, embedded
):
    program, arguments = _layout(tmp_path / "中文 & 安装", embedded, monkeypatch)
    program.touch()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    fake = workspace / program.name
    fake.touch()
    monkeypatch.setenv("PATH", str(workspace))
    monkeypatch.setenv("TRANSBRIDGE_EXE", str(fake))
    monkeypatch.setenv("PYTHONPATH", str(workspace))

    discover = Mock(side_effect=[[], [], _WINDOWS])
    assert _startup.ensure_windows(discover) == _WINDOWS
    process.CreateProcess.assert_called_once_with(
        str(program),
        subprocess.list2cmdline([str(program), *arguments]),
        None,
        None,
        False,
        process.DETACHED_PROCESS | process.CREATE_NEW_PROCESS_GROUP,
        None,
        str(program.parent),
        {},
    )
    assert process.CloseHandle.call_args_list == [call(456), call(123)]
    program.unlink()
    with pytest.raises(WorkbenchError, match="STARTUP_FAILED"):
        _startup.ensure_windows(lambda: [])
    assert process.CreateProcess.call_count == 1


def test_refuses_a_mismatched_sdk_and_interpreter_even_if_the_program_exists(process, tmp_path, monkeypatch):
    program, _ = _layout(tmp_path / "app", True, monkeypatch)
    program.touch()
    monkeypatch.setattr(_startup, "__file__", str(tmp_path / "workspace/transbridge/sdk/_startup.py"))
    with pytest.raises(WorkbenchError, match="STARTUP_FAILED"):
        _startup.ensure_windows(lambda: [])
    process.CreateProcess.assert_not_called()


def test_existing_windows_return_before_lock_or_start_and_are_not_reordered(monkeypatch):
    monkeypatch.setattr(_startup, "_startup_lock", lambda _: pytest.fail("unnecessary wait"))
    assert _startup.ensure_windows(lambda: _WINDOWS, timeout=0) == _WINDOWS


def test_rechecks_windows_after_admission_before_looking_for_an_executable(process):
    discover = Mock(side_effect=[[], _WINDOWS])
    assert _startup.ensure_windows(discover) == _WINDOWS
    process.CreateProcess.assert_not_called()


@pytest.mark.parametrize("timeout", [-1, float("inf"), float("nan"), 10**400, True, "2"])
def test_invalid_timeout_is_rejected_before_launch(process, timeout):
    with pytest.raises(WorkbenchError, match="INVALID_ARGUMENT"):
        _startup.ensure_windows(lambda: [], timeout=timeout)
    process.CreateProcess.assert_not_called()


def test_discovery_errors_do_not_start_another_window(process):
    failure = WorkbenchError("ACCESS_DENIED")
    with pytest.raises(WorkbenchError) as raised:
        _startup.ensure_windows(Mock(side_effect=failure))
    assert raised.value is failure
    process.CreateProcess.assert_not_called()


def test_no_launch_after_the_startup_deadline(process, monkeypatch):
    clock = Mock(return_value=0)

    def slow_presence_lookup():
        clock.return_value = 1
        return False

    monkeypatch.setattr(_startup, "monotonic", clock)
    monkeypatch.setattr(_startup, "_running", slow_presence_lookup)
    with pytest.raises(WorkbenchError, match="STARTUP_TIMEOUT"):
        _startup.ensure_windows(lambda: [], timeout=0.5)
    process.CreateProcess.assert_not_called()


def test_launch_failure_and_early_exit_are_reported_without_retry(process, tmp_path, monkeypatch):
    program, _ = _layout(tmp_path / "app", True, monkeypatch)
    program.touch()
    process.CreateProcess.side_effect = PermissionError("private path")
    with pytest.raises(WorkbenchError, match="STARTUP_FAILED") as error:
        _startup.ensure_windows(lambda: [])
    assert "private path" not in str(error.value)
    assert isinstance(error.value.__cause__, PermissionError)
    process.CreateProcess.assert_called_once()

    process.CreateProcess.side_effect = None
    process.WaitForSingleObject.return_value = process.WAIT_OBJECT_0
    with pytest.raises(WorkbenchError, match="STARTUP_FAILED"):
        _startup.ensure_windows(lambda: [])
    assert process.CreateProcess.call_count == 2
    assert process.CloseHandle.call_args_list == [call(456), call(123)]


def test_timeout_releases_our_handles_without_killing_or_restarting_the_gui(process, tmp_path, monkeypatch):
    program, _ = _layout(tmp_path / "app", False, monkeypatch)
    program.touch()
    elapsed = 0.0

    def advance(delay):
        nonlocal elapsed
        elapsed += delay

    monkeypatch.setattr(_startup, "monotonic", lambda: elapsed)
    monkeypatch.setattr(_startup, "sleep", advance)
    with pytest.raises(WorkbenchError, match="STARTUP_TIMEOUT") as error:
        _startup.ensure_windows(lambda: [], timeout=0.25)
    assert error.value.message == "等待 TransBridge 工作台就绪超时。" and not error.value.next_step
    assert elapsed == pytest.approx(0.25)
    process.CreateProcess.assert_called_once()
    assert process.CloseHandle.call_args_list == [call(456), call(123)]


@_win32
def test_eventual_discovery_of_a_running_gui_and_last_window_close(monkeypatch):
    monkeypatch.setattr(_startup, "_launch", lambda: pytest.fail("GUI already running"))
    assert not _startup._running()
    with _startup.running_window():
        with _startup.running_window():
            assert _startup._running()
        assert _startup.ensure_windows(Mock(side_effect=[[], [], _WINDOWS])) == _WINDOWS
    assert not _startup._running()


@_win32
def test_presence_failure_preserves_gui_start_and_does_not_mask_application_exceptions(monkeypatch, caplog):
    monkeypatch.setattr(_startup, "_mutex", Mock(side_effect=PermissionError("private path")))
    with pytest.raises(OSError, match="application error"), _startup.running_window():
        raise OSError("application error")
    assert "desktop presence" in caplog.text and "private path" not in caplog.text


@_win32
def test_concurrent_scripts_share_one_cold_start_and_both_discover_the_window(monkeypatch):
    first_lookup = Barrier(2)
    published = Event()
    start = Mock(side_effect=lambda: nullcontext(None))
    monkeypatch.setattr(_startup, "_launch", start)

    def script():
        initial = True

        def discover():
            nonlocal initial
            if initial:
                initial = False
                first_lookup.wait(timeout=3)
                return []
            if start.called:
                published.set()
            return _WINDOWS if published.is_set() else []

        return _startup.ensure_windows(discover, timeout=5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(script) for _ in range(2)]
        assert [job.result(timeout=6) for job in jobs] == [_WINDOWS, _WINDOWS]
    start.assert_called_once()


@_win32
def test_startup_mutex_wait_has_a_deadline_and_does_not_fall_back_to_launch(monkeypatch):
    monkeypatch.setattr(_startup, "_launch", lambda: pytest.fail("lost the cold-start race"))
    with _startup._startup_lock(monotonic() + 5), ThreadPoolExecutor(max_workers=1) as pool:
        blocked = pool.submit(_startup.ensure_windows, lambda: [], timeout=0.05)
        with pytest.raises(WorkbenchError, match="STARTUP_TIMEOUT"):
            blocked.result(timeout=3)
