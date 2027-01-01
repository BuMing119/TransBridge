from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402
import pytest  # noqa: E402

from tests.ui.fixtures.save_window import SaveWindowHost  # noqa: E402
from transbridge.application.contracts import Diagnostic, OperationCounts, OperationResult  # noqa: E402
from transbridge.ui.main_window import MainWindow  # noqa: E402
from transbridge.ui.workbench._project_bar import ProjectBar  # noqa: E402
from transbridge.ui.workbench.save_presenter import SavePhase  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def _wait_until(predicate) -> None:
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        _APP.processEvents()
        time.sleep(0.005)
    _APP.processEvents()
    assert predicate()


@pytest.fixture
def save_host():
    signal = SimpleNamespace(connect=lambda _callback: None)
    context = SimpleNamespace(
        uses_authoritative_projection=True,
        active_project_id="project",
        project_name="Project",
        active_variant_id="variant",
        active_version_identity=("project", "variant"),
        project_variants=({"id": "variant", "name": "Default"},),
        project_sources=(),
        dirty=True,
        workspace_changed=signal,
        project_changed=signal,
        variant_changed=signal,
    )
    bar = ProjectBar(context)
    bar.refresh()
    host = SaveWindowHost(
        _ctx=context,
        _foreground_worker=None,
        _project_open_worker=None,
        _save_worker=None,
        _workers=[],
        _close_pending=False,
        _workbench=SimpleNamespace(
            project_bar=bar,
            show_step2_progress=lambda *_args: None,
            hide_step2_progress=lambda: None,
            setEnabled=lambda _enabled: None,
        ),
        messages=[],
    )
    host.errors = []

    def show_message(message, *, error=False, **_options):
        host.messages.append(message)
        if error:
            host.errors.append(message)

    host.show_message = show_message
    yield host
    for worker in host._workers:
        assert worker.wait(5_000)
    _APP.processEvents()
    bar.close()


@pytest.mark.parametrize("automatic", [True, False])
@pytest.mark.parametrize("remaining_dirty", [True, False])
def test_successful_save_leaves_saving_state_and_enables_button(save_host, automatic, remaining_dirty):
    host = save_host
    bar = host._workbench.project_bar
    release = threading.Event()
    completed = []

    def save():
        assert release.wait(5)
        return SimpleNamespace(is_success=True)

    host._save_current_project = save
    try:
        assert MainWindow.save_current_project_async(host, automatic=automatic, on_finished=completed.append)
        assert bar.save_state.phase is SavePhase.SAVING
        assert not bar._save_btn.isEnabled()
        # Dirty notifications during a save must not prematurely enable the button.
        bar.set_save_dirty(True)
        host._ctx.dirty = remaining_dirty
        bar.set_save_dirty(remaining_dirty)
        assert bar.save_state.phase is SavePhase.SAVING
        assert not bar._save_btn.isEnabled()
    finally:
        release.set()
        _wait_until(lambda: bool(completed))

    assert host._save_worker is None
    assert completed == [not remaining_dirty]
    assert bar.save_state.phase is (SavePhase.DIRTY if remaining_dirty else SavePhase.CLEAN)
    assert bar.save_state.saved_at is not None
    assert bar._save_btn.isEnabled()
    if automatic:
        assert host.messages == []
        assert bar._save_btn.text() == "保存"
    if remaining_dirty:
        assert bar._save_btn.text() != "已保存"


def test_failed_automatic_save_remains_retryable_and_retry_completes(save_host):
    host = save_host
    bar = host._workbench.project_bar
    completed = []

    def fail():
        raise OSError("QA disk write failure")

    host._save_current_project = fail
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    _wait_until(lambda: bool(completed))
    assert completed == [False]
    assert bar.save_state.phase is SavePhase.FAILED
    assert "重试" in bar.save_state.diagnostic
    assert all("QA disk write failure" not in message for message in host.errors)
    assert bar._save_btn.text() == "重试保存"
    assert bar._save_btn.isEnabled()

    def save():
        host._ctx.dirty = False
        return SimpleNamespace(is_success=True)

    host._save_current_project = save
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    _wait_until(lambda: len(completed) == 2)
    assert completed == [False, True]
    assert bar.save_state.phase is SavePhase.CLEAN
    assert bar._save_btn.isEnabled()


def test_finished_thread_remains_owned_until_gui_completion_is_delivered(save_host):
    host = save_host
    bar = host._workbench.project_bar
    completed = []
    calls = []

    def save():
        calls.append("save")
        host._ctx.dirty = False
        return SimpleNamespace(is_success=True)

    host._save_current_project = save
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    first = host._save_worker
    assert first.wait(5_000)  # Deliberately do not dispatch queued Qt completion signals yet.
    assert not first.isRunning()
    assert bar.save_state.phase is SavePhase.SAVING

    assert not MainWindow.start_foreground_task(host, lambda: None, message="Other operation")
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    assert host._save_worker is first
    assert len(host._workers) == 1
    assert completed == []
    assert not bar._save_btn.isEnabled()
    _wait_until(lambda: len(completed) == 2)

    assert calls == ["save"]
    assert completed == [True, True]
    assert host._save_worker is None
    assert bar.save_state.phase is SavePhase.CLEAN
    assert bar._save_btn.isEnabled()


def test_save_completion_does_not_acknowledge_another_clean_project(save_host):
    host = save_host
    completed = []
    host._save_current_project = lambda: SimpleNamespace(is_success=True)
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    assert host._save_worker.wait(5_000)
    host._ctx.active_version_identity = ("other-project", "other-variant")
    host._ctx.dirty = False
    _wait_until(lambda: bool(completed))
    assert completed == [False]
    assert host.messages == []


def _partial_save_receipt():
    return OperationResult.partial(
        {"dirty": False, "source_content_complete": False},
        counts=OperationCounts(succeeded=1, failed=1),
        diagnostics=(
            Diagnostic("SAVE_DETAIL", "private content"),
            Diagnostic("PROJECT_SAVE_SOURCE_CONTENT_MISSING", "raw missing source path"),
        ),
    )


@pytest.mark.parametrize("automatic", [True, False])
@pytest.mark.parametrize("closing", [True, False])
def test_partial_save_acknowledges_persistence_without_claiming_complete_project(save_host, automatic, closing):
    host = save_host
    host._close_pending = closing
    completed = []

    def save():
        host._ctx.dirty = False
        return _partial_save_receipt()

    host._save_current_project = save
    assert MainWindow.save_current_project_async(host, automatic=automatic, on_finished=completed.append)
    _wait_until(lambda: bool(completed))

    assert completed == [True], "Close must not ask for a recovery backup after translation persistence succeeded"
    assert host._workbench.project_bar.save_state.phase is SavePhase.INCOMPLETE
    assert host._workbench.project_bar._save_btn.text() != "已保存"
    assert host.errors == []
    assert any("来源待补充" in message for message in host.messages)
    assert all("private content" not in message and "raw missing" not in message for message in host.messages)
    assert "项目已保存" not in host.messages


def test_partial_save_does_not_acknowledge_edits_after_the_saved_revision(save_host):
    host = save_host
    completed = []
    host._save_current_project = _partial_save_receipt
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    assert host._save_worker.wait(5_000)
    host._ctx.dirty = True
    _wait_until(lambda: bool(completed))

    assert completed == [False]
    assert host._workbench.project_bar.save_state.requires_dirty_decision
    assert "项目已保存" not in host.messages


def test_unrelated_partial_failure_does_not_authorize_close(save_host):
    host = save_host
    host._ctx.dirty = False
    completed = []
    host._save_current_project = lambda: OperationResult.partial(
        {"dirty": False},
        counts=OperationCounts(succeeded=1, failed=1),
        diagnostics=(Diagnostic("PROJECT_WRITE_FAILED", "部分内容无法写入"),),
    )
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    _wait_until(lambda: bool(completed))
    assert completed == [False]
    assert host._workbench.project_bar.save_state.phase is SavePhase.FAILED


def test_late_save_failure_does_not_pollute_new_version(save_host):
    host = save_host
    completed = []

    def fail():
        raise OSError("old project failure")

    host._save_current_project = fail
    assert MainWindow.save_current_project_async(host, automatic=True, on_finished=completed.append)
    assert host._save_worker.wait(5_000)
    host._ctx.active_version_identity = ("next", "variant")
    host._ctx.active_project_id = "next"
    host._ctx.dirty = False
    host._workbench.project_bar.refresh()
    _wait_until(lambda: bool(completed))
    assert completed == [False] and not host.messages
    assert host._workbench.project_bar.save_state.saved_at is None
