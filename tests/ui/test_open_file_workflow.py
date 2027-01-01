"""Real worker, project publication and snapshot restoration for the new entry."""

from dataclasses import replace
import struct
import threading
import time
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QWidget
import pytest

from tests.contracts.io.test_open_translation_file import FORMATS, source_file
from tests.plugin_fixtures import write_plugin
from tests.smart_assistant.tools import test_source_import_authority as source_fixtures
from transbridge.application.io.open_file_options import OpenFileOptions
from transbridge.application.projects import ProjectSourceRequest
from transbridge.config.text_encoding import TextEncodings
from transbridge.ui.coordinators import open_file_coordinator as opening
from transbridge.ui.coordinators.parse_coordinator import ParseCoordinator

project = source_fixtures.project
_APP = QApplication.instance() or QApplication([])


@pytest.fixture
def host(project, monkeypatch):
    monkeypatch.setattr(
        "transbridge.ui.coordinators.open_file_coordinator.apply_open_file_dictionary",
        lambda collection, *a, **kw: (collection, 0),
    )
    widget = QWidget()
    widget.context = project.ctx
    widget.workers = []
    widget.messages = []
    widget.retries = []

    def show_message(message, *, retry=None, **_):
        widget.messages.append(message)
        if retry is not None:
            widget.retries.append(retry)

    widget.show_message = show_message
    widget.workbench = SimpleNamespace(
        show_step2_progress=lambda *_: None,
        hide_step2_progress=lambda: None,
        set_step2_parsing=lambda _: None,
    )
    widget.parser = ParseCoordinator(widget)
    widget.opener = opening.OpenFileCoordinator(widget, widget.parser)
    yield widget
    for worker in widget.workers:
        worker.wait(5000)
    project.app.processEvents()
    widget.close()


def wait(project, predicate):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        project.app.processEvents()
        time.sleep(0.005)
    project.app.processEvents()
    assert predicate()


def start(project, host, paths, **options):
    host.opener.start(
        OpenFileOptions(source_paths=tuple(map(str, paths)), **options),
        context=project.ctx,
        authority=host.parser.capture_authoritative_target(),
    )


@pytest.mark.parametrize("kind", FORMATS)
def test_open_save_and_restore_all_formats_without_original(project, host, kind):
    path = source_file(project.root, kind)
    start(project, host, [path])
    wait(project, lambda: not host.opener._running)
    assert len(project.ctx.slots) == 1, host.messages
    slot = project.ctx.active_slot
    assert slot.format_id.value == kind
    assert slot.source_snapshot.format_id.value == kind
    assert not project.ctx.authoritative_projection_diverged()
    assert project.services.gui_project_commands.save(project.request).is_success
    path.unlink()
    restored = project.services.current_project_opener.prepare_active(project.request)
    assert restored.is_success and restored.value.recovery is None, restored.diagnostics
    (hydration,) = restored.value.hydrations
    assert hydration.format_id.value == kind
    assert hydration.source_snapshot.sha256 == slot.source_snapshot.sha256
    if kind == "plugin.sse":
        assert hydration.source_snapshot.content is None
    assert [(entry.entry_key, entry.original, entry.translation, entry.stage) for entry in hydration.entries] == [
        (entry.identity, entry.original, entry.translation, entry.stage) for entry in slot.collection
    ]


def test_batch_retains_successes_and_reports_corrupt_and_duplicate_files(project, host):
    first = source_file(project.root, "binary.eet")
    second = source_file(project.root, "sst.ssu9")
    bad = project.root / "broken.json"
    bad.write_bytes(b"broken")
    start(project, host, [first, bad, second, first])
    wait(project, lambda: not host.opener._running)
    assert len(project.ctx.slots) == 2, host.messages
    assert len(project.ctx.project_sources) == 2
    assert not project.ctx.authoritative_projection_diverged()
    assert "部分文件已打开" in host.messages[-1]
    assert "broken.json" in host.messages[-1]


@pytest.mark.parametrize("saved", [False, True])
def test_open_file_uses_source_filename_with_custom_display_name(project, host, saved):
    original = write_plugin(project.root / "Primary.esp", [(0x800, "Original", "Original text")])
    start(project, host, [original])
    wait(project, lambda: not host.opener._running)
    original_slot = project.ctx.active_slot
    assert original_slot is not None, host.messages
    lifecycle = project.services.project_lifecycle
    active = lifecycle.active
    envelope = active.project.envelope
    (source,) = envelope.data["sources"]
    assert source["location"] == ""
    renamed = replace(
        envelope,
        revision=envelope.revision + 1,
        data={**envelope.data, "sources": [dict(source, display_name="Alias.esp")]},
    )
    changed = lifecycle.commit_active_content(
        replace(active.project, envelope=renamed),
        active.variant.snapshot(),
        project.request,
        expected_project_revision=envelope.revision,
        expected_variant_revision=active.variant.revision,
    )
    assert changed.is_success, changed.diagnostics
    if saved:
        assert project.ctx.project_commands.save(project.request).is_success
    assert lifecycle.active.dirty is not saved
    project.app.processEvents()

    incoming = project.root / "incoming"
    incoming.mkdir()
    duplicate = write_plugin(incoming / "PRIMARY.ESP", [(0x900, "Replacement", "Replacement text")])
    new = write_plugin(incoming / "Alias.esp", [(0x901, "Different", "New source")])
    start(project, host, [duplicate, new])
    wait(project, lambda: not host.opener._running)

    assert len(project.ctx.slots) == 2
    assert project.ctx.slots[original_slot.source_id].source_snapshot.sha256 == original_slot.source_snapshot.sha256
    assert next(iter(project.ctx.active_slot.collection)).original == "New source"
    assert "PROJECT_SOURCE_NAME_DUPLICATE" not in host.messages[-1]
    assert "同名文件" in host.messages[-1]
    assert "更新源文件" in host.messages[-1]
    assert not project.ctx.project_opening and not project.ctx.project_view_failed


@pytest.mark.parametrize("failure", ["installation", "construction"])
def test_open_recovers_committed_view_without_reopening_source(project, host, monkeypatch, failure):
    start(project, host, [project.source])
    wait(project, lambda: not host.opener._running)
    original_key = project.ctx.active_key
    entry_key = next(iter(project.ctx.collection)).identity
    update = project.ctx.project_commands.update_entry(entry_key, project.request, translation="Unsaved translation")
    assert update.is_success, update.diagnostics

    monkeypatch.setattr(project.services.project_projection, "_notify", lambda _snapshot: ())
    path = source_file(project.root, "binary.eet")
    content = path.read_bytes()
    installer = project.ctx.install_working_sources
    attempts = []
    prepare_slot = opening.slot_from_hydration
    slot_attempts = []

    def install(identity, **options):
        attempts.append(options["view_token"])
        return (failure != "installation" or len(attempts) > 1) and installer(identity, **options)

    def prepare(hydration):
        slot_attempts.append(hydration)
        if failure == "construction" and len(slot_attempts) < 3:
            raise RuntimeError("source slot preparation failed")
        return prepare_slot(hydration)

    monkeypatch.setattr(project.ctx, "install_working_sources", install)
    monkeypatch.setattr(opening, "slot_from_hydration", prepare)
    start(project, host, [path])
    wait(project, lambda: not host.opener._running)
    assert project.ctx.active_key == original_key
    assert project.ctx.project_view_failed
    assert "刷新待重试" in host.messages[-1]
    (retry,) = host.retries
    committed = project.services.project_lifecycle.active
    variant = committed.variant.snapshot()
    path.unlink()

    retry()

    assert attempts[-1] is None
    if failure == "installation":
        assert len(attempts) == 2 and attempts[0] is not None
        assert len(slot_attempts) == 1
    else:
        assert len(attempts) == 1 and len(slot_attempts) == 3
        assert all(hydration is slot_attempts[0] for hydration in slot_attempts)
    assert project.ctx.active_slot.source_snapshot.content == content
    assert len(project.ctx.project_sources) == 2
    assert project.ctx.slots[original_key].collection.get(entry_key).translation == "Unsaved translation"
    assert project.services.project_lifecycle.active is committed
    assert committed.variant.snapshot() == variant
    assert not project.ctx.project_opening and not project.ctx.project_view_failed
    assert not project.ctx.authoritative_projection_diverged()
    assert host.messages[-1] == "所选文件已打开。"


@pytest.mark.parametrize("suffix", ["strings", "dlstrings", "ilstrings"])
def test_open_standalone_strings_with_project_encoding(project, host, suffix):
    path = project.root / f"Example_Chinese.{suffix}"
    payload = "汉字".encode("cp936") + b"\x00"
    chunk = payload if suffix == "strings" else struct.pack("<I", len(payload)) + payload
    path.write_bytes(struct.pack("<IIII", 1, len(chunk), 5, 0) + chunk)
    service = project.services.project_text_encodings
    project.ctx.project_text_encodings = service
    active_path = service.active_project_path(project.request)
    prepared = service.prepare(active_path, TextEncodings("cp936", "utf-8"), project.request)
    assert prepared.is_success, prepared.diagnostics
    committed = service.commit(prepared.value.token, project.request)
    assert committed.is_success, committed.diagnostics
    project.app.processEvents()

    dialog = host.opener.open()
    assert dialog.format_combo.findData(f"strings.{suffix}") >= 0
    assert dialog.translation_format_combo.findData(f"strings.{suffix}") < 0
    dialog.reject()
    start(project, host, [path])
    wait(project, lambda: not host.opener._running)

    slot = project.ctx.active_slot
    assert slot is not None, host.messages
    assert slot.format_id.value == f"strings.{suffix}"
    assert [entry.original for entry in slot.collection] == ["汉字"]
    assert project.ctx.project_sources[0]["format_options"]["input_encoding"] == "cp936"


def test_optional_translation_is_committed_with_initial_source(project, host):
    donor = source_file(project.root, "xml.eet")
    path = project.root / "Test.esp"
    start(project, host, [path], translation_path=str(donor))
    wait(project, lambda: not host.opener._running)
    assert next(iter(project.ctx.collection)).translation == "你好", host.messages
    assert not project.ctx.authoritative_projection_diverged()
    assert project.services.project_lifecycle.active.variant.snapshot().entries[0].translation == "你好"


def test_changed_context_during_worker_prevents_publication(project, host, monkeypatch):
    path = source_file(project.root, "binary.eet")
    ready, release = threading.Event(), threading.Event()
    prepare = opening.prepare_open_file

    def delayed(*args, **kwargs):
        result = prepare(*args, **kwargs)
        ready.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(opening, "prepare_open_file", delayed)
    start(project, host, [path])
    try:
        wait(project, ready.is_set)
        assert not project.ctx.project_sources
        host.context = SimpleNamespace()
    finally:
        release.set()
    wait(project, lambda: not host.opener._running)
    assert not project.ctx.project_sources
    assert not project.ctx.slots


def test_cancel_dialog_starts_no_worker(project, host):
    dialog = host.opener.open()
    dialog.reject()
    project.app.processEvents()
    assert not host.workers
    assert not host.opener._dialogs


def test_revision_changed_during_preparation_rejects_commit(project, host, monkeypatch):
    path = source_file(project.root, "binary.eet")
    ready, release = threading.Event(), threading.Event()
    prepare = opening.prepare_open_file

    def delayed(*args, **kwargs):
        result = prepare(*args, **kwargs)
        ready.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(opening, "prepare_open_file", delayed)
    start(project, host, [path])
    try:
        wait(project, ready.is_set)
        added = project.ctx.project_commands.add_source(ProjectSourceRequest(str(project.source)), project.request)
        assert added.is_success, added.diagnostics
    finally:
        release.set()
    wait(project, lambda: not host.opener._running)
    assert len(project.ctx.project_sources) == 1
    assert not project.ctx.slots
    assert "已变化" in host.messages[-1]


def test_commit_uses_prepared_snapshot_after_original_disappears(project, host, monkeypatch):
    path = source_file(project.root, "binary.eet")
    content = path.read_bytes()
    prepare = opening.prepare_open_file

    def remove_after_prepare(*args, **kwargs):
        result = prepare(*args, **kwargs)
        path.unlink()
        return result

    monkeypatch.setattr(opening, "prepare_open_file", remove_after_prepare)
    start(project, host, [path])
    wait(project, lambda: not host.opener._running)
    assert project.ctx.active_slot.source_snapshot.content == content, host.messages
    assert len(project.ctx.project_sources) == 1


def test_dialog_from_previous_context_cannot_submit(project, host):
    dialog = host.opener.open()
    dialog.source_input.setText(str(project.source))
    host.context = SimpleNamespace()
    dialog.accept()
    project.app.processEvents()
    assert not host.workers
    assert "已变化" in host.messages[-1]
