from pathlib import Path
import time
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
import pytest

from tests.plugin_fixtures import write_plugin
from tests.ui.fixtures.project_runtime import project_window_dependencies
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
