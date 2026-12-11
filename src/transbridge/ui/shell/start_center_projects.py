# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compact local project catalog and existing window-opening choices."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QSize, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.components.status_feedback import ReservedTextButton, open_text_details
from transbridge.ui.foundation.tabler_icons import tabler_icon

from .project_open_choice_dialog import ProjectOpenChoiceDialog
from .start_project_row import PROJECT_ROLE, ProjectRowDelegate, progress_percent, project_summary
from .start_translation_progress import stage_description

if TYPE_CHECKING:
    from .start_center import RecentProjectViewState

PROJECT_PATH_ROLE = int(Qt.ItemDataRole.UserRole)
PROJECT_NAME_ROLE = PROJECT_PATH_ROLE + 2
PROJECT_ID_ROLE = PROJECT_PATH_ROLE + 3


class _ProjectList(QListWidget):
    """Invoke project rows consistently with one mouse click or Enter."""

    project_invoked = pyqtSignal(object)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().sizeHint()
        if self.count():
            hint.setHeight(self.count() * self.sizeHintForRow(0) + 2 * self.frameWidth())
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().minimumSizeHint().boundedTo(self.sizeHint())
        if self.count():
            hint.setHeight(min(self.count(), 2) * self.sizeHintForRow(0) + 2 * self.frameWidth())
        return hint

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        item = self.itemAt(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and item is not None:
            self.project_invoked.emit(item)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in {Qt.Key.Key_Enter, Qt.Key.Key_Return} and self.currentItem() is not None:
            self.project_invoked.emit(self.currentItem())
            event.accept()
            return
        super().keyPressEvent(event)


class StartCenterProjectsPanel(QWidget):
    open_current_requested = pyqtSignal(str)
    open_new_window_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("startCenterProjectsPanel")
        self._project_dialog: ProjectOpenChoiceDialog | None = None
        self._projects: tuple[RecentProjectViewState, ...] = ()
        self._has_current = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        layout.addLayout(self._header)
        heading = QHBoxLayout()
        self.title = QLabel("本地工程", self)
        self.title.setProperty("tbStartPanelHeading", True)
        heading.addWidget(self.title)
        self.count_badge = QLabel("0", self)
        self.count_badge.setObjectName("startProjectCount")
        self.count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self.count_badge)
        self.open_status = ReservedTextButton("打开状态", ("打开状态", "打开中…", "恢复中…", "查看提示"), self)
        self.open_status.setAccessibleName("工程打开与恢复状态")
        ComponentStyle.apply_static(self.open_status, ComponentKind.BUTTON)
        self.open_status.refresh_width()
        self.open_status.clicked.connect(lambda: open_text_details(self, "工程打开与恢复状态", self._status_message))
        heading.addWidget(self.open_status)
        self._opening_message = self._opening_failure = self._recovery_message = self._status_message = ""
        self._recovery_state = SemanticState.DEFAULT
        self.open_status.setEnabled(False)
        heading.addStretch()
        self._header.addLayout(heading, 1)
        controls = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setObjectName("startProjectSearch")
        self.search.setAccessibleName("搜索本地工程")
        self.search.setPlaceholderText("搜索工程…")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(185)
        ComponentStyle.apply_static(self.search, ComponentKind.INPUT)
        self._search_icon = self.search.addAction(
            tabler_icon(self.search, "search", 14), QLineEdit.ActionPosition.LeadingPosition
        )
        self.search.textChanged.connect(self._apply_filter)
        controls.addWidget(self.search)
        self.browse_button = QPushButton("打开已有工程…", self)
        self.browse_button.setProperty("tbStartBrowse", True)
        ComponentStyle.apply_static(self.browse_button, ComponentKind.BUTTON)
        controls.addWidget(self.browse_button)
        self._header.addLayout(controls)

        self.project_list = _ProjectList(self)
        self.project_list.setObjectName("startCenterProjectList")
        self.project_list.setAccessibleName("本地工程")
        self.project_list.setUniformItemSizes(True)
        self.project_list.setItemDelegate(ProjectRowDelegate(self.project_list))
        self.project_list.setMouseTracking(True)
        self.project_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.project_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.project_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.project_list.setIconSize(QSize(18, 18))
        self.project_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.project_list.project_invoked.connect(self._activate_project)
        self.project_list.customContextMenuRequested.connect(self._show_project_menu)
        layout.addWidget(self.project_list)
        self.projects_empty = QLabel("暂无本地工程", self)
        self.projects_empty.setProperty("tbSecondary", True)
        layout.addWidget(self.projects_empty)
        QApplication.instance().paletteChanged.connect(self._refresh_icons)

    def render(self, projects: tuple[RecentProjectViewState, ...], *, current: bool) -> None:
        self._projects = projects
        self._has_current = current
        self.title.setText("其他本地工程" if current else "本地工程")
        self.search.setVisible(bool(projects) or bool(self.search.text()))
        self._apply_filter()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._header.setDirection(
            QBoxLayout.Direction.TopToBottom if event.size().width() < 470 else QBoxLayout.Direction.LeftToRight
        )

    def _apply_filter(self):
        query = self.search.text().strip().casefold()
        projects = [
            project
            for project in self._projects
            if query in project.name.casefold()
            or query in project.source_name.casefold()
            or any(query in source_name.casefold() for _, source_name in project.sources)
        ]
        selected = self.project_list.currentItem()
        selected_id = selected.data(PROJECT_ID_ROLE) if selected else None
        scroll = self.project_list.verticalScrollBar().value()
        self.project_list.clear()
        for project in projects:
            item = QListWidgetItem(project.name if project.available else f"{project.name} · {project.reason}")
            item.setData(PROJECT_PATH_ROLE, project.path)
            item.setData(PROJECT_NAME_ROLE, project.name)
            item.setData(PROJECT_ID_ROLE, project.project_key)
            item.setData(PROJECT_ROLE, project)
            pct = progress_percent(project)
            details = [project.name, project.source_name, project_summary(project)]
            breakdown = ""
            if pct is not None:
                details.append(f"已翻译 {pct}%")
                breakdown = stage_description(project.translated, project.proofread, project.questionable)
                details.append(breakdown)
            if project.available:
                details.append("可打开")
            item.setData(Qt.ItemDataRole.AccessibleTextRole, "，".join(filter(None, details)))
            item.setToolTip(
                "\n".join(filter(None, (project.source_name, project.path, breakdown)))
                if project.available
                else project.reason
            )
            if not project.available:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsSelectable)
            self.project_list.addItem(item)
            if project.project_key == selected_id:
                self.project_list.setCurrentItem(item)
        if projects:
            self._refresh_icons(QApplication.palette())
            self.project_list.verticalScrollBar().setValue(scroll)
        self.project_list.updateGeometry()
        self.project_list.setVisible(bool(projects))
        self.count_badge.setText(str(len(projects)))
        self.count_badge.setAccessibleName(f"显示 {len(projects)} 个工程")
        empty_text = "暂无其他本地工程" if self._has_current else "暂无本地工程"
        self.projects_empty.setText("没有匹配的工程" if query else empty_text)
        self.projects_empty.setVisible(not projects)

    def _refresh_icons(self, palette):
        self._search_icon.setIcon(tabler_icon(self.search, "search", 14, palette=palette))
        folder = tabler_icon(self, "folder", 18, semantic="accent", palette=palette)
        completed = tabler_icon(self, "folder", 18, semantic="success", palette=palette)
        unavailable = tabler_icon(self, "alert-triangle", 18, palette=palette)
        for index in range(self.project_list.count()):
            item = self.project_list.item(index)
            if not item.flags() & Qt.ItemFlag.ItemIsEnabled:
                item.setIcon(unavailable)
            else:
                item.setIcon(completed if progress_percent(item.data(PROJECT_ROLE)) == 100 else folder)

    def set_interaction_enabled(self, enabled: bool) -> None:
        self.project_list.setEnabled(enabled)

    def set_opening(self, message: str | None) -> None:
        if message is not None:
            self._opening_failure = ""
        self._opening_message = "" if message is None else message or "正在打开本地工程…"
        self._render_status()

    def set_opening_failure(self, message: str) -> None:
        self._opening_failure = message
        self._render_status()

    def set_recovery_status(self, message: str, semantic: SemanticState, status_id: str) -> None:
        self._recovery_message = message
        self._recovery_state = semantic
        self.open_status.setProperty("tbStatusId", status_id)
        self._render_status()

    def _render_status(self) -> None:
        self._status_message = "\n\n".join(
            filter(None, (self._opening_message, self._opening_failure, self._recovery_message))
        )
        if self._opening_message:
            caption = "打开中…"
        elif self.open_status.property("tbStatusId") == "restoring-last":
            caption = "恢复中…"
        else:
            caption = "查看提示" if self._status_message else "打开状态"
        self.open_status.setText(caption)
        self.open_status.setEnabled(bool(self._status_message))
        self.open_status.setToolTip(literal_tooltip(self._status_message))
        self.open_status.setAccessibleDescription(self._status_message)
        semantic = SemanticState.ERROR if self._opening_failure else self._recovery_state
        ComponentStyle.apply_state(self.open_status, SemanticState.INFO if self._opening_message else semantic)

    def _activate_project(self, item: QListWidgetItem) -> None:
        if not self.project_list.isEnabled() or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        path = str(item.data(PROJECT_PATH_ROLE))
        name = str(item.data(PROJECT_NAME_ROLE))
        if self._project_dialog is not None:
            self._project_dialog.destroyed.disconnect(self._clear_dialog)
            self._project_dialog.close()
        dialog = ProjectOpenChoiceDialog(name, path, self)
        dialog.current_window_requested.connect(self.open_current_requested)
        dialog.new_window_requested.connect(self.open_new_window_requested)
        dialog.destroyed.connect(self._clear_dialog)
        self._project_dialog = dialog
        dialog.open()

    @pyqtSlot()
    def _clear_dialog(self) -> None:
        self._project_dialog = None

    def _show_project_menu(self, position) -> None:
        item = self.project_list.itemAt(position)
        if item is not None:
            menu = QMenu(self)
            project_id, name = item.data(PROJECT_ID_ROLE), item.data(PROJECT_NAME_ROLE)
            menu.addAction("删除本地工程…", lambda: self.delete_requested.emit(project_id, name))
            menu.exec(self.project_list.viewport().mapToGlobal(position))
