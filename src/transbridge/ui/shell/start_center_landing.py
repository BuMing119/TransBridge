# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Render the Start page over the current workspace and local project catalog."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge import __version__
from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, ThemedCard
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap

from .start_center_projects import StartCenterProjectsPanel
from .start_creation_panel import StartCreationPanel
from .start_current_project import StartCurrentProject

if TYPE_CHECKING:
    from .start_center import StartCenterViewState


class StartCenterLanding(QWidget):
    open_directory_requested = pyqtSignal(str)
    project_settings_requested = pyqtSignal()
    toggle_theme_requested = pyqtSignal()
    choose_plugin_requested = pyqtSignal()
    open_project_requested = pyqtSignal()
    open_recent_requested = pyqtSignal(str)
    open_recent_in_new_window_requested = pyqtSignal(str)
    create_empty_requested = pyqtSignal()
    return_to_current_requested = pyqtSignal()
    task_center_requested = pyqtSignal()
    delete_project_requested = pyqtSignal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("startCenterLanding")
        self._state_revision = -1
        self._restoring = False
        self._opening = False
        self._creation_available = True
        self._creation_reason = ""
        self._active_catalog_item = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll_area = QScrollArea(self)
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setAccessibleName("开始页内容")
        outer.addWidget(self._scroll_area)
        scroll_body = QWidget()
        self._surround = QHBoxLayout(scroll_body)
        self._surround.setSpacing(0)
        self._content = QWidget(scroll_body)
        self._content.setMaximumWidth(960)
        self._surround.addStretch(1)
        self._surround.addWidget(self._content, 1000)
        self._surround.addStretch(1)
        layout = QVBoxLayout(self._content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        layout.addLayout(self._build_header())
        self._status_label = QLabel(self._content)
        self._status_label.setWordWrap(True)
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        configure_accessible_widget(self._status_label, name="开始中心状态")
        layout.addWidget(self._status_label)
        self._body_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        library = QVBoxLayout()
        library.setSpacing(18)
        self._current = StartCurrentProject(self._content)
        self._current.choose_source.connect(self.choose_plugin_requested)
        self._current.resume.connect(self.return_to_current_requested)
        self._current.settings.connect(self.project_settings_requested)
        self._current.open_directory.connect(self.open_directory_requested)
        self._project_title = self._current.title
        self._project_detail = self._current.detail
        self.choose_plugin_button = self._current.choose
        self._return_button = self._current.continue_button
        self._current.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self._delete_current = self._current.addAction("删除本地工程…")
        self._delete_current.triggered.connect(self._delete_current_project)
        self._delete_current.setVisible(False)
        library.addWidget(self._current)
        self._projects_panel = StartCenterProjectsPanel(self._content)
        self._open_button = self._projects_panel.browse_button
        self._open_button.clicked.connect(self.open_project_requested)
        self._projects_panel.open_current_requested.connect(self.open_recent_requested)
        self._projects_panel.open_new_window_requested.connect(self.open_recent_in_new_window_requested)
        self._projects_panel.delete_requested.connect(self.delete_project_requested)
        self._project_list = self._projects_panel.project_list
        self._projects_empty = self._projects_panel.projects_empty
        self._task_panel = StartCreationPanel(self._content)
        self._task_panel.choose_plugin_requested.connect(self.choose_plugin_requested)
        self._task_panel.create_empty_requested.connect(self.create_empty_requested)
        self._new_from_file = self._task_panel.new_from_file
        self._empty_button = self._task_panel.empty_button
        library.addWidget(self._projects_panel)
        self._body_layout.addLayout(library)
        self._body_layout.addWidget(self._task_panel)
        layout.addLayout(self._body_layout)

        self._recovery_banner = ThemedCard(self._content)
        recovery = QHBoxLayout(self._recovery_banner)
        self._recovery_label = QLabel(self._recovery_banner)
        self._recovery_label.setWordWrap(True)
        recovery.addWidget(self._recovery_label, 1)
        self._task_center_button = self._button("打开任务中心", self._recovery_banner, self.task_center_requested)
        recovery.addWidget(self._task_center_button)
        layout.addWidget(self._recovery_banner)
        layout.addStretch(1)
        self._status_label.hide()
        self._recovery_banner.hide()
        self._return_button.hide()
        self._new_from_file.hide()
        self._scroll_area.setWidget(scroll_body)
        self._scroll_area.viewport().installEventFilter(self)
        self._reflow(self._scroll_area.viewport().width())
        self._refresh_icons(QApplication.palette())
        QApplication.instance().paletteChanged.connect(self._refresh_icons)

    def _button(self, title, parent, signal):
        button = QPushButton(title, parent)
        button.setAccessibleName(title)
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        button.clicked.connect(signal)
        return button

    def _build_header(self):
        self._header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._header.setSpacing(12)
        brand = QHBoxLayout()
        brand.setSpacing(12)
        self._brand = QLabel()
        self._brand.setObjectName("startBrandTile")
        self._brand.setFixedSize(44, 44)
        self._brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(self._brand)
        labels = QVBoxLayout()
        labels.setSpacing(2)
        heading = QHBoxLayout()
        title = QLabel("开始")
        title.setObjectName("startCenterTitle")
        heading.addWidget(title)
        version = QLabel(f"v{__version__}")
        version.setObjectName("startVersionTag")
        heading.addWidget(version)
        heading.addStretch()
        labels.addLayout(heading)
        subtitle = QLabel("工作区 · Mod 本地化翻译工具")
        subtitle.setProperty("tbSecondary", True)
        labels.addWidget(subtitle)
        brand.addLayout(labels, 1)
        self._header.addLayout(brand, 1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._header_open = self._button("打开已有工程…", self._content, self.open_project_requested)
        actions.addWidget(self._header_open)
        self._theme_button = self._button("", self._content, self.toggle_theme_requested)
        self._theme_button.setFixedWidth(36)
        actions.addWidget(self._theme_button)
        self._header.addLayout(actions)
        return self._header

    def set_theme_switch_available(self, available):
        self._theme_button.setVisible(available)

    def _delete_current_project(self):
        if self._active_catalog_item is not None:
            self.delete_project_requested.emit(self._active_catalog_item.project_key, self._active_catalog_item.name)

    def _refresh_icons(self, palette):
        self._current.refresh_icons(palette)
        self._task_panel.refresh_icons(palette)
        self._brand.setPixmap(tabler_pixmap("language", 24, palette.base().color(), dpr=self.devicePixelRatioF()))
        self._header_open.setIcon(tabler_icon(self._header_open, "folder", 16, palette=palette))
        dark = palette.color(QPalette.ColorRole.Window).lightness() < 128
        label = "切换到浅色主题" if dark else "切换到深色主题"
        self._theme_button.setAccessibleName(label)
        self._theme_button.setToolTip(label)
        self._theme_button.setIcon(tabler_icon(self._theme_button, "sun" if dark else "moon", 16, palette=palette))

    def render(self, state: StartCenterViewState) -> None:
        if state.revision < self._state_revision:
            return
        entering = state.revision != self._state_revision
        self._state_revision = state.revision
        self._restoring = state.destination == "restoring-last"
        current = (
            bool(state.active_project_name)
            and not self._restoring
            and state.destination != "start-center-recovery-failed"
        )
        self._active_catalog_item = next((p for p in state.recent_projects if p.active and current), None)
        self._current.render(state, current, self._active_catalog_item)
        self._new_from_file.setVisible(current)
        self._delete_current.setVisible(self._active_catalog_item is not None)
        self._projects_panel.render(
            tuple(p for p in state.recent_projects if p is not self._active_catalog_item), current=current
        )
        self._render_status(state)
        count = sum(item.recoverable for item in state.recovery_items)
        self._recovery_label.setText(f"有 {count} 个任务可以继续" if count else "")
        self._recovery_banner.setVisible(bool(count))
        self._apply_enabled()
        if entering:
            primary = self._return_button if current else self.choose_plugin_button
            fallback = self._status_label if self._status_label.isVisibleTo(self) else self._open_button
            (primary if primary.isEnabled() else fallback).setFocus(Qt.FocusReason.OtherFocusReason)

    def _render_status(self, state: StartCenterViewState) -> None:
        messages = []
        semantic = SemanticState.WARNING
        if self._restoring:
            messages.append("正在恢复上次工程…")
            semantic = SemanticState.INFO
        elif state.destination == "start-center-recovery-failed":
            messages.append(f"{state.diagnostic_code}: {state.diagnostic_message}")
            semantic = SemanticState.ERROR
        elif state.dirty and state.active_project_name:
            messages.append("当前工程有未保存的修改。")
        if state.recovery_diagnostic_message:
            messages.append(state.recovery_diagnostic_message)
        message = "\n".join(messages)
        self._status_label.setText(message)
        self._status_label.setProperty("tbStatusId", state.destination.value)
        ComponentStyle.apply_state(self._status_label, semantic)
        if message:
            update_accessible_state(self._status_label, message)
        else:
            self._status_label.setAccessibleDescription("")
        self._status_label.setVisible(bool(message))

    def _apply_enabled(self):
        enabled = not self._restoring and not self._opening
        self.choose_plugin_button.setEnabled(self._creation_available and enabled)
        self._task_panel.set_creation_available(self._creation_available and enabled, self._creation_reason)
        for button in (
            self._open_button,
            self._header_open,
            self._return_button,
            self._current.directory_button,
            self._current.settings_button,
        ):
            button.setEnabled(enabled)
        self._delete_current.setEnabled(enabled)
        self._projects_panel.set_interaction_enabled(enabled)

    def set_creation_available(self, available: bool, reason: str = "") -> None:
        self._creation_available = available
        self._creation_reason = "" if available else reason
        self.choose_plugin_button.setToolTip(self._creation_reason)
        self._apply_enabled()

    def set_project_opening(self, message: str | None) -> None:
        self._opening = message is not None
        self._projects_panel.set_opening(message)
        self._apply_enabled()

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if watched is self._scroll_area.viewport() and event.type() == QEvent.Type.Resize:
            self._reflow(event.size().width())
        return super().eventFilter(watched, event)

    def _reflow(self, width: int):
        narrow = width < 500
        self._current.set_compact(width < 440)
        self._header.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self._is_compact = width < 740
        horizontal, vertical = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        self._surround.setContentsMargins(14 if narrow else 28, 22, 14 if narrow else 28, 24)
        self._body_layout.setDirection(vertical if self._is_compact else horizontal)
        self._body_layout.setSpacing(16 if self._is_compact else 28)
        self._body_layout.setStretch(0, 0 if self._is_compact else 2)
        self._body_layout.setStretch(1, 0 if self._is_compact else 1)
