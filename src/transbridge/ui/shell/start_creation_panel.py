# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""New-project choices on the standard Start page."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPalette
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.tabler_icons import tabler_icon


class _CreationButton(QPushButton):
    """Keep normal button activation and focus while laying out the icon and two text lines."""

    def __init__(self, title: str, detail: str, glyph: str, parent: QWidget, *, drop: bool = False) -> None:
        super().__init__(title, parent)
        self._glyph = glyph
        self.setObjectName("startPluginDropTarget" if drop else "startCreationChoice")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(140 if drop else 72)
        configure_accessible_widget(self, name=title, description=detail)

        self._tile = QLabel(self)
        self._tile.setObjectName("startDropIcon" if drop else "startCreationIcon")
        self._tile.setFixedSize(40, 40)
        self._tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tile.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        labels = QVBoxLayout()
        labels.setSpacing(3)
        for value, name in ((title, "startCreationTitle"), (detail, "startCreationDetail")):
            label = ElidedLabel(value, self)
            label.setObjectName(name)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            if drop:
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            labels.addWidget(label)

        self._chevron = None
        if drop:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(10, 14, 10, 14)
            layout.setSpacing(8)
            layout.addStretch()
            layout.addWidget(self._tile, alignment=Qt.AlignmentFlag.AlignHCenter)
            layout.addLayout(labels)
            layout.addStretch()
            # The shell-wide SafeDropBinding owns validation and the project/open checks.
            self.setProperty("tbLocalDropTarget", True)
            self.setAcceptDrops(True)
        else:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(14, 10, 13, 10)
            layout.setSpacing(11)
            layout.addWidget(self._tile)
            layout.addLayout(labels, 1)
            self._chevron = QLabel(self)
            self._chevron.setFixedSize(14, 14)
            self._chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(self._chevron)

    def initStyleOption(self, option: QStyleOptionButton) -> None:  # noqa: N802 - Qt override
        super().initStyleOption(option)
        option.text = ""
        option.icon = QIcon()

    def refresh_icons(self, palette: QPalette) -> None:
        icon = tabler_icon(self, self._glyph, 22, semantic="accent", palette=palette)
        self.setIcon(icon)
        self._tile.setPixmap(icon.pixmap(QSize(22, 22)))
        if self._chevron is not None:
            self._chevron.setPixmap(tabler_icon(self, "chevron-right", 14, palette=palette).pixmap(14, 14))


class StartCreationPanel(QWidget):
    choose_plugin_requested = pyqtSignal()
    create_empty_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        heading = QLabel("新建工程", self)
        heading.setObjectName("startCreationHeading")
        layout.addWidget(heading)
        self.new_from_file = _CreationButton("从文件新建工程", "导入 .esp / .esm / .esl 文件", "file-plus", self)
        self.empty_button = _CreationButton("创建空工程", "稍后添加翻译文件", "plus", self)
        self.drop_button = _CreationButton(
            "拖放插件文件到此处", "支持 .esp / .esm / .esl", "cloud-upload", self, drop=True
        )
        self.new_from_file.clicked.connect(self.choose_plugin_requested)
        self.empty_button.clicked.connect(self.create_empty_requested)
        self.drop_button.clicked.connect(self.choose_plugin_requested)
        layout.addWidget(self.new_from_file)
        layout.addWidget(self.empty_button)
        layout.addSpacing(10)
        layout.addWidget(self.drop_button)
        layout.addSpacing(10)

        tip = QFrame(self)
        tip.setObjectName("startCreationTip")
        tip_row = QHBoxLayout(tip)
        tip_row.setContentsMargins(12, 12, 12, 12)
        self._tip_icon = QLabel(tip)
        self._tip_icon.setFixedSize(16, 16)
        tip_row.addWidget(self._tip_icon, alignment=Qt.AlignmentFlag.AlignTop)
        tip_label = QLabel("打开本地工程时，可选择\n当前窗口或新窗口。", tip)
        tip_label.setObjectName("startCreationTipText")
        tip_row.addWidget(tip_label, 1)
        layout.addWidget(tip)
        layout.addStretch(1)
        self.refresh_icons(self.palette())

    def set_creation_available(self, available: bool, reason: str = "") -> None:
        for button in (self.new_from_file, self.empty_button, self.drop_button):
            button.setEnabled(available)
            button.setToolTip("" if available else reason)

    def refresh_icons(self, palette: QPalette) -> None:
        for button in (self.new_from_file, self.empty_button, self.drop_button):
            button.refresh_icons(palette)
        self._tip_icon.setPixmap(tabler_icon(self, "sparkles", 16, semantic="accent", palette=palette).pixmap(16, 16))
