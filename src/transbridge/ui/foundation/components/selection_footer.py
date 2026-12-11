# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Single-line selection actions and a footer that reserves both states' height."""

from collections.abc import Sequence

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QWidget,
)

from .component_style import ComponentDensity, ComponentKind, ComponentStyle
from .elided_label import ElidedLabel


class SelectionFooterBar(QFrame):
    selection_changed = pyqtSignal(bool)

    def __init__(
        self,
        actions: Sequence[QPushButton],
        clear: QPushButton,
        accessible_name: str,
        parent=None,
        *,
        count_width_sample: str = "",
    ):
        super().__init__(parent)
        self.setObjectName("tbSelectionActionsBar")
        self.setAccessibleName(accessible_name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._actions = tuple(actions)
        self._eligible = self._actions
        self._clear = clear
        self._count_width_sample = count_width_sample
        self.count_label = ElidedLabel(parent=self)
        font = self.count_label.font()
        font.setBold(True)
        self.count_label.setFont(font)
        self.count_label.setAccessibleName("当前已选数量")

        self.more_button = QToolButton(self)
        self.more_button.setText("更多")
        self.more_button.setAccessibleName("更多选中项操作")
        self.more_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        ComponentStyle.apply_static(self.more_button, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        self._menu = QMenu(self.more_button)
        self._menu.aboutToShow.connect(self._populate_menu)
        self.more_button.setMenu(self._menu)

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 3, 8, 3)
        row.setSpacing(6)
        row.addWidget(self.count_label, 1)
        for button in (*self._actions, clear):
            button.setAutoDefault(False)
        for button in (*self._actions, self.more_button, clear):
            row.addWidget(button)
        self.hide()

    def set_selection(self, count: int, text: str, *, actions: Sequence[QPushButton] | None = None) -> None:
        self._eligible = self._actions if actions is None else tuple(actions)
        self.count_label.set_full_text(text)
        self.count_label.setToolTip(text)
        self.selection_changed.emit(count > 0)
        self.setVisible(count > 0)
        if count > 0:
            self._fit_actions()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        row = self.layout()
        margins = row.contentsMargins()
        controls = (self._clear, self.more_button)
        count_width = self.count_label.fontMetrics().horizontalAdvance("已选 99…")
        width = count_width + sum(button.sizeHint().width() for button in controls) + row.spacing() * 2
        height = max(widget.sizeHint().height() for widget in (*controls, *self._actions, self.count_label))
        return QSize(width + margins.left() + margins.right(), height + margins.top() + margins.bottom())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.minimumSizeHint()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit_actions()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if self.layout() is not None and event.type() in {QEvent.Type.StyleChange, QEvent.Type.FontChange}:
            self.updateGeometry()
            self._fit_actions()

    def _fit_actions(self) -> None:
        row = self.layout()
        spacing = row.spacing()
        count_text = self._count_width_sample or self.count_label.full_text
        full_count_width = self.count_label.fontMetrics().horizontalAdvance(count_text)
        available = self.width() - row.contentsMargins().left() - row.contentsMargins().right()
        available -= full_count_width + self._clear.sizeHint().width() + spacing
        widths = [button.sizeHint().width() + spacing for button in self._eligible]
        if sum(widths) <= available:
            visible_count = len(widths)
        else:
            available -= self.more_button.sizeHint().width() + spacing
            visible_count = 0
            for width in widths:
                if width > available:
                    break
                available -= width
                visible_count += 1
        focus = QApplication.focusWidget()
        self.more_button.setVisible(visible_count < len(widths))
        inline = self._eligible[:visible_count]
        for button in self._actions:
            button.setVisible(button in inline)
        if focus in self._actions and focus.isHidden() and not self.more_button.isHidden():
            self.more_button.setFocus()
        elif focus in (*self._actions, self.more_button) and focus.isHidden():
            self._clear.setFocus()

    def _populate_menu(self) -> None:
        self._menu.clear()
        for button in self._eligible:
            if button.isHidden():
                action = self._menu.addAction(button.icon(), button.text(), button.click)
                action.setEnabled(button.isEnabled())


class SelectionFooter(QStackedWidget):
    """Keep the viewport geometry constant when selection enters or leaves the footer."""

    def __init__(self, idle: QWidget, bar: SelectionFooterBar, parent=None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.addWidget(idle)
        self.addWidget(bar)
        bar.selection_changed.connect(lambda selected: self.setCurrentWidget(bar if selected else idle))
