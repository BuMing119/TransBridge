from __future__ import annotations

from dataclasses import replace
import os
from threading import Event
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QThread, QTimer
from PyQt6.QtWidgets import QApplication
import pytest

from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as _shared_plugin_window
from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult
from transbridge.application.projections import ProjectionSnapshot, ProjectionStore
from transbridge.application.projects import DirtyDecision
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.ui import context as context_module, projection_consistency
from transbridge.ui.coordinators import project_open_operation as operation_module
from transbridge.ui.projection_types import CollectionSlot

_APP = QApplication.instance() or QApplication([])
shared_plugin_window = _shared_plugin_window


def _wait_until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        _APP.processEvents()
        time.sleep(0.002)
    _APP.processEvents()
    assert predicate()


def _snapshot(project, revision=1, *, entries=()):
    return ProjectionSnapshot(
        f"project:{project}",
        revision,
        revision,
        {
            "project_id": project,
            "project_name": project,
            "variant_id": f"{project}-variant",
            "project_revision": revision,
            "variant_revision": revision,
            "entries": entries,
        },
    )


def _failure():
    return OperationResult.failed(DomainError(ErrorCategory.PREREQUISITE, "UNAVAILABLE", "source unavailable"))


@pytest.fixture
def opening(monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    store = ProjectionStore(_snapshot("old"))
    context = context_module.AppContext(project_projection=store)
    old_slot = CollectionSlot("old", TranslationEntryCollection([]))
    context.add_slot("old.esp", old_slot)
    started, release = Event(), Event()
    observations = []

    class Workbench:
        enabled = True
        progress = False

        def setEnabled(self, enabled):
            self.enabled = enabled

        def show_step2_progress(self, *_):
            self.progress = True

        def hide_step2_progress(self):
            self.progress = False

    class Opener:
        failure = None
        committed = False
        entries = ()
        independent_acknowledgement = False

        def activate(self, _prepared, _runtime, *, dirty_decision, prepare_view, expected_active_signature):
            observations.append(("activate", QThread.currentThread()))
            assert dirty_decision is None
            assert expected_active_signature == ("old", 1, "old-variant", 1)
            started.set()
            assert release.wait(3)
            if self.failure is not None:
                return self.failure
            candidate = _snapshot("new", entries=self.entries)
            payload = prepare_view(candidate)
            observations.append(("prepared", QThread.currentThread()))
            acknowledged = (
                _snapshot("new", entries=self.entries) if self.independent_acknowledgement else replace(candidate)
            )
            store.rebuild(acknowledged)
            self.committed = True
            return OperationResult.completed({"name": "new", "sources": [], "view_payload": payload})

    host = SimpleNamespace(
        context=context,
        app_runtime=SimpleNamespace(use_cases=SimpleNamespace(resolve=lambda _name: store)),
        runtime_context=object(),
        current_project_opener=Opener(),
        project_open_worker=None,
        save_worker=None,
        foreground_worker=None,
        workers=[],
        close_pending=False,
        workbench=Workbench(),
        messages=[],
        successes=[],
        failures=[],
    )
    host.show_message = host.messages.append
    operation = operation_module.ProjectOpenOperation(
        host, lambda *_: pytest.fail("Legacy restore called"), lambda *_: None
    )

    def start(prepare=None):
        return operation.start(
            prepare or (lambda: OperationResult.completed(SimpleNamespace(hydrations=()))),
            dirty_decision=None,
            success_verb="opened",
            show_error_dialog=False,
            on_success=host.successes.append,
            on_failure=lambda *value: host.failures.append(value),
        )

    yield SimpleNamespace(
        host=host,
        context=context,
        store=store,
        old_slot=old_slot,
        operation=operation,
        started=started,
        release=release,
        observations=observations,
        start=start,
    )
    release.set()
    for worker in host.workers:
        worker.wait(4000)
    _APP.processEvents()
    context.close_projection()


def test_blocking_activation_keeps_qt_heartbeat_and_installs_only_on_gui_thread(opening, monkeypatch):
    case = opening
    captures, installed, ticks = [], [], []
    capture = operation_module.prepare_project_view
    monkeypatch.setattr(
        operation_module,
        "prepare_project_view",
        lambda snapshot: (captures.append(QThread.currentThread()), capture(snapshot))[1],
    )
    case.context.project_installed.connect(lambda: installed.append(QThread.currentThread()))
    timer = QTimer()
    timer.setInterval(2)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start()
    try:
        assert case.start()
        assert case.started.wait(1)
        _wait_until(lambda: len(ticks) >= 3)
        assert case.context.project_name == "old"
        assert case.context.active_slot is case.old_slot
        assert not case.host.workbench.enabled
        case.release.set()
        _wait_until(lambda: case.host.project_open_worker is None)
    finally:
        timer.stop()
    assert all(thread is not _APP.thread() for _, thread in case.observations)
    assert captures and all(thread is not _APP.thread() for thread in captures)
    assert installed == [_APP.thread()]
    assert case.context.project_name == "new" and not case.context.slots
    assert not case.context.project_opening and case.host.workbench.enabled
    assert len(case.host.successes) == 1 and not case.host.failures


@pytest.mark.parametrize("independent_acknowledgement", [False, True])
def test_cold_consistency_work_stays_off_qt_and_clean_checks_reuse_it(
    opening, monkeypatch, independent_acknowledgement
):
    case = opening
    opener = case.host.current_project_opener
    opener.entries = tuple(
        {
            "entry_key": {"namespace": "fixture", "local_key": str(index)},
            "translation": "saved",
            "stage": 3,
        }
        for index in range(2000)
    )
    opener.independent_acknowledgement = independent_acknowledgement
    consistency = projection_consistency.ProjectionConsistency
    read_state, read_authority = projection_consistency._entry_state, consistency._authority_changes
    visible_reads, cold_authority_reads = [], []

    def entry_state(entry):
        visible_reads.append(QThread.currentThread())
        return read_state(entry)

    def authority_changes(self, snapshot):
        if snapshot.values["project_id"] == "new" and self._entries is not snapshot.values["entries"]:
            cold_authority_reads.append(QThread.currentThread())
        return read_authority(self, snapshot)

    monkeypatch.setattr(projection_consistency, "_entry_state", entry_state)
    monkeypatch.setattr(consistency, "_authority_changes", authority_changes)
    case.release.set()
    assert case.start()
    _wait_until(lambda: case.host.project_open_worker is None)

    assert len(case.context.collection) == len(opener.entries)
    assert not case.host.failures and len(case.host.successes) == 1
    assert not case.context.authoritative_projection_diverged()
    assert len(visible_reads) == len(opener.entries)
    assert len(cold_authority_reads) == (2 if independent_acknowledgement else 1)
    assert all(thread is not _APP.thread() for thread in visible_reads + cold_authority_reads)


def test_duplicate_open_stays_rejected_after_worker_exits_until_gui_installation(opening):
    case = opening
    case.release.set()
    assert case.start()
    assert case.operation.worker.wait(2000)
    assert not case.operation.worker.isRunning()
    assert case.context.project_opening
    assert not case.start()
    _wait_until(lambda: case.host.project_open_worker is None)
    assert len(case.host.successes) == 1


@pytest.mark.parametrize("phase", ["prepare", "activate", "view"])
def test_precommit_failure_keeps_old_project_and_slots_and_finishes_operation(opening, monkeypatch, phase):
    case = opening
    if phase == "activate":
        case.host.current_project_opener.failure = _failure()
    if phase == "view":

        def fail_capture(_snapshot):
            raise ValueError("cannot capture labels")

        monkeypatch.setattr(operation_module, "prepare_project_view", fail_capture)
    case.release.set()
    assert case.start(_failure if phase == "prepare" else None)
    _wait_until(lambda: case.host.project_open_worker is None)
    assert case.context.active_slot is case.old_slot and case.context.project_name == "old"
    assert case.store.snapshot().values["project_id"] == "old"
    assert not case.host.current_project_opener.committed
    assert not case.context.project_opening and not case.context.project_view_failed
    assert case.host.workbench.enabled and not case.host.workbench.progress
    assert len(case.host.failures) == 1 and not case.host.successes


@pytest.mark.parametrize("failure", [False, True])
def test_close_pending_does_not_reenable_workbench_or_invoke_navigation_callbacks(opening, failure):
    case = opening
    assert case.start()
    assert case.started.wait(1)
    case.host.close_pending = True
    if failure:
        case.host.current_project_opener.failure = _failure()
    case.release.set()
    _wait_until(lambda: case.host.project_open_worker is None)
    assert not case.host.workbench.enabled
    assert not case.context.project_opening
    assert not case.host.failures and not case.host.successes


def test_failed_ui_install_quarantines_committed_project_and_clears_operation(opening, monkeypatch):
    case = opening

    def fail_install(*_args, **_kwargs):
        raise ValueError("widget installation failed")

    monkeypatch.setattr(case.context, "install_project_open", fail_install)
    case.release.set()
    assert case.start()
    _wait_until(lambda: case.host.project_open_worker is None)
    assert case.host.current_project_opener.committed
    assert case.context.project_view_failed and not case.context.project_opening
    assert not case.host.workbench.enabled
    assert case.host.failures[0][0] == "PROJECT_VIEW_INSTALL_FAILED"
    assert not case.host.successes


def test_revision_published_during_install_is_failure_without_success_or_reenable(opening):
    case = opening
    case.context.collection_changed.connect(lambda _: case.store.rebuild(_snapshot("new", revision=2)))
    case.release.set()
    assert case.start()
    _wait_until(lambda: case.host.project_open_worker is None)
    assert case.context.project_revision == 2 and case.context.project_view_failed
    assert not case.host.workbench.enabled and not case.host.successes
    assert case.host.failures[0][0] == "PROJECT_VIEW_STALE"


def test_worker_start_failure_restores_previous_view_and_releases_token(opening, monkeypatch):
    def cannot_start(_worker):
        raise RuntimeError("cannot start worker")

    monkeypatch.setattr(operation_module.ApiWorker, "start", cannot_start)
    assert not opening.start()
    assert opening.host.project_open_worker is None
    assert not opening.context.project_opening and opening.host.workbench.enabled
    assert opening.context.active_slot is opening.old_slot
    assert opening.host.failures[0][0] == "PROJECT_OPEN_FAILED"


def test_late_install_cannot_disable_a_newer_valid_workbench(opening):
    case = opening
    case.release.set()
    assert case.start()
    assert case.operation.worker.wait(2000)
    context = case.context
    assert context.finish_project_open(case.operation.token)
    token = context.begin_project_open()
    snapshot = _snapshot("latest")
    case.store.rebuild(snapshot)
    assert context.install_project_open(token, snapshot, (("latest", case.old_slot),))
    assert context.finish_project_open(token)
    case.host.workbench.setEnabled(True)
    _wait_until(lambda: case.host.project_open_worker is None)
    assert context.project_name == "latest" and context.active_key == "latest"
    assert not context.project_view_failed and case.host.workbench.enabled
    assert not case.host.failures and not case.host.successes


def test_late_callback_can_repair_a_newer_empty_failed_view_without_replaying_open(shared_plugin_window, monkeypatch):
    case = shared_plugin_window
    window, context = case.window, case.window.context
    path = case.services.projects.path_for(case.services.project_lifecycle.active.project_ref)
    window.project_coordinator.open_project_path(path)
    assert window.project_open_worker.wait(5000)
    assert context.finish_project_open(context.project_open_generation)
    newer = context.begin_project_open()
    for key in tuple(context.slots):
        context.remove_slot(key)
    context.project_view_failed = True
    assert context.finish_project_open(newer)
    activations = []
    monkeypatch.setattr(window.current_project_opener, "activate", lambda *args, **_: activations.append(args))
    _until(lambda: window.project_open_worker is None)
    assert not activations and not context.project_view_failed and window.workbench.isEnabled()
    assert next(iter(context.collection)).translation == "Project A translation"


@pytest.mark.parametrize("permanent", [False, True])
def test_paged_install_reloads_once_without_reactivating(shared_plugin_window, monkeypatch, permanent):
    case = shared_plugin_window
    window = case.window
    opener = window.current_project_opener
    activate = opener.activate
    install = window.context.install_project_open
    activations, installs, failures = [], [], []

    def observe(*args, **kwargs):
        activations.append(args)
        return activate(*args, **kwargs)

    def race(*args, **kwargs):
        installs.append(args[0])
        if permanent or len(installs) == 1:
            return False
        return install(*args, **kwargs)

    monkeypatch.setattr(opener, "activate", observe)
    monkeypatch.setattr(window.context, "install_project_open", race)
    monkeypatch.setattr(operation_module.QMessageBox, "warning", lambda *args: failures.append(args))
    path = case.services.projects.path_for(case.services.project_lifecycle.active.project_ref)
    window.project_coordinator.open_project_path(path)
    _until(lambda: window.project_open_worker is None)
    assert len(activations) == 1 and len(installs) == 2
    assert window.context.project_view_failed is permanent
    assert window.workbench.isEnabled() is not permanent
    assert len(failures) == int(permanent)
    assert next(iter(window.context.collection)).translation == "Project A translation"


def test_restore_committed_variant_is_read_only_even_with_new_edits(shared_plugin_window, monkeypatch):
    window = shared_plugin_window.window
    entry = next(iter(window.context.collection))
    assert window.context.update_projected_entry(entry.identity, translation="unsaved draft", stage=1).is_success
    activations, completed = [], []
    opener = window.current_project_opener
    activate = opener.activate

    def observe(*args, **kwargs):
        activations.append(args)
        return activate(*args, **kwargs)

    monkeypatch.setattr(opener, "activate", observe)
    monkeypatch.setattr(operation_module.QMessageBox, "warning", lambda *_: None)
    window.project_coordinator.restore_active_sources(on_restored=lambda: completed.append(True))
    _until(lambda: window.project_open_worker is None)
    assert not activations and completed == [True]
    assert window.context.dirty
    assert next(iter(window.context.collection)).translation == "unsaved draft"


@pytest.mark.parametrize("shared_plugin_window", [False], indirect=True)
def test_created_project_recovers_from_failed_hydration_without_creating_again(shared_plugin_window, monkeypatch):
    case = shared_plugin_window
    window = case.window
    guided = window.start_center_controller.guided_project

    def fail(*_args):
        raise ValueError("private technical reason")

    monkeypatch.setattr("transbridge.ui.coordinators.project_creation_operation.prepare_project_slots", fail)
    guided.begin_sources((str(case.plugin),))
    guided.set_project_name("Recovered")
    window.start_center._draft_primary.click()
    _until(lambda: not guided.state.in_flight and window.project_open_worker is None)
    assert len(case.services.project_catalog.list_projects().projects) == 1
    assert not window.context.project_view_failed
    assert window.context.project_name == "Recovered"
    assert next(iter(window.context.collection)).original == "Original"


@pytest.mark.parametrize("permanent", [False, True])
def test_paged_read_retries_once_preserving_current_translation(shared_plugin_window, monkeypatch, permanent):
    from transbridge.ui.workbench import project_paging

    window = shared_plugin_window.window
    paging = window.workbench.preview._paging
    _until(lambda: paging.resident_ready)
    read = project_paging.load_resident_rows
    reads, feedback = [], []

    def fail(rows, cancelled):
        reads.append(True)
        if permanent or len(reads) == 1:
            raise OSError("private page data")
        return read(rows, cancelled)

    monkeypatch.setattr(project_paging, "load_resident_rows", fail)
    paging.error_changed.connect(feedback.append)
    paging.refresh(None)
    paging.refresh(window.context.collection)
    _until(lambda: paging.resident_ready or any(feedback))
    assert len(reads) == 2
    assert paging.resident_ready is not permanent
    assert len(list(filter(None, feedback))) == int(permanent)
    assert "private page data" not in "".join(feedback)
    assert next(iter(window.context.collection)).translation == "Project A translation"


@pytest.mark.parametrize("with_diagnostic", [True, False])
def test_save_failure_stops_open_before_reading_the_target_sources(opening, with_diagnostic):
    case = opening
    saves = []

    def save(context, *, expected_active_signature):
        saves.append((context, expected_active_signature))
        return _failure() if with_diagnostic else SimpleNamespace(is_success=False, diagnostics=())

    case.host.project_commands = SimpleNamespace(save=save)
    assert case.operation.start(
        lambda: pytest.fail("Sources must not be read after a failed save"),
        dirty_decision=DirtyDecision.SAVE,
        success_verb="opened",
        show_error_dialog=False,
        on_failure=lambda *value: case.host.failures.append(value),
    )
    _wait_until(lambda: case.host.project_open_worker is None)

    assert saves == [(case.host.runtime_context, ("old", 1, "old-variant", 1))]
    assert case.context.active_slot is case.old_slot
    assert not case.context.project_opening
    assert not case.host.current_project_opener.committed
    code = "UNAVAILABLE" if with_diagnostic else "PROJECT_OPEN_FAILED"
    assert case.host.failures[0] == (code, "当前工程未能保存，尚未切换。请先重试保存。")
