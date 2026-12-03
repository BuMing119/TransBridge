# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Dedicated project-opening choice surface for the start center."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPalette
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import (
    ComponentDensity,
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    ThemedCard,
    configure_dialog,
)
from transbridge.ui.foundation.tabler_icons import tabler_pixmap


class _ProjectIcon(QLabel):
    _refresh_events = (QEvent.Type.PaletteChange, getattr(QEvent.Type, "DevicePixelRatioChange", None))

    def __init__(self, parent, icon_id, size, role) -> None:
        super().__init__(parent)
        self._icon_id = icon_id
        self._icon_size = size
        self._color_role = role
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        color = self.palette().color(self._color_role)
        self.setPixmap(tabler_pixmap(self._icon_id, self._icon_size, color, dpr=self.devicePixelRatioF()))

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in self._refresh_events and hasattr(self, "_icon_id"):
            self._refresh_icon()
        return handled


class _OpenModeButton(QPushButton):
    """Present a window-opening choice with its consequence available on hover."""

    def __init__(self, title: str, description: str, icon_id: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setText("")
        self.setProperty("tbProjectOpenMode", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        ComponentStyle.apply_static(self, ComponentKind.BUTTON)
        self.setFixedHeight(88)
        self.setToolTip(description)
        configure_accessible_widget(self, name=title, description=description)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 16, 12)
        layout.setSpacing(14)
        icon = _ProjectIcon(self, icon_id, 26, QPalette.ColorRole.Link)
        icon.setFixedSize(38, 38)
        layout.addWidget(icon)

        title_label = QLabel(title, self)
        title_label.setProperty("tbProjectOpenModeTitle", True)
        title_font = QFont(title_label.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        title_label.setFont(title_font)
        title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(title_label, 1, Qt.AlignmentFlag.AlignVCenter)

        arrow = _ProjectIcon(self, "chevron-right", 20, QPalette.ColorRole.Text)
        arrow.setFixedSize(28, 28)
        layout.addWidget(arrow)


class ProjectOpenChoiceDialog(QDialog):
    """Present project context and two explicit opening modes."""

    current_window_requested = pyqtSignal(str)
    new_window_requested = pyqtSignal(str)

    def __init__(self, project_name: str, project_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setModal(True)
        self.setWindowTitle("打开工程")
        self._project_path = project_path
        configure_accessible_widget(
            self,
            name="选择工程打开方式",
            description=f"选择在当前窗口或新窗口打开工程 {project_name}",
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(16)
        title = QLabel("选择打开方式", self)
        title_font = QFont(title.font())
        title_font.setPointSizeF(16.0)
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        configure_accessible_widget(title, name="选择打开方式")
        layout.addWidget(title)

        project_card = ThemedCard(self)
        project_layout = QHBoxLayout(project_card)
        project_layout.setContentsMargins(16, 12, 16, 12)
        project_layout.setSpacing(12)
        project_icon = _ProjectIcon(project_card, "folder", 26, QPalette.ColorRole.Link)
        project_icon.setFixedSize(34, 34)
        project_layout.addWidget(project_icon)
        project_text = QVBoxLayout()
        project_text.setContentsMargins(0, 0, 0, 0)
        project_text.setSpacing(2)
        name_label = ElidedLabel(project_name, project_card)
        name_label.setToolTip(project_name)
        ComponentStyle.apply_static(name_label, ComponentKind.LABEL)
        path_label = ElidedLabel(project_path, project_card)
        path_label.setToolTip(project_path)
        path_label.setProperty("tbSecondaryText", True)
        ComponentStyle.apply_static(path_label, ComponentKind.LABEL, ComponentDensity.COMPACT)
        project_text.addWidget(name_label)
        project_text.addWidget(path_label)
        project_layout.addLayout(project_text, 1)
        layout.addWidget(project_card)

        self.current_window_button = _OpenModeButton(
            "在当前窗口打开",
            "关闭当前工程视图并切换到所选工程",
            "home",
            self,
        )
        self.new_window_button = _OpenModeButton(
            "在新窗口打开",
            "保留当前窗口，同时打开独立窗口",
            "plus",
            self,
        )
        self.current_window_button.clicked.connect(self._open_current_window)
        self.new_window_button.clicked.connect(self._open_new_window)
        layout.addWidget(self.current_window_button)
        layout.addWidget(self.new_window_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=self)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("取消")
        cancel.setAccessibleName("取消打开工程")
        ComponentStyle.apply_static(cancel, ComponentKind.BUTTON)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(560, self.sizeHint().height())
        self.current_window_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def _open_current_window(self) -> None:
        self.current_window_requested.emit(self._project_path)
        self.accept()

    def _open_new_window(self) -> None:
        self.new_window_requested.emit(self._project_path)
        self.accept()


__all__ = ["ProjectOpenChoiceDialog"]
