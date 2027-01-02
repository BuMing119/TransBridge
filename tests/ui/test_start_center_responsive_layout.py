"""Short windows keep the start-center actions reachable without growing the shell."""

from dataclasses import replace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QBoxLayout, QLabel, QPushButton
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.ui.coordinators.guided_project_coordinator import GuidedProjectDraftState
from transbridge.ui.shell.start_center import (
    RecentProjectViewState,
    RecoveryItemViewState,
    StartCenterViewState,
    StartCenterWidget,
    StartDestinationState,
)


@pytest.mark.parametrize("size", [(850, 650), (720, 580), (1130, 650)])
@pytest.mark.parametrize("has_projects", [False, True])
def test_short_start_center_keeps_window_size_and_bottom_actions_reachable(layout_app, size, has_projects):
    view = StartCenterWidget()
    projects = (RecentProjectViewState("p", "测试工程", "D:/example/demo.json", True),) if has_projects else ()
    view.render(
        StartCenterViewState(
            StartDestinationState.START_CENTER_EMPTY,
            revision=1,
            recent_projects=projects,
            recovery_items=(RecoveryItemViewState("task", "继续翻译", True, ""),),
        )
    )
    view.resize(*size)
    view.show()
    try:
        settle_layout(layout_app)
        assert (view.width(), view.height()) == size
        scroll = view._landing_page._scroll_area
        assert scroll.horizontalScrollBar().maximum() == 0
        scroll.ensureWidgetVisible(view._task_center_button)
        settle_layout(layout_app)
        button = view._task_center_button
        rectangle = button.rect().translated(button.mapTo(scroll.viewport(), QPoint()))
        assert scroll.viewport().rect().contains(rectangle)
    finally:
        view.close()


def test_start_page_codex_button_is_reachable_without_a_project(layout_app):
    launches = []
    view = StartCenterWidget(open_codex=lambda: launches.append(True))
    view.render(StartCenterViewState(StartDestinationState.RESTORING_LAST, revision=1))
    view.show()
    try:
        (button,) = view.findChildren(QPushButton, "startOpenInCodex")
        assert not button.isEnabled()
        view.render(StartCenterViewState(StartDestinationState.START_CENTER_EMPTY, revision=2))
        view.set_creation_available(False, "建项服务不可用")
        assert button.isEnabled() and button.focusPolicy() & Qt.FocusPolicy.TabFocus
        assert button.accessibleName() == button.text() == "在 Codex 中打开"
        scroll = view._landing_page._scroll_area
        for width in (960, 600, 440, 720):
            view.resize(width, 600)
            settle_layout(layout_app)
            assert scroll.horizontalScrollBar().maximum() == 0
            assert button.isVisible()
            rectangle = button.rect().translated(button.mapTo(scroll.viewport(), QPoint()))
            assert scroll.viewport().rect().contains(rectangle)
        view.set_project_opening("打开工程")
        assert not button.isEnabled()
        view.set_project_opening(None)
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert launches == [True]
    finally:
        view.close()


@pytest.mark.parametrize("path_length", [20, 80])
def test_long_translation_path_does_not_grow_or_lock_window_width(layout_app, path_length):
    view = StartCenterWidget()
    state = GuidedProjectDraftState("D:/mods/Base.esm", "Base")
    view.render_draft(state)
    view.resize(850, 750)
    view.show()
    try:
        settle_layout(layout_app)
        path = "D:/" + "很长的译文目录/" * path_length + "Plugin.esm"
        view.render_draft(replace(state, import_translations=True, translation_paths=(path,), revision=1))
        settle_layout(layout_app)
        assert view.width() == 850
        for width in (1200, 720, 850):
            view.resize(width, 750)
            settle_layout(layout_app)
            assert view.width() == width
            button = view._migration_button
            assert view.rect().contains(button.rect().translated(button.mapTo(view, QPoint())))
        assert view._migration_label.toolTip() == path
        assert view._migration_label.text() == path

        view.render(StartCenterViewState(StartDestinationState.START_CENTER_USER_REQUESTED, revision=1))
        view.resize(720, 750)
        settle_layout(layout_app)
        assert view.width() == 720

        view.render_draft(replace(state, revision=2))
        settle_layout(layout_app)
        assert view._migration_label.text() == ""
        assert view._migration_label.toolTip() == ""
    finally:
        view.close()


def test_start_center_reflows_from_viewport_and_settles_at_breakpoint(layout_app):
    view = StartCenterWidget()
    view.render(StartCenterViewState(StartDestinationState.START_CENTER_EMPTY, revision=1))
    view.show()
    try:
        landing = view._landing_page
        for width in (1920, 760, 739, 720, 760, 1920):
            view.resize(width, 650)
            settle_layout(layout_app)
            scroll = landing._scroll_area
            compact = scroll.viewport().width() < 740
            title = landing.findChild(QLabel, "startCenterTitle")
            version = landing.findChild(QLabel, "startVersionTag")
            assert abs(title.geometry().center().y() - version.geometry().center().y()) <= 1
            assert title.geometry().right() < version.x()
            assert not any(label.text() == "工作区 · Mod 本地化翻译工具" for label in landing.findChildren(QLabel))
            assert landing._is_compact == compact
            assert landing._body_layout.direction() == (
                QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
            )
            assert view.width() == width
            assert view.height() == 650
            assert scroll.horizontalScrollBar().maximum() == 0
            geometry = (scroll.viewport().size(), scroll.widget().size(), scroll.verticalScrollBar().maximum())
            settle_layout(layout_app)
            assert geometry == (scroll.viewport().size(), scroll.widget().size(), scroll.verticalScrollBar().maximum())
    finally:
        view.close()


def test_project_list_uses_available_height_and_shrinks_to_its_rows(layout_app):
    view = StartCenterWidget()
    projects = tuple(RecentProjectViewState(str(i), f"工程 {i}", f"D:/mods/{i}", True) for i in range(10))
    state = StartCenterViewState(
        StartDestinationState.START_CENTER_USER_REQUESTED, 1, recent_projects=projects, active_project_name="当前模组"
    )
    view.render(state)
    view.resize(1280, 1120)
    view.show()
    try:
        landing = view._landing_page
        catalog = view._project_list
        settle_layout(layout_app)
        assert view._return_button.x() == landing._current.mark.x()
        assert view._return_button.y() > landing._project_detail.geometry().bottom()
        last = catalog.item(catalog.count() - 1)
        assert catalog.viewport().rect().contains(catalog.visualItemRect(last))
        assert catalog.verticalScrollBar().maximum() == 0

        for width, height in ((1280, 480), (700, 600)):
            view.resize(width, height)
            settle_layout(layout_app)
            assert catalog.verticalScrollBar().maximum() > 0
            catalog.scrollToBottom()
            settle_layout(layout_app)
            assert catalog.viewport().rect().contains(catalog.visualItemRect(last))
            scroll = landing._scroll_area
            scroll.ensureWidgetVisible(view._empty_button)
            settle_layout(layout_app)
            assert (
                scroll
                .viewport()
                .rect()
                .contains(view._empty_button.rect().translated(view._empty_button.mapTo(scroll.viewport(), QPoint())))
            )

        view.render(replace(state, revision=2, recent_projects=projects[:2]))
        for width, height in ((700, 600), (1280, 850)):
            view.resize(width, height)
            settle_layout(layout_app)
            assert catalog.verticalScrollBar().maximum() == 0
            assert catalog.viewport().height() == catalog.visualItemRect(catalog.item(1)).bottom() + 1
    finally:
        view.close()


def test_catalog_and_creation_group_have_independent_sizes(layout_app):
    view = StartCenterWidget()
    state = StartCenterViewState(
        StartDestinationState.START_CENTER_USER_REQUESTED,
        revision=1,
        active_project_name="Current",
        recent_projects=(RecentProjectViewState("other", "Other", "D:/mods/Other", True),),
    )
    view.resize(1120, 700)
    view.render(state)
    view.show()
    try:
        settle_layout(layout_app)
        landing = view._landing_page
        catalog = view._project_list
        create = landing._new_from_file
        panel = landing._task_panel
        assert catalog.width() == landing._current.width()
        assert 1.8 < catalog.width() / panel.width() < 2.2
        assert catalog.sizeHintForRow(0) >= 60
        assert catalog.verticalScrollBar().maximum() == 0
        assert create.width() == view._empty_button.width() == panel.width()
        assert create.height() == view._empty_button.height() >= 65
        assert create.geometry().bottom() < view._empty_button.y()
        assert panel.drop_button.y() > view._empty_button.geometry().bottom()
        create_layout = panel.layout()
        assert create_layout.indexOf(panel.drop_button) == create_layout.count() - 2
        assert create_layout.stretch(create_layout.count() - 1) == 1

        view.render(replace(state, revision=2, active_project_name=None))
        settle_layout(layout_app)
        assert create.isHidden() and view.choose_plugin_button.isVisible()
        assert view._empty_button.isVisible() and panel.drop_button.isVisible()
    finally:
        view.close()
