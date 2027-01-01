from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QFocusEvent, QMouseEvent, QShortcut
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget
import pytest

from transbridge.ui.shell import progressive_menu_bar as progressive_menu_module
from transbridge.ui.shell.action_catalog import (
    DEFAULT_ACTION_CATALOG,
    ActionSection,
    IntentId,
)
from transbridge.ui.shell.intent_composition import ShellIntentComposition
from transbridge.ui.shell.menu_builder import MenuBuilder, MenuCallbacks
from transbridge.ui.shell.progressive_menu_bar import ProgressiveMenuBar
from transbridge.ui.shell.status_presenter import StatusPresenter

_APP = QApplication.instance() or QApplication([])


@pytest.mark.parametrize("failure", ["start", "run"])
@pytest.mark.parametrize("use_callback", [True, False])
def test_foreground_failure_releases_workbench_without_exposing_exceptions(monkeypatch, failure, use_callback):
    from transbridge.ui.main_window import ApiWorker, MainWindow

    def start(worker):
        if failure == "start":
            raise RuntimeError("internal detail")
        worker.error.emit("internal detail")
        worker.finished.emit()

    monkeypatch.setattr(ApiWorker, "start", start)
    messages = []
    host = SimpleNamespace(
        _ctx=SimpleNamespace(),
        _foreground_worker=None,
        _save_worker=None,
        _project_open_worker=None,
        _workers=[],
        _workbench=Mock(),
        show_message=lambda message, *, error: messages.append(message),
    )
    finished = Mock()
    assert MainWindow.start_foreground_task(
        host,
        lambda: None,
        message="正在读取…",
        on_error=messages.append if use_callback else None,
        on_finished=finished,
    )
    assert len(messages) == 1 and "internal detail" not in messages[0]
    assert ("稍后重试" if failure == "start" else "核对处理结果") in messages[0]
    assert host._foreground_worker is None
    host._workbench.hide_step2_progress.assert_called_once()
    host._workbench.setEnabled.assert_called_with(True)
    finished.assert_called_once()


def _callbacks(calls: list[str]) -> MenuCallbacks:
    def callback(name: str):
        return lambda: calls.append(name)

    return MenuCallbacks(
        new_project=callback("new_project"),
        open_project=callback("open_project"),
        prepare_content=callback("prepare_content"),
        migrate=callback("migrate"),
        upload=callback("upload"),
        download=callback("download"),
        batch_download=callback("batch_download"),
        write=callback("write"),
        batch_write=callback("batch_write"),
        new_variant=callback("new_variant"),
        copy_variant=callback("copy_variant"),
        save_snapshot=callback("save_snapshot"),
        load_snapshot=callback("load_snapshot"),
        export_transbridge=callback("export"),
        import_transbridge=callback("import"),
        refresh_projects=callback("refresh"),
        show_appearance=callback("appearance"),
        show_config=callback("config"),
        open_ai_translator=callback("ai"),
        toggle_smart_assistant=callback("assistant"),
        open_dictionary=callback("dictionary"),
        open_history_search=callback("history_search"),
        open_fomod=callback("fomod"),
        show_user=callback("user"),
        show_mails=callback("mails"),
        show_about=callback("about"),
        open_log_folder=callback("logs"),
        check_update=callback("check_update"),
        manual_save=callback("save"),
        exit_app=callback("exit"),
        manage_variants=callback("versions"),
        manage_history=callback("snapshots"),
        open_project_properties=callback("properties"),
    )


def test_menu_builder_connects_each_intent_once() -> None:
    calls: list[str] = []
    window = QMainWindow()
    handles = MenuBuilder(window, _callbacks(calls)).build()

    handles.prepare_content.trigger()
    handles.upload.trigger()
    handles.smart_assistant.trigger()
    handles.dictionary.trigger()
    handles.history_search.trigger()
    handles.appearance.trigger()

    assert calls == ["prepare_content", "upload", "assistant", "dictionary", "history_search", "appearance"]
    assert handles.prepare_content.data() == IntentId.WORKBENCH_CONTENT_PREPARE.value
    assert handles.prepare_content.text() == "添加翻译文件…"
    assert handles.upload.text() == "上传…"
    assert handles.smart_assistant is handles.view_assistant
    assert handles.smart_assistant.shortcut().toString() == "Ctrl+Shift+I"
    assert handles.smart_assistant.data() == IntentId.VIEW_SMART_ASSISTANT.value
    assert handles.dictionary.data() == IntentId.TRANSLATION_DICTIONARY.value
    assert handles.dictionary.text() == "词典与历史搜索…"
    assert handles.dictionary.shortcut().isEmpty()
    assert handles.history_search.data() == IntentId.TRANSLATION_HISTORY_SEARCH.value
    assert handles.appearance.data() == IntentId.SETTINGS_APPEARANCE.value
    assert handles.appearance.text() == "通用设置…"
    assert handles.appearance.statusTip() == "管理外观、AI 服务、Embedding、ParaTranz 与默认参数"
    assert not any(shortcut.key().toString() == "Ctrl+K" for shortcut in window.findChildren(QShortcut))
    window.close()


def test_menu_builder_uses_task_oriented_top_level_navigation() -> None:
    window = QMainWindow()
    MenuBuilder(window, _callbacks([])).build()

    labels = [action.text() for action in window.menuBar().actions()]

    assert labels == ["工程", "翻译", "ParaTranz", "Nexus Mods", "视图", "设置", "帮助"]
    assert "小工具" not in labels
    assert "账户" not in labels
    window.close()


def test_menu_tree_has_independent_service_groups_and_keeps_legacy_handles() -> None:
    window = QMainWindow()
    calls = []
    handles = MenuBuilder(window, _callbacks(calls)).build()
    groups = (
        (
            "工程",
            ActionSection.PROJECT,
            (
                IntentId.PROJECT_CREATE,
                IntentId.PROJECT_OPEN,
                IntentId.PROJECT_SAVE,
                None,
                IntentId.WORKBENCH_CONTENT_PREPARE,
                IntentId.PROJECT_SOURCE_UPDATE,
                None,
                IntentId.PROJECT_VARIANT_MANAGE,
                IntentId.PROJECT_SNAPSHOT_MANAGE,
                IntentId.PROJECT_PROPERTIES,
                None,
                IntentId.PROJECT_IMPORT,
                IntentId.PROJECT_EXPORT,
                None,
                IntentId.PROJECT_DELETE,
                IntentId.APP_EXIT,
            ),
        ),
        (
            "翻译",
            ActionSection.TRANSLATION,
            (
                IntentId.SOURCE_MIGRATE,
                IntentId.TRANSLATION_AI,
                None,
                IntentId.TERMINOLOGY_WORKBENCH,
                IntentId.TRANSLATION_DICTIONARY,
                None,
                "存入词典",
                IntentId.TRANSLATION_DICTIONARY_APPLY,
                None,
                IntentId.PUBLISH_WRITE,
                IntentId.PUBLISH_WRITE_BATCH,
                None,
                IntentId.PUBLISH_FOMOD,
            ),
        ),
        (
            "ParaTranz",
            ActionSection.SYNC_PUBLISH,
            (
                IntentId.SYNC_UPLOAD,
                IntentId.SYNC_DOWNLOAD,
                None,
                IntentId.PROJECT_REFRESH,
                None,
                IntentId.SETTINGS_ACCOUNT,
                IntentId.SETTINGS_MESSAGES,
            ),
        ),
        (
            "Nexus Mods",
            ActionSection.NEXUS,
            (
                IntentId.NEXUS_MODS,
                IntentId.NEXUS_RELEASE,
                IntentId.NEXUS_HISTORY,
                IntentId.NEXUS_TRANSLATIONS,
                None,
                IntentId.NEXUS_BIND,
                IntentId.NEXUS_CHECK,
                IntentId.NEXUS_SOURCE_UPDATE,
                None,
                IntentId.NEXUS_PACKAGE,
                IntentId.SETTINGS_NEXUS,
            ),
        ),
        ("视图", ActionSection.VIEW, (IntentId.VIEW_SMART_ASSISTANT, IntentId.TASK_OPEN_ACTIVITY)),
        (
            "设置",
            ActionSection.SETTINGS,
            (
                IntentId.SETTINGS_APPEARANCE,
                None,
                IntentId.SETTINGS_SERVICES,
                IntentId.SETTINGS_TERMINOLOGY_ALIGNMENT,
                "翻译词典",
            ),
        ),
        (
            "帮助",
            ActionSection.HELP,
            (
                IntentId.HELP_CONTEXT,
                IntentId.HELP_OPEN_LOG_FOLDER,
                None,
                IntentId.HELP_CHECK_UPDATE,
                IntentId.HELP_ABOUT,
            ),
        ),
    )
    actions = {}
    shortcuts = []
    try:
        for top, (name, section, expected) in zip(window.menuBar().actions(), groups, strict=True):
            assert top.text() == name
            actual = []
            for action in top.menu().actions():
                if not action.isVisible():
                    continue
                if action.isSeparator():
                    actual.append(None)
                    continue
                if action.menu() is not None:
                    if name == "翻译":
                        assert action.menu().actions() == [handles.save_dictionary, handles.save_dictionary_batch]
                        assert handles.save_dictionary.data() == IntentId.TRANSLATION_DICTIONARY_SAVE.value
                        assert handles.save_dictionary_batch.data() == IntentId.TRANSLATION_DICTIONARY_SAVE_BATCH.value
                    else:
                        assert name == "设置"
                        assert action.menu() is handles.dictionary_settings
                    actual.append(action.text())
                    continue
                intent = IntentId(action.data())
                assert intent not in actions
                actions[intent] = action
                descriptor = DEFAULT_ACTION_CATALOG.get(intent)
                assert descriptor.section is section
                assert descriptor.label == action.text()
                assert ".transbridge" not in action.text()
                actual.append(intent)
                if action.shortcut().toString():
                    shortcuts.append(action.shortcut().toString())
            assert tuple(actual) == expected
        assert sorted(shortcuts) == ["Ctrl+Q", "Ctrl+R", "Ctrl+S", "Ctrl+Shift+I", "F1"]
        actions[IntentId.HELP_OPEN_LOG_FOLDER].trigger()
        for intent in (IntentId.PROJECT_VARIANT_MANAGE, IntentId.PROJECT_SNAPSHOT_MANAGE, IntentId.PROJECT_PROPERTIES):
            actions[intent].trigger()
        assert not handles.variant_menu.isVisible()
        handles.new_variant.trigger()
        handles.copy_variant.trigger()
        handles.save_snapshot.trigger()
        handles.load_snapshot.trigger()
        assert calls == [
            "logs",
            "versions",
            "snapshots",
            "properties",
            "new_variant",
            "copy_variant",
            "save_snapshot",
            "load_snapshot",
        ]
    finally:
        window.close()


def test_dictionary_menu_allows_batch_without_current_file_and_tracks_busy_commands(monkeypatch) -> None:
    calls = []

    class Context(QObject):
        collection_changed = pyqtSignal(object)
        collection = None

    class Commands(QObject):
        busy_changed = pyqtSignal()
        busy = False

        def save(self):
            calls.append("save")
            self.busy = True
            self.busy_changed.emit()

        def save_batch(self):
            calls.append("batch")

        def apply(self):
            calls.append("apply")

        def close(self):
            pass

    class Noop:
        def __getattr__(self, _name):
            return self

        def __call__(self, *_args, **_kwargs):
            return None

    commands = Commands()
    monkeypatch.setattr("transbridge.ui.shell.intent_composition.DictionaryCommands", lambda _: commands)
    window = QMainWindow()
    window.context = Context()
    for name in (
        "variant_coordinator",
        "project_transfer_coordinator",
        "operation_coordinator",
        "parse_coordinator",
        "update_controller",
        "show_about",
        "show_message",
        "tool_windows",
    ):
        setattr(window, name, Noop())
    window.tool_windows.open_dictionary = lambda _query: calls.append("lookup")
    composition = ShellIntentComposition(window)
    menu = MenuBuilder(window, composition.menu_callbacks()).build()
    composition.bind_dictionary_menu(menu)
    commands_intents = (IntentId.TRANSLATION_DICTIONARY_SAVE, IntentId.TRANSLATION_DICTIONARY_APPLY)
    try:
        assert menu.save_dictionary.text() == "存入当前文件"
        assert menu.save_dictionary_batch.text() == "批量存入词典…"
        assert menu.apply_dictionary.text() == "套用词典"
        assert not menu.save_dictionary.isEnabled()
        assert not menu.apply_dictionary.isEnabled()
        assert all(not composition.router.availability(intent).enabled for intent in commands_intents)
        assert menu.save_dictionary_batch.isEnabled()
        menu.save_dictionary_batch.trigger()
        assert calls.pop() == "batch"
        assert menu.dictionary.isEnabled()
        menu.dictionary.trigger()
        assert calls == ["lookup"]

        window.context.collection = []
        window.context.collection_changed.emit(window.context.collection)
        assert menu.save_dictionary.isEnabled()
        assert menu.apply_dictionary.isEnabled()
        assert all(composition.router.availability(intent).enabled for intent in commands_intents)
        menu.save_dictionary.trigger()
        assert not menu.save_dictionary.isEnabled()
        assert not menu.save_dictionary_batch.isEnabled()
        assert not menu.apply_dictionary.isEnabled()
        assert menu.dictionary.isEnabled()
        assert not composition.dispatch(IntentId.TRANSLATION_DICTIONARY_SAVE_BATCH).accepted
        assert not composition.dispatch(IntentId.TRANSLATION_DICTIONARY_APPLY).accepted
        assert calls == ["lookup", "save"]

        commands.busy = False
        commands.busy_changed.emit()
        assert menu.save_dictionary.isEnabled()
        assert menu.save_dictionary_batch.isEnabled()
        assert menu.apply_dictionary.isEnabled()
        menu.apply_dictionary.trigger()
        assert calls == ["lookup", "save", "apply"]

        window.context.collection = None
        window.context.collection_changed.emit(None)
        assert not menu.save_dictionary.isEnabled()
        assert not menu.apply_dictionary.isEnabled()
        assert menu.dictionary.isEnabled()
    finally:
        composition.close()
        window.close()


def test_shortcuts_trigger_existing_callbacks_once_in_both_menu_states() -> None:
    calls = []
    window = QMainWindow()
    central = QWidget()
    central.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    window.setCentralWidget(central)
    bar = ProgressiveMenuBar(window)
    window.setMenuBar(bar)
    MenuBuilder(window, _callbacks(calls)).build()
    bar.bind_existing_menus()
    try:
        window.show()
        window.activateWindow()
        central.setFocus()
        _APP.processEvents()
        QTest.mouseMove(central, QPoint(10, 10))
        bar.collapse()
        assert not bar.is_expanded
        ctrl = Qt.KeyboardModifier.ControlModifier
        expected = ["save", "refresh", "assistant", "exit"]
        for expand in (False, True):
            if expand:
                bar.expand()
            QTest.keyClick(central, Qt.Key.Key_S, ctrl)
            QTest.keyClick(central, Qt.Key.Key_R, ctrl)
            QTest.keyClick(central, Qt.Key.Key_I, ctrl | Qt.KeyboardModifier.ShiftModifier)
            QTest.keyClick(central, Qt.Key.Key_Q, ctrl)
            assert calls[-4:] == expected
        assert calls == expected * 2
    finally:
        window.close()


def test_progressive_menu_bar_reveals_existing_top_level_actions_in_place() -> None:
    window = QMainWindow()
    window.setCentralWidget(QWidget())
    bar = ProgressiveMenuBar(window, collapse_delay_ms=25)
    window.setMenuBar(bar)
    MenuBuilder(window, _callbacks([])).build()
    bar.bind_existing_menus()
    assert not bar.is_expanded
    assert bar.compact_action.isVisible()
    assert bar.compact_action.text().split() == ["≡", "菜单"]
    assert "TransBridge" not in bar.compact_action.text()
    assert not any(action.isVisible() for action in bar.menu_actions)
    window.resize(900, 500)
    window.show()
    _APP.processEvents()
    QTest.mouseMove(window.centralWidget(), QPoint(10, 10))
    bar.collapse()
    assert bar.collapse_timer.isSingleShot()
    assert bar.accessibleName() == "TransBridge 主菜单"

    QTest.mouseMove(bar, bar.actionGeometry(bar.compact_action).center())
    _APP.processEvents()

    assert bar.is_expanded
    assert not bar.compact_action.isVisible()
    assert [action.text() for action in bar.menu_actions] == [
        "工程",
        "翻译",
        "ParaTranz",
        "Nexus Mods",
        "视图",
        "设置",
        "帮助",
    ]
    assert all(action.isVisible() for action in bar.menu_actions)

    bar.collapse()
    QApplication.sendEvent(
        bar,
        QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MenuBarFocusReason),
    )
    assert bar.is_expanded
    window.close()


def test_open_menu_tracks_pointer_and_keyboard_across_top_level_actions() -> None:
    window = QMainWindow()
    bar = ProgressiveMenuBar(window)
    window.setMenuBar(bar)
    handles = MenuBuilder(window, _callbacks([])).build()
    popup_hints = Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.FramelessWindowHint
    submenu_flags = handles.dictionary_settings.windowFlags()
    bar.bind_existing_menus()
    try:
        window.resize(900, 500)
        window.show()
        bar.expand()
        _APP.processEvents()
        project, translation, sync = bar.menu_actions[:3]
        if sys.platform == "win32":
            for action in bar.menu_actions:
                assert action.menu().windowFlags() & popup_hints == popup_hints
                assert action.menu().testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert handles.dictionary_settings.windowFlags() == submenu_flags
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.actionGeometry(project).center())
        for target in (translation, sync):
            popup = QApplication.activePopupWidget()
            assert popup is bar.activeAction().menu()
            point = QPointF(bar.mapToGlobal(bar.actionGeometry(target).center()))
            event = QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(popup.mapFromGlobal(point.toPoint())),
                point,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(popup, event)
            assert bar.activeAction() is target
            assert QApplication.activePopupWidget() is target.menu()
            assert not popup.isVisible()
        QTest.keyClick(sync.menu(), Qt.Key.Key_Left)
        assert QApplication.activePopupWidget() is translation.menu()
        QTest.keyClick(translation.menu(), Qt.Key.Key_Escape)
        assert QApplication.activePopupWidget() is None
    finally:
        window.close()


def test_progressive_menu_bar_keeps_one_account_action_and_collapses_after_pointer_leaves(monkeypatch) -> None:
    calls: list[str] = []
    window = QMainWindow()
    central = QWidget()
    window.setCentralWidget(central)
    bar = ProgressiveMenuBar(window, collapse_delay_ms=20)
    window.setMenuBar(bar)
    MenuBuilder(window, _callbacks(calls)).build()
    bar.bind_existing_menus()
    window.resize(900, 500)
    window.show()
    _APP.processEvents()

    settings_menu = next(action.menu() for action in bar.menu_actions if action.text() == "ParaTranz")
    account_action = next(
        action for action in settings_menu.actions() if action.data() == IntentId.SETTINGS_ACCOUNT.value
    )
    bar.expand()
    account_action.trigger()
    assert calls == ["user"]

    bar.schedule_collapse()
    assert bar.collapse_timer.isActive()
    settings_menu.aboutToShow.emit()
    assert bar.is_expanded
    assert not bar.collapse_timer.isActive()

    bar.collapse()
    bar.expand()
    same_account_action = next(
        action for action in settings_menu.actions() if action.data() == IntentId.SETTINGS_ACCOUNT.value
    )
    assert same_account_action is account_action

    QTest.mouseMove(central, QPoint(10, 10))
    # Offscreen mouseMove does not reliably update the system cursor in a full
    # suite. Fix the pointer input, while exercising the actual Qt timer.
    monkeypatch.setattr(
        progressive_menu_module, "QCursor", SimpleNamespace(pos=lambda: central.mapToGlobal(QPoint(10, 10)))
    )
    bar.schedule_collapse()
    for _ in range(100):
        if not bar.is_expanded:
            break
        QTest.qWait(10)
    assert not bar.is_expanded
    assert not bar.collapse_timer.isActive()
    window.close()


def test_account_entry_depends_on_logged_in_user_instead_of_selected_cloud_project() -> None:
    composition = object.__new__(ShellIntentComposition)
    composition._host = SimpleNamespace(
        context=SimpleNamespace(current_user={"id": 7}, current_project=None),
    )

    assert composition._has_current_user() == (True, None)
    composition._host.context.current_user = None
    enabled, reason = composition._has_current_user()
    assert not enabled
    assert "API Token" in reason


def test_cloud_sync_remains_discoverable_without_browse_selection_and_requires_content() -> None:
    composition = object.__new__(ShellIntentComposition)
    composition._host = SimpleNamespace(
        context=SimpleNamespace(
            collection=object(),
            current_project=None,
            mine_project_ids={7},
        ),
    )

    assert composition._has_cloud_context() == (True, None)

    composition._host.context.current_project = {"id": 8}
    assert composition._has_cloud_context() == (True, None)

    composition._host.context.current_project = {"id": 7}
    assert composition._has_cloud_context() == (True, None)
    composition._host.context.collection = None
    assert composition._has_cloud_context() == (False, "请先选择可编辑的翻译内容")


def test_current_project_download_catalog_is_available_without_current_collection() -> None:
    composition = object.__new__(ShellIntentComposition)
    composition._host = SimpleNamespace(
        context=SimpleNamespace(
            project_name="已有工程",
            active_project_id="project",
            uses_authoritative_projection=True,
            collection=None,
            project_sources=({"source_id": "source", "location": "source.esp"},),
        )
    )
    assert composition._has_download_context() == (True, None)
    assert composition._has_cloud_context() == (False, "请先选择可编辑的翻译内容")
    composition._host.context.uses_authoritative_projection = False
    assert composition._has_download_context() == (False, "请先选择可编辑的翻译内容")


def test_download_has_one_discoverable_menu_and_catalog_action_with_legacy_alias() -> None:
    window = QMainWindow()
    handles = MenuBuilder(window, _callbacks([])).build()
    try:
        assert handles.download.text() == "下载并合并…"
        assert handles.download.isVisible()
        assert not handles.batch_download.isVisible()
        downloads = [item for item in DEFAULT_ACTION_CATALOG.all() if item.intent_id is IntentId.SYNC_DOWNLOAD]
        assert len(downloads) == 1
        assert IntentId.SYNC_DOWNLOAD_BATCH not in {item.intent_id for item in DEFAULT_ACTION_CATALOG.all()}
        assert DEFAULT_ACTION_CATALOG.get(IntentId.SYNC_DOWNLOAD_BATCH) is downloads[0]
        assert "下载更新" in downloads[0].aliases
    finally:
        window.close()


def test_legacy_download_intent_dispatches_the_unified_handler() -> None:
    calls = []

    class Noop:
        def __getattr__(self, _name):
            return self

        def __call__(self, *_args, **_kwargs):
            return None

    host = Noop()
    host.context = SimpleNamespace(uses_authoritative_projection=True, project_name="工程", collection=None)
    host.operation_coordinator = Noop()
    host.operation_coordinator.download = lambda: calls.append("download")
    host.operation_coordinator.batch_download = lambda: pytest.fail("旧批量 intent 不应形成独立执行路径")
    composition = ShellIntentComposition(host)
    try:
        assert composition.dispatch(IntentId.SYNC_DOWNLOAD, confirmed=True).accepted
        assert composition.dispatch(IntentId.SYNC_DOWNLOAD_BATCH.value, confirmed=True).accepted
        assert calls == ["download", "download"]
    finally:
        composition.close()


def test_project_creation_and_workbench_content_have_distinct_routes() -> None:
    calls: list[str] = []

    class Noop:
        def __getattr__(self, _name):
            return self

        def __call__(self, *_args, **_kwargs):
            return None

    host = Noop()
    host.context = SimpleNamespace(project_name="HLIORemi")
    host.parse_coordinator = SimpleNamespace(parse_plugin=lambda: calls.append("parse-current-content"))
    host.start_center_controller = SimpleNamespace(
        begin_creation=lambda: calls.append("open-project-creation"),
        create_empty=lambda: calls.append("create-empty-project"),
        choose_source=lambda: calls.append("create-project-from-source"),
    )
    composition = ShellIntentComposition(host)

    creation = composition.dispatch(IntentId.PROJECT_CREATE)

    assert creation.accepted
    assert calls == ["open-project-creation"]
    calls.clear()

    result = composition.dispatch(IntentId.WORKBENCH_CONTENT_PREPARE)

    assert result.accepted
    assert calls == ["parse-current-content"]
    composition.close()


def test_action_catalog_has_unique_intents_shortcuts_and_disabled_reasons() -> None:
    descriptors = DEFAULT_ACTION_CATALOG.all()

    assert len({item.intent_id for item in descriptors}) == len(descriptors)
    assert len({item.shortcut.casefold() for item in descriptors if item.shortcut}) == len([
        item for item in descriptors if item.shortcut
    ])
    assert DEFAULT_ACTION_CATALOG.get(IntentId.TRANSLATION_AI).section is ActionSection.TRANSLATION
    assert IntentId.TRANSLATION_AI_BATCH not in {item.intent_id for item in descriptors}
    appearance = DEFAULT_ACTION_CATALOG.get(IntentId.SETTINGS_APPEARANCE)
    assert appearance.section is ActionSection.SETTINGS
    assert appearance.shortcut is None
    assert "主题" in appearance.aliases
    unavailable = DEFAULT_ACTION_CATALOG.availability(
        IntentId.TRANSLATION_AI,
        enabled=False,
        reason="当前没有可翻译内容",
    )
    assert not unavailable.enabled
    assert unavailable.reason == "当前没有可翻译内容"


def test_legacy_ai_intent_uses_unified_handler_with_another_loaded_content() -> None:
    calls: list[str] = []

    class Noop:
        def __getattr__(self, _name):
            return self

        def __call__(self, *_args, **_kwargs):
            return None

    host = Noop()
    host.context = SimpleNamespace(collection=None, slots={"other": SimpleNamespace(collection=[object()])})
    host.tool_windows = Noop()
    host.tool_windows.open_ai_translator = lambda: calls.append("unified-ai")
    composition = ShellIntentComposition(host)

    assert composition.dispatch(IntentId.TRANSLATION_AI).accepted
    assert composition.dispatch(IntentId.TRANSLATION_AI_BATCH.value).accepted
    assert calls == ["unified-ai", "unified-ai"]
    host.context.slots.clear()
    assert not composition.dispatch(IntentId.TRANSLATION_AI).accepted
    assert calls == ["unified-ai", "unified-ai"]
    composition.close()


def test_menu_uses_optional_foundation_locale_without_changing_intent_identity() -> None:
    window = QMainWindow()
    window.ui_foundation = type(
        "Foundation",
        (),
        {"locale": type("Locale", (), {"gettext": staticmethod(lambda value: f"译:{value}")})()},
    )()

    handles = MenuBuilder(window, _callbacks([])).build()

    assert window.menuBar().actions()[3].text() == "译:Nexus Mods"
    assert window.menuBar().actions()[5].text() == "译:设置"
    assert handles.appearance.text() == "译:通用设置…"
    assert handles.appearance.statusTip() == "译:管理外观、AI 服务、Embedding、ParaTranz 与默认参数"
    assert handles.appearance.data() == IntentId.SETTINGS_APPEARANCE.value
    window.close()


class _Context(QObject):
    user_changed = pyqtSignal(object)
    project_selected = pyqtSignal(object)


def test_status_presenter_detaches_bindings_and_stops_timer_for_100_lifecycles() -> None:
    context = _Context()
    for _ in range(100):
        window = QMainWindow()
        presenter = StatusPresenter(window, context)
        presenter.start()
        context.user_changed.emit({"nickname": "tester"})
        context.project_selected.emit({"name": "Demo", "id": 7})
        assert presenter.user_label.text() == "用户: tester"
        assert presenter.project_label.text() == "项目: Demo (id=7)"

        presenter.close()
        assert not presenter.api_indicator._timer.isActive()
        window.close()
