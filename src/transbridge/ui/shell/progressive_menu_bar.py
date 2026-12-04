# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""A compact menu bar that reveals the existing application menus in place."""

from __future__ import annotations

from collections.abc import Iterator
import sys

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QCursor, QEnterEvent, QFocusEvent, QMouseEvent
from PyQt6.QtWidgets import QMenu, QMenuBar, QWidget


def _menus(actions: tuple[QAction, ...] | list[QAction]) -> Iterator[QMenu]:
    for action in actions:
        if (menu := action.menu()) is not None:
            yield menu
            yield from _menus(menu.actions())


class ProgressiveMenuBar(QMenuBar):
    """Keep one authoritative menu tree while switching its top-level presentation."""

    expanded_changed = pyqtSignal(bool)
    compact_width_changed = pyqtSignal(bool)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        collapse_delay_ms: int = 350,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("tbProgressiveMenuBar")
        self.setAccessibleName("TransBridge 主菜单")
        self.setAccessibleDescription("鼠标移入或键盘聚焦后显示完整应用菜单")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

        self._menu_actions: tuple[QAction, ...] = ()
        self._expanded = False
        self._standard_menus = True
        self._keyboard_focus_active = False
        self._compact_action = QAction("≡  菜单", self)
        self._compact_action.setToolTip("展开主菜单")
        self._compact_action.setStatusTip("显示完整应用菜单")
        self._compact_action.triggered.connect(self.expand)
        self.addAction(self._compact_action)

        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(max(0, collapse_delay_ms))
        self._collapse_timer.timeout.connect(self._collapse_if_idle)

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def compact_action(self) -> QAction:
        return self._compact_action

    @property
    def menu_actions(self) -> tuple[QAction, ...]:
        return self._menu_actions

    @property
    def collapse_timer(self) -> QTimer:
        return self._collapse_timer

    def bind_existing_menus(self) -> None:
        """Capture top-level menus already created by ``MenuBuilder``."""

        actions = tuple(action for action in self.actions() if action is not self._compact_action)
        if actions == self._menu_actions:
            self.collapse()
            return
        self._menu_actions = actions
        for menu in _menus(actions):
            if sys.platform == "win32" and menu.menuAction() in actions:
                # Present the styled popup through a layered window on Windows.
                # Set both hints before Qt creates the native window on first open.
                menu.setWindowFlags(
                    menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                )
                menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            menu.aboutToShow.connect(self._keep_expanded)
            menu.aboutToHide.connect(self._menu_hidden)
        self.collapse()

    def expand(self) -> None:
        self._collapse_timer.stop()
        if self._expanded or not self._standard_menus:
            return
        self._expanded = True
        self._compact_action.setVisible(False)
        for action in self._menu_actions:
            action.setVisible(True)
        self.setProperty("tbMenuExpanded", True)
        self.updateGeometry()
        self.update()
        self.expanded_changed.emit(True)

    def collapse(self) -> None:
        self._collapse_timer.stop()
        if self._has_open_menu():
            return
        if (
            not self._expanded
            and self._compact_action.isVisible()
            and not any(action.isVisible() for action in self._menu_actions)
        ):
            return
        self._expanded = False
        for action in self._menu_actions:
            action.setVisible(False)
        self._compact_action.setVisible(self._standard_menus)
        self.setProperty("tbMenuExpanded", False)
        self.updateGeometry()
        self.update()
        self.expanded_changed.emit(False)

    def schedule_collapse(self) -> None:
        if self._expanded and not self._has_open_menu():
            self._collapse_timer.start()

    def set_standard_menus(self, visible: bool) -> None:
        if self._standard_menus == visible:
            return
        self._standard_menus = visible
        self.collapse()
        self._compact_action.setVisible(visible)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if visible else Qt.FocusPolicy.NoFocus)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        compact = event.size().width() < 560
        if compact != (event.oldSize().width() < 560) or not event.oldSize().isValid():
            self.compact_width_changed.emit(compact)

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt API
        self._collapse_timer.stop()
        if not self._expanded and self.actionAt(event.position().toPoint()) is self._compact_action:
            self.expand()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        self.schedule_collapse()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if not self._expanded and self.actionAt(event.position().toPoint()) is self._compact_action:
            self.expand()
        else:
            self._collapse_timer.stop()
        super().mouseMoveEvent(event)

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt API
        self._keyboard_focus_active = event.reason() in {
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
            Qt.FocusReason.MenuBarFocusReason,
        }
        if self._keyboard_focus_active:
            self.expand()
        super().focusInEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt API
        self._keyboard_focus_active = False
        self.schedule_collapse()
        super().focusOutEvent(event)

    def _keep_expanded(self) -> None:
        self._collapse_timer.stop()
        self.expand()

    def _menu_hidden(self) -> None:
        QTimer.singleShot(0, self._schedule_if_pointer_left)

    def _schedule_if_pointer_left(self) -> None:
        local_pointer = self.mapFromGlobal(QCursor.pos())
        if not self.rect().contains(local_pointer) and not self._keyboard_focus_active:
            self.schedule_collapse()

    def _collapse_if_idle(self) -> None:
        local_pointer = self.mapFromGlobal(QCursor.pos())
        if self._has_open_menu() or self.rect().contains(local_pointer) or self._keyboard_focus_active:
            return
        self.collapse()

    def _has_open_menu(self) -> bool:
        return any(menu.isVisible() for menu in _menus(self._menu_actions))


__all__ = ["ProgressiveMenuBar"]
