# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Composable widgets for the simple-mode file workspace."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QKeyEvent, QMouseEvent, QPalette
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ComponentStyle, ElidedLabel, SemanticState, WrappingLabel
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap

from .start_project_row import PROJECT_ROLE, ProjectRowDelegate

if TYPE_CHECKING:
    from .start_center import RecentProjectViewState

_PROJECT_PATH_ROLE = int(Qt.ItemDataRole.UserRole)


def _repolish(widget: QWidget) -> None:
    if (style := widget.style()) is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class FileDeskActionCard(QPushButton):
    """Action button presenting an icon tile, title, wrapping summary, and chevron."""

    def __init__(
        self,
        title: str,
        detail: str,
        glyph: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        self._glyph = glyph
        self._emphasized = False
        self.setAutoDefault(False)
        self.setProperty("fileDeskActionCard", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(78)

        self._tile = QLabel(self)
        self._tile.setProperty("fileDeskCardIcon", True)
        self._tile.setFixedSize(40, 40)
        self._tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tile.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self._title_label = ElidedLabel(parent=self)
        self._title_label.setProperty("fileDeskCardTitle", True)
        self._title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._detail_label = WrappingLabel(parent=self)
        self._detail_label.setProperty("fileDeskCardDetail", True)
        self._detail_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        labels = QVBoxLayout()
        labels.setContentsMargins(0, 0, 0, 0)
        labels.setSpacing(3)
        labels.addStretch(1)
        labels.addWidget(self._title_label)
        labels.addWidget(self._detail_label)
        labels.addStretch(1)

        self._chevron = QLabel(self)
        self._chevron.setFixedSize(16, 16)
        self._chevron.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self._tile, alignment=Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(labels, 1)
        layout.addWidget(self._chevron, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.set_content(title, detail)

    def initStyleOption(self, option: QStyleOptionButton) -> None:  # noqa: N802 - Qt override
        super().initStyleOption(option)
        option.text = ""
        option.icon = QIcon()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return self.layout() is not None and self.layout().hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        if self.layout() is not None and self.layout().hasHeightForWidth():
            return max(self.minimumHeight(), self.layout().heightForWidth(width))
        return super().heightForWidth(width)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().sizeHint()
        if self.layout() is not None:
            hint = hint.expandedTo(self.layout().sizeHint())
        return hint.expandedTo(QSize(0, self.minimumHeight()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().minimumSizeHint()
        if self.layout() is not None:
            hint = hint.expandedTo(self.layout().minimumSize())
        return hint.expandedTo(QSize(0, self.minimumHeight()))

    def set_content(self, title: str, detail: str) -> None:
        self.setText(title)
        self._title_label.set_full_text(title)
        self._detail_label.setText(detail)
        self._detail_label.setVisible(bool(detail))
        configure_accessible_widget(self, name=title, description=detail)
        self.updateGeometry()

    def set_emphasized(self, emphasized: bool, palette: QPalette | None = None) -> None:
        if self._emphasized != emphasized:
            self._emphasized = emphasized
            self.setProperty("fileDeskEmphasized", emphasized)
            self._tile.setProperty("fileDeskEmphasized", emphasized)
            ComponentStyle.apply_state(self, SemanticState.PRIMARY if emphasized else SemanticState.DEFAULT)
            _repolish(self._tile)
            _repolish(self)
        self.refresh_icons(self.palette() if palette is None else palette)

    def refresh_icons(self, palette: QPalette) -> None:
        if self._emphasized:
            color = palette.color(QPalette.ColorRole.Base)
            pixmap = tabler_pixmap(self._glyph, 20, color, dpr=self.devicePixelRatioF())
        else:
            pixmap = tabler_icon(self, self._glyph, 20, semantic="accent", palette=palette).pixmap(20, 20)
        self._tile.setPixmap(pixmap)
        self._chevron.setPixmap(tabler_icon(self, "chevron-right", 16, palette=palette).pixmap(16, 16))


class FileDeskSourceCard(QFrame):
    """Primary card acting as a clickable drop target when empty and a summary card when loaded."""

    empty_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("fileDeskSourceCard")
        self.setProperty("tbLocalDropTarget", True)
        self.setAcceptDrops(True)
        self._empty = True
        self._click_enabled = True

    def set_empty(self, empty: bool, *, enabled: bool = True) -> None:
        self._click_enabled = enabled
        changed = self._empty != empty
        self._empty = empty
        self.setProperty("fileDeskEmpty", empty)
        self.setCursor(Qt.CursorShape.PointingHandCursor if empty and enabled else Qt.CursorShape.ArrowCursor)
        if changed:
            _repolish(self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        if (
            self._empty
            and self._click_enabled
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
            and not isinstance(self.childAt(event.position().toPoint()), QPushButton)
        ):
            self.empty_clicked.emit()


class _RecentListWidget(QListWidget):
    project_invoked = pyqtSignal(object)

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


class FileDeskRecentList(QWidget):
    """Compact recent-file list for quick reopening from the empty simple-mode desk."""

    project_selected = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None, *, limit: int = 5) -> None:
        super().__init__(parent)
        self._limit = limit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        heading = QLabel("最近处理的文件", self)
        heading.setProperty("fileDeskSectionHeading", True)
        layout.addWidget(heading)
        self._list = _RecentListWidget(self)
        self._list.setObjectName("fileDeskRecentList")
        self._list.setAccessibleName("最近处理的文件")
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setUniformItemSizes(True)
        self._list.setItemDelegate(ProjectRowDelegate(self._list))
        self._list.project_invoked.connect(self._emit_item)
        layout.addWidget(self._list)
        self._projects: tuple[RecentProjectViewState, ...] = ()

    def set_projects(self, projects: tuple[RecentProjectViewState, ...], palette: QPalette | None = None) -> None:
        available = tuple(item for item in projects if item.available)[: self._limit]
        self._projects = available
        self._list.clear()
        icon = tabler_icon(self._list, "folder", 18, semantic="accent", palette=palette)
        for project in available:
            item = QListWidgetItem(icon, project.name)
            item.setData(_PROJECT_PATH_ROLE, project.path)
            item.setData(PROJECT_ROLE, project)
            item.setToolTip(f"{project.name}\n{project.source_name}" if project.source_name else project.name)
            self._list.addItem(item)
        if available:
            row_height = self._list.sizeHintForRow(0)
            self._list.setFixedHeight(len(available) * max(row_height, 64) + 2 * self._list.frameWidth() + 4)
        self.setVisible(bool(available))

    def refresh_icons(self, palette: QPalette) -> None:
        icon = tabler_icon(self._list, "folder", 18, semantic="accent", palette=palette)
        for index in range(self._list.count()):
            self._list.item(index).setIcon(icon)

    def _emit_item(self, item: QListWidgetItem) -> None:
        path = item.data(_PROJECT_PATH_ROLE)
        if path:
            self.project_selected.emit(str(path))


@dataclass(frozen=True, slots=True)
class FileDeskSourceChoice:
    key: str
    name: str
    count: int
    active: bool = False


def populate_source_switcher(
    button: QPushButton,
    menu: QMenu,
    sources: tuple[FileDeskSourceChoice, ...],
    project_title: str,
    on_select: Callable[[str], None],
) -> None:
    menu.clear()
    multi = len(sources) > 1
    if not multi:
        button.setVisible(False)
        return
    active_index = next((idx + 1 for idx, item in enumerate(sources) if item.active), 1)
    button.setText(f"{active_index} / {len(sources)}")
    button.setToolTip(f"切换「{project_title}」中的其他文件" if project_title else "切换当前工程中的其他文件")
    for item in sources:
        prefix = "✓ " if item.active else ""
        action = menu.addAction(f"{prefix}{item.name} · {item.count:,} 条")
        action.setEnabled(not item.active)
        action.triggered.connect(lambda _checked=False, key=item.key: on_select(key))
    button.setVisible(True)


def populate_recent_menu(
    menu: QMenu,
    recent: tuple[RecentProjectViewState, ...],
    active_source_id: str,
    on_project: Callable[[str], None],
    on_source: Callable[[str, str], None],
) -> None:
    menu.clear()
    for item in recent:
        title = f"{item.name} · {item.source_name}" if item.source_name else item.name
        if item.active:
            title = f"✓ {title}"
        if len(item.sources) > 1:
            submenu = menu.addMenu(title)
            submenu.setToolTipsVisible(True)
            for source_id, source_name in item.sources:
                is_current = item.active and bool(active_source_id) and source_id == active_source_id
                label = f"✓ {source_name}" if is_current else source_name
                sub_action = submenu.addAction(label)
                sub_action.setEnabled(not is_current)
                sub_action.setToolTip(item.path)
                sub_action.triggered.connect(lambda _checked=False, path=item.path, sid=source_id: on_source(path, sid))
        else:
            action = menu.addAction(title)
            action.setEnabled(not item.active)
            action.setToolTip(item.path)
            action.triggered.connect(lambda _checked=False, path=item.path: on_project(path))


__all__ = [
    "FileDeskActionCard",
    "FileDeskRecentList",
    "FileDeskSourceCard",
    "FileDeskSourceChoice",
    "populate_recent_menu",
    "populate_source_switcher",
]
