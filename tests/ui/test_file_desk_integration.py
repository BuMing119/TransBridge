from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton
import pytest

from tests.plugin_fixtures import write_plugin
from tests.ui.test_project_creation_reuse import _until
from transbridge.application.contracts import RequestContext
from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.bootstrap import build_runtime
from transbridge.persistence import WorkspaceState
from transbridge.ui.app import create_workbench_context
from transbridge.ui.main_window import MainWindow
from transbridge.ui.shell.file_desk_view import FileDeskView
from transbridge.ui.tools.fomod import FomodPanel


@pytest.fixture
def desk_window(tmp_path, monkeypatch, request):
    config = SimpleNamespace(token="", user_id=None, base_url="https://example.invalid/api")
    monkeypatch.setattr("transbridge.ui.context.ParatranzConfig.create_or_load", lambda: config)
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.restore_state", lambda _: None)
    monkeypatch.setattr(
        "transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: tmp_path / "workspace.json"
    )
    saved_mode = getattr(request, "param", None)
    if saved_mode is not None:
        workspace = WorkspaceState.load(tmp_path / "workspace.json")
        workspace.last_session["interface_mode"] = saved_mode
        workspace.save()
    runtime = build_runtime({"persistence_v2_root": tmp_path / "data", "ui_config_path": tmp_path / "config.ini"})
    runtime_request = RequestContext("gui", run_id="file-desk", authorized_roots=(str(tmp_path),))
    window = MainWindow(
        app_context=create_workbench_context(runtime, runtime_request), runtime=runtime, runtime_context=runtime_request
    )
    window.show()
    window._window_lifecycle.auto_saver.stop()
    if saved_mode is None:
        window.show_start_center()
        _mode(window, "Simple").click()
        assert isinstance(window.central_stack.currentWidget(), FileDeskView)
    try:
        yield window
    finally:
        _until(
            lambda: (
                window.foreground_worker is None and window.project_open_worker is None and window.save_worker is None
            )
        )
        window.tool_windows.dispose(wait_for_worker=True)
        window.context.close_projection()
        window.status_presenter.close()
        window._window_lifecycle._close_ready = True
        window.close()
        window.deleteLater()
        runtime.close()
        QApplication.processEvents()


def _button(window, action):
    return window.central_stack.currentWidget().findChild(QPushButton, f"fileDesk_{action}")


def _mode(window, name):
    return window.findChild(QPushButton, f"shell{name}Mode")


def _open_plugin(window, tmp_path, monkeypatch):
    plugin = write_plugin(tmp_path / "Original.esp", [(0x800, "Npc", "Hello")])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(plugin), ""))
    _button(window, "source").click()
    _until(lambda: window.context.active_slot and not window._file_desk._source.busy)
    return plugin


@pytest.mark.parametrize("desk_window", ["standard"], indirect=True)
def test_translation_menu_opens_fomod_from_an_empty_start_page(desk_window):
    window = desk_window
    assert window.context.active_slot is None
    window.menuBar().expand()
    menu = next(action.menu() for action in window.menuBar().actions() if action.text() == "翻译")
    (action,) = [item for item in menu.actions() if item.text() == "翻译 FOMOD 安装包…"]
    opened = []

    def close_panel():
        panel = QApplication.activeModalWidget()
        if panel is not None:
            opened.append(type(panel))
            panel.close()

    QTimer.singleShot(0, close_panel)
    action.trigger()
    QApplication.processEvents()
    assert opened == [FomodPanel]
    assert window.central_stack.currentWidget() is window.start_center


def test_offline_file_stays_open_across_workbenches(desk_window, tmp_path, monkeypatch):
    window = desk_window
    desk = window.central_stack.currentWidget()
    account = window.findChild(QPushButton, "shellParaTranzAccount")
    assert _button(window, "source").isVisible() and account.isVisible() and account.isEnabled()
    assert not _button(window, "ai").isVisible()
    assert not window.mode_tabs.navigation.isVisible() and not window.menuBar().compact_action.isVisible()
    _open_plugin(window, tmp_path, monkeypatch)
    _until(lambda: _button(window, "export").isEnabled())
    assert window.central_stack.currentWidget() is desk
    assert "Original.esp" in desk._source.toolTip()
    assert "1 条原文" in desk._summary.text()
    assert all(_button(window, key).isEnabled() for key in ("ai", "import", "export", "project"))
    assert not _button(window, "upload").isEnabled() and not _button(window, "download").isEnabled()
    slot = window.context.active_slot
    _mode(window, "Standard").click()
    assert window.central_stack.currentWidget() is window.start_center and window.mode_tabs.navigation.isVisible()
    assert window.menuBar().compact_action.isVisible() or window.menuBar().is_expanded
    window.show_workbench()
    _mode(window, "Simple").click()
    assert window.central_stack.currentWidget() is desk and window.context.active_slot is slot
    _mode(window, "Standard").click()
    assert window.central_stack.currentWidget() is window.workbench and window.context.active_slot is slot


def test_current_project_card_opens_saved_directory_and_workbench_settings(desk_window, tmp_path, monkeypatch):
    window = desk_window
    _open_plugin(window, tmp_path, monkeypatch)
    _mode(window, "Standard").click()
    window.show_start_center(user_requested=True)
    current = window.start_center._landing_page._current
    _until(lambda: current.directory_button.isVisible() and current.progress.isVisible())
    assert current.numbers.text() == "0 / 1 条已翻译 · 0%"
    visited = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: visited.append(Path(url.toLocalFile())) or True)
    current.directory_button.click()
    assert len(visited) == 1 and visited[0].is_dir() and visited[0].is_relative_to(tmp_path)
    current.settings_button.click()
    assert window.central_stack.currentWidget() is window.workbench
    assert window.workbench._project_configuration.panel.isVisible()


def test_header_stays_put_and_background_standard_navigation_preserves_simple_mode(desk_window):
    window = desk_window
    standard, simple = _mode(window, "Standard"), _mode(window, "Simple")
    desk = window.central_stack.currentWidget()
    for mode in (standard, simple):
        assert mode.isVisibleTo(window) and window.rect().contains(mode.mapTo(window, mode.rect().center()))
    assert simple.isChecked()
    window.show_workbench()
    assert simple.isChecked() and window.central_stack.currentWidget() is desk
    simple_pos = simple.mapTo(window, QPoint())
    QTest.keyClick(standard, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert standard.isChecked() and window.central_stack.currentWidget() is window.workbench
    assert simple.mapTo(window, QPoint()) == simple_pos
    window.mode_tabs.setCurrentWidget(window.paratranz_widget)
    simple.click()
    standard.click()
    assert window.central_stack.currentWidget() is window.paratranz_widget


@pytest.mark.parametrize("width", [540, 1024])
def test_header_groups_menu_on_left_and_mode_and_account_on_right(desk_window, width):
    window = desk_window
    bar = window.menuBar()
    standard, simple = _mode(window, "Standard"), _mode(window, "Simple")
    account = window.findChild(QPushButton, "shellParaTranzAccount")
    standard.click()
    window.resize(width, 700)
    bar.setFixedWidth(width)
    QApplication.processEvents()
    bar.collapse()
    QApplication.processEvents()

    def rect(control):
        return control.rect().translated(control.mapTo(bar, QPoint()))

    positions = [rect(control) for control in (standard, simple, account)]
    assert bar.width() == width
    assert bar.actionGeometry(bar.compact_action).center().x() < bar.width() / 4
    assert bar.actionGeometry(bar.compact_action).right() < positions[0].left()
    assert positions[0].right() < positions[1].left() < positions[1].right() < positions[2].left()
    assert 0 <= bar.width() - positions[2].right() < 24
    for action in (bar.expand, simple.click, standard.click):
        action()
        QApplication.processEvents()
        assert [rect(control) for control in (standard, simple, account)] == positions


@pytest.mark.parametrize("desk_window", ["simple", "old-preference"], indirect=True)
def test_window_restores_saved_mode_and_skips_unrecognized_values(desk_window):
    window = desk_window
    workspace = window.context.workspace
    assert _mode(window, "Simple").isChecked() == (workspace.last_session["interface_mode"] == "simple")
    assert window._file_desk.active == (workspace.last_session["interface_mode"] == "simple")
    _mode(window, "Simple").click()
    _mode(window, "Standard").click()
    assert workspace.last_session["interface_mode"] == "standard"
    _mode(window, "Simple").click()
    assert workspace.last_session["interface_mode"] == "simple"


def test_restore_failure_is_visible_from_simple_mode_until_a_file_opens(desk_window, tmp_path, monkeypatch):
    window = desk_window
    window.show_start_center_recovery_failed("PROJECT_MISSING", "找不到上次打开的文件。")
    assert _mode(window, "Simple").isChecked()
    assert "找不到上次打开的文件" in window._file_desk.view._status.text()
    assert _button(window, "source").isEnabled()
    _mode(window, "Standard").click()
    assert window.central_stack.currentWidget() is window.start_center
    _mode(window, "Simple").click()
    _open_plugin(window, tmp_path, monkeypatch)
    assert "找不到上次打开的文件" not in window._file_desk.view._status.text()
    _mode(window, "Standard").click()
    landing = window.start_center._landing_page
    assert landing._return_button.isVisible() and not landing._status_label.isVisible()


def test_project_choice_after_login_binds_current_file_and_unlocks_transfers(desk_window, tmp_path, monkeypatch):
    window = desk_window
    context = window.context
    _open_plugin(window, tmp_path, monkeypatch)
    visits = []
    callbacks = []

    def settings(page, *, on_verified):
        assert page == "paratranz"
        callbacks.append(on_verified)

    class ProjectChoice:
        def __init__(self, ctx, _catalog, revision, parent, *, binding_selection, **_):
            visits.append(parent)
            self.binding_selection = binding_selection
            self.target_context = (binding_selection.catalog_key.endpoint, ctx.config.user_id, revision)
            self.verified_project = ParaTranzProject(37, "黎明汉化")

        def exec(self):
            return True

    monkeypatch.setattr(window.tool_windows, "show_ui_settings", settings)
    for level in ("warning", "critical"):
        monkeypatch.setattr(QMessageBox, level, lambda _parent, title, detail: pytest.fail(f"{title} · {detail}"))
    monkeypatch.setattr("transbridge.ui.workbench.remote_target_view.ParaTranzTargetDialog", ProjectChoice)
    _button(window, "project").click()
    assert len(callbacks) == 1 and not visits
    desk = window.central_stack.currentWidget()
    _mode(window, "Standard").click()
    window.show_start_center(user_requested=True)
    _mode(window, "Simple").click()
    _button(window, "project").click()
    context.config.token = "offline-test"
    context.config.user_id = 42
    context.current_user = {"id": 42, "nickname": "译者"}
    callbacks[0]()
    assert not visits
    callbacks[1]()
    _until(lambda: _button(window, "download").isEnabled())
    assert visits == [desk]
    assert context.resolve_paratranz_target().project_id == 37
    assert desk._project.toolTip() == "黎明汉化" and _button(window, "upload").isEnabled()
    context.current_user = None
    assert not _button(window, "upload").isEnabled() and not _button(window, "download").isEnabled()
    assert _button(window, "ai").isEnabled()


def test_simple_mode_drops_plugin_directly_without_project_dialog(desk_window, tmp_path, monkeypatch):
    window = desk_window
    plugin = write_plugin(tmp_path / "Dropped.esp", [(0x800, "Npc", "Drop Hello")])
    monkeypatch.setattr(
        "transbridge.ui.shell.drop_controller.PluginDropDialog",
        lambda *args, **kwargs: pytest.fail("simple mode drop must not open PluginDropDialog"),
    )
    drop_controller = window._intent_composition._drop_controller
    drop_controller.binding.inspect_paths((str(plugin),))
    _until(lambda: window.context.active_slot is not None and not window._file_desk._source.busy)
    desk = window.central_stack.currentWidget()
    assert isinstance(desk, FileDeskView)
    assert "Dropped.esp" in desk._source.toolTip()


def test_simple_mode_progress_updates_and_workbench_handoff(desk_window, tmp_path, monkeypatch):
    window = desk_window
    _open_plugin(window, tmp_path, monkeypatch)
    desk = window._file_desk.view
    _until(lambda: desk._progress_numbers.full_text == "0 / 1 条已翻译 · 0%")
    entry = next(iter(window.context.collection))
    assert window.context.update_projected_entry(entry.identity, translation="你好", stage=1).is_success
    _until(lambda: desk._progress_numbers.full_text == "1 / 1 条已翻译 · 100%" and desk._dirty_badge.isVisible())
    _button(window, "open_workbench").click()
    assert _mode(window, "Standard").isChecked()
    assert window.central_stack.currentWidget() is window.workbench


def test_simple_mode_settings_and_theme_preserve_header_geometry(desk_window, monkeypatch):
    window = desk_window
    bar = window.menuBar()
    controls = (
        _mode(window, "Standard"),
        _mode(window, "Simple"),
        window.findChild(QPushButton, "shellParaTranzAccount"),
    )

    def rect(control):
        return control.rect().translated(control.mapTo(bar, QPoint()))

    before = [rect(control) for control in controls]
    opened = []
    monkeypatch.setattr(
        window.tool_windows, "show_ui_settings", lambda section="appearance", **_: opened.append(section)
    )
    _button(window, "settings").click()
    assert opened == ["ai_service"]

    from transbridge.config.ui_preferences import ThemeMode
    from transbridge.ui.foundation.model import ThemeScheme
    from transbridge.ui.foundation.theme_service import ThemeApplyStatus

    applied = []

    class _FakeTheme:
        def snapshot(self):
            return SimpleNamespace(effective_scheme=ThemeScheme.LIGHT, theme_id="default")

        def set_preference(self, preference, *, persist=True):
            applied.append((preference.mode, preference.theme_id, persist))
            return SimpleNamespace(status=ThemeApplyStatus.APPLIED, persisted=True, diagnostics=())

    assert not _button(window, "theme").isVisible()
    monkeypatch.setattr(window, "ui_foundation", SimpleNamespace(theme=_FakeTheme()), raising=False)
    window._file_desk.refresh()
    assert _button(window, "theme").isVisible()
    _button(window, "theme").click()
    QApplication.processEvents()
    assert applied == [(ThemeMode.DARK, "default", True)]
    assert [rect(control) for control in controls] == before


def test_simple_mode_switches_within_multi_source_project_and_opens_recent_source(desk_window, tmp_path, monkeypatch):
    window = desk_window
    first = write_plugin(tmp_path / "First.esp", [(0x800, "Npc0", "First One")])
    second = write_plugin(tmp_path / "Second.esp", [(0x801, "Npc1", "Second One"), (0x802, "Npc2", "Second Two")])
    other = write_plugin(tmp_path / "Other.esp", [(0x803, "Npc3", "Other One")])

    window._file_desk._source.open_path(str(first))
    _until(lambda: window.context.active_slot is not None and not window._file_desk._source.busy)
    assert window._intent_composition._drop_controller._source_add.start(
        str(second), window.context.active_version_identity
    )
    _until(lambda: len(window.context.slots) == 2 and not window.context.project_opening)

    desk = window._file_desk.view
    switcher = _button(window, "source_switcher")
    _until(lambda: switcher.isVisible() and desk._recent_menu.actions())
    assert switcher.text() == "2 / 2"
    assert desk._source.full_text == "Second.esp"
    _until(lambda: desk._progress_numbers.full_text == "0 / 2 条已翻译 · 0%")

    first_action = next(a for a in desk._source_menu.actions() if "First.esp" in a.text())
    first_action.trigger()
    _until(lambda: desk._source.full_text == "First.esp" and switcher.text() == "1 / 2")
    _until(lambda: desk._progress_numbers.full_text == "0 / 1 条已翻译 · 0%")

    assert window.project_commands.save(window.runtime_context).is_success
    window._file_desk._refresh_snapshot()
    _until(lambda: any(len(item.sources) == 2 for item in window._file_desk._directory.projects))
    multi_project = next(item for item in window._file_desk._directory.projects if len(item.sources) == 2)
    second_source_id = next(sid for sid, name in multi_project.sources if name == "Second.esp")
    window._file_desk._source.open_path(str(other))
    _until(lambda: desk._source.full_text == "Other.esp" and not window._file_desk._source.busy)
    assert not switcher.isVisible()

    window._file_desk.open_recent_source(multi_project.path, second_source_id)
    _until(lambda: desk._source.full_text == "Second.esp" and switcher.isVisible())
    assert switcher.text() == "2 / 2"
