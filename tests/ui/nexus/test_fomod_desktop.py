"""Pass a reviewed installer through the desktop without a real Nexus connection."""

from dataclasses import replace
from functools import partial
from pathlib import Path
from zipfile import ZipFile

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel
import pytest

from tests.contracts.config.test_unified_repository import MemoryStore
from tests.integration.nexus.test_publish_protocol import KEY, SyntheticNexus
from tests.plugin_fixtures import write_plugin
from tests.ui.test_file_desk_integration import desk_window as desk_fixture
from tests.ui.test_project_creation_reuse import _until
from transbridge.application import fomod
from transbridge.bootstrap.nexus import build_nexus_client
from transbridge.bootstrap.nexus_services import NexusServices
from transbridge.config.nexus import NexusConfig
from transbridge.config.repository import ConfigRepository
from transbridge.persistence.nexus import ReleaseStore
from transbridge.ui.nexus.release_dialog import ReleasePage
from transbridge.ui.nexus.release_review import ReleaseReview
from transbridge.ui.operations import production
from transbridge.ui.tools.fomod.fomod_panel import FomodPanel

desk_window = desk_fixture


def _installers(root):
    plugin = write_plugin(
        root / "Sample.esp",
        [(0x800, "Iron", "Iron Sword"), (0x801, "Steel", "Steel Shield"), (0x802, "Gold", "Golden Ring")],
    )
    source = root / "installer.zip"
    with ZipFile(source, "w") as archive:
        archive.write(plugin, plugin.name)
        archive.writestr("fomod/ModuleConfig.xml", "<config><moduleName>Weapons</moduleName></config>")
    previous = root / "earlier-translation.zip"
    prior = write_plugin(root / "Prior.esp", [(0x800, "Iron", "铁剑")])
    with ZipFile(previous, "w") as archive:
        archive.write(prior, plugin.name)
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
    return source, previous


@pytest.fixture
def installer(desk_window, tmp_path, monkeypatch):
    server = SyntheticNexus(tmp_path, add=True)
    config = NexusConfig(
        ConfigRepository(tmp_path / "nexus.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()),
        client_factory=partial(build_nexus_client, transport=server),
    )
    config.apply(config.preferences, generation=0, verified=config.verify(KEY, generation=0))
    window = desk_window
    window.app_runtime.use_cases.register("nexus_config", config)
    monkeypatch.setattr("transbridge.nexus.uploads._storage_request", server.storage)
    monkeypatch.setattr(NexusServices, "journal", staticmethod(lambda: ReleaseStore(server.db)))
    draft = fomod.FomodTaskDraft
    monkeypatch.setattr(
        fomod, "FomodTaskDraft", lambda *a, **k: replace(draft(*a, **k), workspace_root=str(tmp_path / "work"))
    )
    engine = production._fomod_engine_factory

    def local_engine(rules, **options):
        return engine(rules, **{**options, "dictionary_base_dir": tmp_path / "dictionary"})

    monkeypatch.setattr(production, "_fomod_engine_factory", local_engine)
    panel = FomodPanel(window.context, window, operation_plan_facade=window.operation_plan_facade)
    source, previous = _installers(tmp_path)
    panel.prefill_new_archive(str(source))
    panel._old_edit.setText(str(previous))
    panel._ai_check.setChecked(False)
    panel._review_check.setChecked(True)
    panel.open()
    return panel, server


def _wait_for_report(panel, status):
    _until(lambda: panel._execution_status == "failed" or (panel._report and panel._report.status == status))
    assert panel._execution_status == "completed", panel._result_text.toPlainText()
    assert panel._report.status == status
    return panel.workspace.editor


def _review_installer(panel, server):
    output = Path(panel._out_edit.text())
    panel._analyze_btn.click()
    analysis = _wait_for_report(panel, "analysis")
    assert analysis.isVisible() and panel._plan_dialog._handoff is None
    assert not output.exists()
    analysis.continue_button.click()
    assert analysis.isVisible() and not output.exists()
    assert analysis.editor.original.toPlainText() == "Iron Sword"
    assert analysis.editor.text.toPlainText() == "铁剑"
    analysis.editor.use.click()
    analysis.continue_button.click()
    review = _wait_for_report(panel, "review")
    assert review.isVisible() and panel._plan_dialog._handoff is None
    assert not output.exists() and not server.writes
    review.query.setText("Weapons")
    assert review.editor.original.toPlainText() == "Weapons"
    review.editor.text.setPlainText("武器")
    review.query.setText("Steel Shield")
    assert review.editor.original.toPlainText() == "Steel Shield"
    review.editor.keep.click()
    review.continue_button.click()
    _wait_for_report(panel, "published")
    assert panel.workspace.pages.currentWidget() is panel._plan_dialog
    assert panel._plan_dialog._handoff is not None
    assert panel._plan_dialog._handoff.isVisible() and panel._plan_dialog._handoff.isEnabled()
    assert QApplication.activeModalWidget() is panel
    assert not server.reads and not server.writes and not server.db.exists()
    with ZipFile(output) as archive:
        assert "武器" in archive.read("fomod/ModuleConfig.xml").decode("utf-8")
        assert "铁剑".encode() in archive.read("Sample.esp")
    return output


def _open_release(window, panel):
    finished = QSignalSpy(panel.finished)
    QTest.keyClick(panel._plan_dialog._handoff, Qt.Key.Key_Space)
    _until(lambda: window.nexus_widget.current_page == "release")
    assert len(finished) == 1 and finished[0][0] == QDialog.DialogCode.Accepted
    assert QApplication.activeModalWidget() is None
    assert window.operation_plan_facade.active_plan_count == 0
    page = window.nexus_widget.currentWidget().widget()
    assert isinstance(page, ReleasePage) and page.isVisible()
    return page


def _preview(page):
    _until(page._review.isEnabled)
    page._review.click()
    _until(lambda: isinstance(QApplication.activeModalWidget(), ReleaseReview))
    preview = QApplication.activeModalWidget()
    text = "\n".join(label.text() for label in preview.findChildren(QLabel) if label.isVisible())
    QTest.keyClick(preview, Qt.Key.Key_Escape)
    _until(lambda: QApplication.activeModalWidget() is None)
    return text


def test_reviewed_installer_reaches_preview_but_does_not_authorize_an_upload(desk_window, installer):
    panel, server = installer
    output = _review_installer(panel, server)
    original = output.read_bytes()
    page = _open_release(desk_window, panel)
    _until(lambda: page._archive is not None)
    assert Path(page._archive.path) == output and output.read_bytes() == original
    summary = page._archive.fomod
    assert summary is not None and summary.scope == "all" and not summary.partial
    assert "FOMOD" in page._inputs.archive_info.text() and "未译 1 条" in page._inputs.archive_info.text()
    plugins = summary.plugins
    assert (plugins.total, plugins.translated, plugins.kept, plugins.untranslated, plugins.failed) == (3, 1, 1, 1, 0)
    assert (summary.xml.total, summary.xml.translated) == (1, 1)
    assert not server.writes and not server.db.exists()
    page._inputs.browse.click()
    mods = desk_window.nexus_widget.currentWidget().widget()
    mods._refresh.click()
    _until(lambda: mods._mods.count() == 1)
    mods._mods.setCurrentRow(0)
    mods._open.click()
    _until(mods._release.isEnabled)
    mods._release.click()
    page._fields.name.setText("Chinese")
    page._fields.version.setText("1.1")
    text = _preview(page)
    assert output.name in text and "FOMOD" in text
    assert "插件" in text and "安装界面" in text
    assert "已翻译 1 / 3 条" in text and "已翻译 1 / 1 条" in text
    assert "保留原文 1 条" in text and "未译 1 条" in text
    assert server.reads and not server.writes and not server.db.exists()
    desk_window.nexus_coordinator.open_archive(server.archive)
    _until(lambda: page._archive is not None)
    assert page._archive.fomod is None
    changed = _preview(page)
    assert server.archive.name in changed and "FOMOD" not in changed
    assert not server.writes and not server.db.exists() and output.read_bytes() == original


def test_replaced_installer_cannot_use_an_earlier_review(desk_window, installer):
    panel, server = installer
    output = _review_installer(panel, server)
    output.write_bytes(server.archive.read_bytes())
    page = _open_release(desk_window, panel)
    _until(lambda: "审校结果不符" in page._inputs.archive_info.text())
    assert page._archive is None and not page._review.isEnabled()
    assert not page._inputs.members.model().rowCount()
    assert not server.reads and not server.writes and not server.db.exists()
