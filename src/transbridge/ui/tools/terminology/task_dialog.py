# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Persistent secondary windows for auxiliary terminology tasks."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, configure_dialog


def fit_window_to_screen(window: QWidget, *, only_if_overflow: bool = False) -> None:
    """Clamp window size and center it inside the current screen's available geometry."""
    screen = window.screen()
    if screen is None:
        return
    available = screen.availableGeometry()
    if only_if_overflow and available.contains(window.frameGeometry()):
        return
    frame = window.frameGeometry()
    frame_w = max(0, frame.width() - window.width())
    frame_h = max(0, frame.height() - window.height())
    target_w = min(window.width(), max(window.minimumWidth(), available.width() - frame_w - 24))
    target_h = min(window.height(), max(window.minimumHeight(), available.height() - frame_h - 24))
    window.resize(target_w, target_h)
    fitted = window.frameGeometry()
    fitted.moveCenter(available.center())
    window.move(fitted.topLeft())


class TerminologyTaskDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None, *, description: str = "") -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.close_guard = None
        if parent is not None:
            parent.installEventFilter(self)
        configure_dialog(self)
        self.setWindowTitle(title)
        self.setProperty("tbTaskDialog", True)
        self.resize(1100, 720)
        self.setMinimumSize(320, 240)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("tbDialogHeaderBar")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 10)
        header_layout.setSpacing(2)
        heading = QLabel(title, header)
        heading.setProperty("tbTaskSectionTitle", True)
        header_layout.addWidget(heading)
        if description:
            desc = QLabel(description, header)
            desc.setProperty("tbSecondary", True)
            desc.setWordWrap(True)
            header_layout.addWidget(desc)
        outer.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget(scroll)
        self.content = QVBoxLayout(body)
        self.content.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        footer = QFrame(self)
        footer.setObjectName("tbDialogFooterBar")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(20, 10, 20, 10)
        footer_layout.addStretch(1)
        self.close_button = QPushButton("完成并返回", footer)
        ComponentStyle.apply_static(self.close_button, ComponentKind.BUTTON)
        self.close_button.clicked.connect(self.close)
        footer_layout.addWidget(self.close_button)
        outer.addWidget(footer)

    def open_task(self) -> None:
        # Search fields own Enter; page buttons must not become dialog defaults.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.show()
        fit_window_to_screen(self)
        self.raise_()
        self.activateWindow()

    def eventFilter(self, watched, event):  # noqa: N802
        if watched is self.parent() and event.type() in {QEvent.Type.Hide, QEvent.Type.Close}:
            self.hide()
        return super().eventFilter(watched, event)

    def reject(self) -> None:
        if self.close_guard is None or self.close_guard():
            super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.close_guard is not None and not self.close_guard():
            event.ignore()
            return
        event.accept()


__all__ = ["TerminologyTaskDialog", "fit_window_to_screen"]
