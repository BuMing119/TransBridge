# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Focused configuration dialog for terminology extraction, preflight and cache ops."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, configure_dialog


class TerminologyExtractDialog(QDialog):
    """Host BuildView, ExtractionOptionsView and cache tools out of the main browsing surface."""

    opened = pyqtSignal()

    def __init__(self, build_view: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.build_view = build_view
        if parent is not None:
            parent.installEventFilter(self)
        configure_dialog(self)
        self.setProperty("tbTaskDialog", True)
        self.setWindowTitle("从项目提取术语")
        self.setAccessibleName("从项目提取术语设置")
        self.resize(680, 520)
        self.setMinimumSize(520, 380)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("tbDialogHeaderBar")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(20, 14, 20, 12)
        header_layout.setSpacing(4)
        title = QLabel("从项目提取术语", header)
        title.setProperty("tbTaskSectionTitle", True)
        subtitle = QLabel("提取结果先保存为草稿，检查差异并应用后才会用于后续翻译。", header)
        subtitle.setProperty("tbSecondary", True)
        subtitle.setWordWrap(True)
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)
        root.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(20, 16, 20, 16)
        body_layout.setSpacing(12)

        surface = QFrame(body)
        surface.setProperty("tbTaskSurface", True)
        surface_layout = QVBoxLayout(surface)
        surface_layout.setContentsMargins(0, 0, 0, 0)
        surface_layout.addWidget(build_view)
        body_layout.addWidget(surface)
        body_layout.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        footer = QFrame(self)
        footer.setObjectName("tbDialogFooterBar")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(20, 10, 20, 10)
        footer_layout.setSpacing(8)
        footer_layout.addWidget(build_view.preflight_button)
        footer_layout.addStretch(1)
        self.close_button = QPushButton("关闭", footer)
        self.close_button.setAutoDefault(False)
        ComponentStyle.apply_static(self.close_button, ComponentKind.BUTTON)
        self.close_button.clicked.connect(self.close)
        footer_layout.addWidget(self.close_button)
        footer_layout.addWidget(build_view.cancel_button)
        footer_layout.addWidget(build_view.build_button)
        root.addWidget(footer)

        build_view.build_requested.connect(self.hide)

    def open_extract(self) -> None:
        self.build_view.show()
        self.build_view.preflight_button.show()
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.show()
        screen = self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            margin = self.frameGeometry().height() - self.height()
            self.resize(min(self.width(), available.width() - 24), min(self.height(), available.height() - margin - 24))
            frame = self.frameGeometry()
            frame.moveCenter(available.center())
            self.move(frame.topLeft())
        self.raise_()
        self.activateWindow()
        self.opened.emit()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.parent() and event.type() in {QEvent.Type.Hide, QEvent.Type.Close}:
            self.hide()
        return super().eventFilter(watched, event)


__all__ = ["TerminologyExtractDialog"]
