from dataclasses import replace
from pathlib import Path
import time
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
import pytest

from tests.bsa_fixtures import write_bsa
from tests.integration.publish.test_bsa_localized_write import _strings as strings_bytes
from tests.plugin_fixtures import write_plugin
from tests.ui.fixtures.project_runtime import project_window_dependencies
from tests.ui.test_parse_migrations import _localized_plugin
from transbridge.application.io.plugin_localized_sources import LOCALIZED_RESOURCE_FINGERPRINTS
from transbridge.application.projects import ProjectSourceRequest
from transbridge.application.projects.source_extraction import extract_source
from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer
from transbridge.persistence.project_store.connection import project_connection
from transbridge.persistence.v2.ids import ProjectId, VariantId
from transbridge.ui.coordinators.project_coordinator import ProjectCoordinator
from transbridge.ui.main_window import MainWindow
from transbridge.ui.shell.file_desk_source import FileDeskSource


class _Host(QWidget):
    start_foreground_task = MainWindow.start_foreground_task
    foreground_worker = MainWindow.foreground_worker
    project_open_worker = MainWindow.project_open_worker
    save_worker = MainWindow.save_worker
    workers = MainWindow.workers

    def __init__(self, deps):
        super().__init__()
        self.context = self._ctx = deps["app_context"]
        self.app_runtime = deps["runtime"]
        self.runtime_context = deps["runtime_context"]
        self.project_commands = self.app_runtime.use_cases.resolve("gui_project_commands")
        self.current_project_opener = self.app_runtime.use_cases.resolve("current_project_opener")
        self.close_pending = False
        self.workbench = self._workbench = SimpleNamespace(
            show_step2_progress=lambda *_: None, hide_step2_progress=lambda: None, setEnabled=lambda _: None
        )
        self.foreground_worker = self.project_open_worker = self.save_worker = None
        self.workers = []
        self.messages = []
        self.project_coordinator = ProjectCoordinator(self)
        self.opener = FileDeskSource(self)

    def show_message(self, message, **_):
        self.messages.append(message)

    def open(self, path):
        self.opener.open_path(str(path))
        deadline = time.monotonic() + 10
        while self.opener.busy and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.005)
        assert not self.opener.busy, self.messages
        QApplication.processEvents()


@pytest.fixture
def host(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        "transbridge.ui.context.ParatranzConfig.create_or_load", lambda: SimpleNamespace(token="", user_id=None)
    )
    window = _Host(project_window_dependencies(tmp_path))
    yield window
    for worker in window.workers:
        worker.wait(5000)
    app.processEvents()
    window.context.close_projection()
    window.app_runtime.close()
    window.close()


def test_source_first_open_switch_and_reopen_use_real_saved_contents(host, tmp_path, monkeypatch):
    source = write_plugin(tmp_path / "Original.esp", [(0x800, "Npc", "First")])
    twin = tmp_path / "other" / source.name
    twin.parent.mkdir()
    write_plugin(twin, [(0x800, "Npc", "Second")])
    changes = []
    host.opener.changed.connect(lambda: changes.append(host.opener.busy))
    monkeypatch.setattr("transbridge.ui.shell.file_desk_source.QFileDialog.getOpenFileName", lambda *_: ("", ""))
    host.opener.open_source()
    assert not changes and host.context.active_project_id is None

    host.open(source)
    first = host.context.active_project_id
    assert first and host.context.active_slot.reference_path == str(source), host.messages
    assert [entry.original for entry in host.context.collection] == ["First"]
    host.open(twin)
    assert host.context.active_project_id != first and [e.original for e in host.context.collection] == ["Second"]
    assert len(host.context.project_sources) == 1
    host.open(source)
    assert host.context.active_project_id == first and Path(host.context.active_slot.reference_path) == source
    assert [entry.original for entry in host.context.collection] == ["First"]
    assert len(host.context.project_catalog.list_projects().projects) == 2
    assert changes == [True, False] * 3


def test_replaced_or_invalid_source_does_not_replace_saved_translation(host, tmp_path):
    source = write_plugin(tmp_path / "Example.esp", [(0x800, "Npc", "Before")])
    host.open(source)
    first = host.context.active_project_id
    source.write_bytes(b"invalid")
    host.open(source)
    assert host.context.active_project_id == first and [e.original for e in host.context.collection] == ["Before"]
    assert any("无法打开源文件" in text for text in host.messages)
    write_plugin(source, [(0x800, "Npc", "After")])
    host.open(source)
    assert host.context.active_project_id != first and [e.original for e in host.context.collection] == ["After"]
    assert len(host.context.project_catalog.list_projects().projects) == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_changed_loose_strings_open_new_project_and_preserve_saved_translation(host, tmp_path, legacy):
    source = tmp_path / "Localized.esp"
    _localized_plugin(source, 1)
    original_plugin = source.read_bytes()
    strings = tmp_path / "Strings" / "Localized_English.strings"
    strings.parent.mkdir()
    original_strings = strings_bytes({1: b"Before"}, "strings")
    strings.write_bytes(original_strings)

    host.open(source)
    first = host.context.active_project_id
    entry = next(iter(host.context.collection))
    assert entry.original == "Before"
    assert host.context.update_projected_entry(entry.identity, translation="旧译文", stage=1).is_success
    saved = host.project_commands.save(host.runtime_context, include_entry_delta=True)
    assert saved.is_success, saved.diagnostics
    QApplication.processEvents()
    assert not host.context.dirty

    (project,) = host.context.project_catalog.list_projects().projects
    with project_connection(Path(project.path), write=legacy) as db:
        fact = (f"$.{LOCALIZED_RESOURCE_FINGERPRINTS}",)
        assert db.execute("SELECT json_type(format_fields, ?) FROM source", fact).fetchone()[0] == "array"
        if legacy:
            db.execute("UPDATE source SET format_fields = json_remove(format_fields, ?)", fact)

    host.open(source)
    assert host.context.active_project_id == first and not host.messages
    strings.write_bytes(strings_bytes({1: b"After!"}, "strings"))
    assert source.read_bytes() == original_plugin
    host.open(source)
    second = host.context.active_project_id
    assert second != first and not host.messages
    assert [(entry.original, entry.translation) for entry in host.context.collection] == [("After!", "")]

    strings.write_bytes(original_strings)
    host.open(source)
    assert host.context.active_project_id == first
    assert [(entry.original, entry.translation) for entry in host.context.collection] == [("Before", "旧译文")]
    assert len(host.context.project_catalog.list_projects().projects) == 2


def test_localized_reopen_uses_selected_loose_and_archive_members(host, tmp_path):
    source = tmp_path / "Localized.esp"
    _localized_plugin(source, 1)
    member = "strings/localized_english.strings"
    unrelated = "textures/other.dds"
    archive = write_bsa(
        source.with_suffix(".bsa"), {member: strings_bytes({1: b"Shadowed"}, "strings"), unrelated: b"before"}
    )
    strings = tmp_path / "Strings" / "Localized_English.strings"
    strings.parent.mkdir()
    strings.write_bytes(strings_bytes({1: b"Loose"}, "strings"))

    host.open(source)
    loose_id = host.context.active_project_id
    assert [entry.original for entry in host.context.collection] == ["Loose"]
    archive_strings = strings_bytes({1: b"Packed"}, "strings")
    write_bsa(archive, {member: archive_strings, unrelated: b"before"})
    host.open(source)
    assert host.context.active_project_id == loose_id

    strings.unlink()
    host.open(source)
    archive_id = host.context.active_project_id
    assert archive_id != loose_id
    assert [entry.original for entry in host.context.collection] == ["Packed"]
    write_bsa(archive, {member: archive_strings, unrelated: b"after"})
    host.open(source)
    assert host.context.active_project_id == archive_id

    write_bsa(archive, {member: strings_bytes({1: b"New packed text"}, "strings"), unrelated: b"after"})
    host.open(source)
    assert host.context.active_project_id not in (loose_id, archive_id)
    assert [entry.original for entry in host.context.collection] == ["New packed text"]
    assert len(host.context.project_catalog.list_projects().projects) == 3


def test_localized_matches_keep_the_correct_project_and_source(host, tmp_path, monkeypatch):
    source = tmp_path / "Localized.esp"
    _localized_plugin(source, 1)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "Localized_English.strings").write_bytes(strings_bytes({1: b"English name"}, "strings"))
    french = strings / "Localized_French.strings"
    french.write_bytes(strings_bytes({1: b"French name"}, "strings"))
    primary = write_plugin(tmp_path / "Primary.esp", [(0x900, "Primary", "Primary source")])
    anchor = write_plugin(tmp_path / "Anchor.esp", [(0xA00, "Anchor", "Separate project")])
    selected = ProjectSourceRequest(str(source))
    candidates = (
        ("A English", (selected,)),
        ("B Multi-source", (ProjectSourceRequest(str(primary)), selected)),
        ("C French", (ProjectSourceRequest(str(source), options=(("language", "french"),)),)),
    )
    prepare = TranslationIoProjectSourcePreparer().prepare_source
    for index, (name, sources) in enumerate(candidates):
        project_id = ProjectId(f"candidate-{index}")
        extracted = tuple(
            extract_source(prepare(request, host.runtime_context, role="primary", common_options=()))
            for request in sources
        )
        store = host.context.project_catalog.projects.store_for(project_id)
        store.create(project_id, name, VariantId("main"), "Main", extracted)
    host.open(anchor)
    assert host.context.active_slot.reference_path == str(anchor)
    french.write_bytes(strings_bytes({1: b"Changed French name"}, "strings"))

    def choose(_parent, _title, _label, projects, *_):
        assert projects == ["A English", "B Multi-source"]
        return "B Multi-source", True

    monkeypatch.setattr("transbridge.ui.shell.file_desk_source.QInputDialog.getItem", choose)
    host.open(source)
    chosen = next(
        project for project in host.context.project_catalog.list_projects().projects if project.name == "B Multi-source"
    )
    assert host.context.active_project_id == chosen.project_id
    assert host.context.active_slot.reference_path == str(source)
    assert [entry.original for entry in host.context.collection] == ["English name"]


def test_localized_reopen_respects_input_path_grant(host, tmp_path, caplog):
    source = tmp_path / "Localized.esp"
    _localized_plugin(source, 1)
    strings = tmp_path / "Strings" / "Localized_English.strings"
    strings.parent.mkdir()
    strings.write_bytes(strings_bytes({1: b"Saved name"}, "strings"))
    host.open(source)
    initial = host.context.active_project_id
    assert initial
    entry = next(iter(host.context.collection))
    assert host.context.update_projected_entry(entry.identity, translation="未保存", stage=1).is_success
    host.messages.clear()
    caplog.clear()

    host.runtime_context = replace(host.runtime_context, authorized_roots=(str(source),))
    host.open(source)
    assert "PATH_OUTSIDE_GRANT" in caplog.text
    (message,) = host.messages
    assert "超出授权范围" in message and "Strings" in message and "授权访问所在目录" in message
    assert "PATH_OUTSIDE_GRANT" not in message and str(tmp_path) not in message
    assert host.context.active_project_id == initial
    assert host.context.dirty and next(iter(host.context.collection)).translation == "未保存"
    assert len(host.context.project_catalog.list_projects().projects) == 1


def test_xml_can_open_as_first_file_with_original_translation_intact(host, tmp_path):
    source = tmp_path / "Localized.xml"
    source.write_text(
        "<SSTXMLRessources><Content><String><EDID>Npc</EDID><REC>NPC_:FULL</REC>"
        "<Source>Hello</Source><Dest>你好</Dest></String></Content></SSTXMLRessources>",
        encoding="utf-8",
    )
    host.open(source)
    assert host.context.active_slot.format_id.value == "xml.xt", host.messages
    assert [(entry.original, entry.translation) for entry in host.context.collection] == [("Hello", "你好")]


@pytest.mark.parametrize("confirm_save", [False, True])
def test_new_source_cancel_or_save_failure_keeps_unsaved_translation(host, tmp_path, monkeypatch, confirm_save):
    source = write_plugin(tmp_path / "Old.esp", [(0x800, "Npc", "Old")])
    next_source = write_plugin(tmp_path / "Next.esp", [(0x800, "Npc", "Next")])
    host.open(source)
    entry = next(iter(host.context.collection))
    assert host.context.update_projected_entry(entry.identity, translation="未保存", stage=1).is_success
    expected = QMessageBox.StandardButton.Save if confirm_save else QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(QMessageBox, "question", lambda *_: expected)
    saves = []

    def failed_save(*, on_finished):
        saves.append(True)
        on_finished(False)
        return True

    monkeypatch.setattr(host, "save_current_project_async", failed_save, raising=False)
    host.open(next_source)
    assert bool(saves) == confirm_save
    assert host.context.dirty and next(iter(host.context.collection)).translation == "未保存"
    assert host.context.active_slot.reference_path == str(source)
    assert len(host.context.project_catalog.list_projects().projects) == 1
