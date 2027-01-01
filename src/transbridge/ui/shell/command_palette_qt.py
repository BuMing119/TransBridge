# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Thin Qt view for the Qt-free command palette controller."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    configure_dialog,
)
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.shell.command_palette import (
    CommandPaletteController,
    CommandSearchSnapshot,
)


class CommandPaletteDialog(QDialog):
    """Event-driven view; Ctrl+K ownership remains in the shell composition."""

    intent_requested = pyqtSignal(object)

    def __init__(self, controller: CommandPaletteController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        configure_dialog(self)
        self.setWindowTitle("查找命令")
        configure_accessible_widget(self, name="命令搜索窗口", description="搜索并打开一个可用命令")
        self.setModal(False)

        self._search = QLineEdit(self)
        self._search.setPlaceholderText("查找功能、最近工程或翻译内容")
        self._search.setAccessibleName("命令搜索")
        ComponentStyle.apply_static(self._search, ComponentKind.INPUT)
        self._results = QListWidget(self)
        self._results.setAccessibleName("命令搜索结果")
        style_review_list(self._results)
        self._reason = QLabel(self)
        self._reason.setTextFormat(Qt.TextFormat.PlainText)
        self._reason.setWordWrap(True)
        self._reason.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._reason.setAccessibleName("命令可用性说明")
        ComponentStyle.apply_static(self._reason, ComponentKind.NOTIFICATION)
        ComponentStyle.apply_state(self._reason, SemanticState.INFO)
        close_button = QPushButton("关闭", self)
        close_button.setAccessibleName("关闭命令搜索")
        ComponentStyle.apply_static(close_button, ComponentKind.BUTTON)

        layout = QVBoxLayout(self)
        layout.addWidget(self._search)
        layout.addWidget(self._results)
        layout.addWidget(self._reason)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self._search.textChanged.connect(self._on_query_changed)
        self._search.returnPressed.connect(self._activate_current)
        self._results.currentItemChanged.connect(self._on_current_changed)
        self._results.itemActivated.connect(self._on_item_activated)
        close_button.clicked.connect(self.close)

    def open_palette(self, query: str = "") -> None:
        snapshot = self._controller.open(query)
        with QSignalBlocker(self._search):
            self._search.setText(query)
        self._render(snapshot)
        self.show()
        self.raise_()
        self.activateWindow()
        self._search.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _on_query_changed(self, query: str) -> None:
        if self._controller.is_open:
            self._render(self._controller.set_query(query))

    def _render(self, snapshot: CommandSearchSnapshot, *, refresh=False, selected_id=None) -> None:
        vertical = self._results.verticalScrollBar().value()
        horizontal = self._results.horizontalScrollBar().value()
        self._results.clear()
        self._reason.clear()
        for result in snapshot.results:
            suffix = f" — {result.disabled_reason}" if result.disabled_reason else ""
            item = QListWidgetItem(f"{result.label}{suffix}", self._results)
            item.setData(Qt.ItemDataRole.UserRole, result.result_id)
            item.setStatusTip(result.disabled_reason or "")
            item.setToolTip(literal_tooltip(item.text()))
            if refresh and result.result_id == selected_id:
                self._results.setCurrentItem(item)
        if refresh:
            self._results.doItemsLayout()
            self._results.verticalScrollBar().setValue(vertical)
            self._results.horizontalScrollBar().setValue(horizontal)
        elif self._results.count():
            self._results.setCurrentRow(0)

    def _on_current_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        reason = current.statusTip() if current is not None else ""
        self._reason.setText(reason)
        update_accessible_state(self._reason, reason or "当前命令可用")
        ComponentStyle.apply_state(self._reason, SemanticState.WARNING if reason else SemanticState.INFO)

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        activation = self._controller.activate(str(item.data(Qt.ItemDataRole.UserRole)))
        if activation.request is None:
            if activation.refreshed is not None:
                self._render(activation.refreshed, refresh=True, selected_id=activation.selected_id)
            reason = activation.blocked_reason or "当前不可用"
            self._reason.setText(reason)
            update_accessible_state(self._reason, reason)
            self._reason.setProperty("tbStatusId", "blocked")
            ComponentStyle.apply_state(self._reason, SemanticState.WARNING)
            self._reason.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.intent_requested.emit(activation.request)
        self.accept()

    def _activate_current(self) -> None:
        item = self._results.currentItem()
        if item is not None:
            self._on_item_activated(item)

    def reject(self) -> None:
        """Esc closes only this secondary surface and its controller."""

        self._controller.close()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._controller.close()
        super().closeEvent(event)


__all__ = ["CommandPaletteDialog"]
