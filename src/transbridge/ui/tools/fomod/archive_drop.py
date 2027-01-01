# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose a local MOD without submitting it for translation."""

from pathlib import Path

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout

from transbridge.ui.foundation.components import ElidedLabel
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon

from .archive_path import ArchivePath


def _local_archive(event) -> str:
    if not event.possibleActions() & Qt.DropAction.CopyAction:
        return ""
    urls = event.mimeData().urls()
    if len(urls) != 1 or not urls[0].isLocalFile() or urls[0].host():
        return ""
    path = urls[0].toLocalFile()
    return path if Path(path).suffix.casefold() in {".7z", ".zip", ".rar"} else ""


class ArchiveDrop(QPushButton):
    """One keyboard-accessible file chooser with an optional editable path."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("startPluginDropTarget")
        self.setProperty("tbLocalDropTarget", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(6)
        layout.addStretch()
        self._icon = QLabel(self)
        self._icon.setObjectName("startDropIcon")
        self._icon.setFixedSize(44, 44)
        layout.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(4)
        self.title = ElidedLabel(parent=self)
        self.title.setProperty("tbStartPanelHeading", True)
        self._hint = QLabel(self)
        self._hint.setProperty("tbSecondary", True)
        layout.addWidget(self.title)
        layout.addWidget(self._hint)
        for label in (self._icon, self.title, self._hint):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.path_toggle = QPushButton("输入路径", self)
        self.path_toggle.setProperty("tbStartBrowse", True)
        self.path_toggle.setAutoDefault(False)
        self.path_toggle.clicked.connect(self._edit_path)
        layout.addWidget(self.path_toggle, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.path = ArchivePath("要翻译的 MOD", self)
        self.path.setPlaceholderText("输入 MOD 压缩包的路径")
        self.path.setAcceptDrops(False)
        self.path.hide()
        self.path.textChanged.connect(self._show_archive)
        self.path.editingFinished.connect(self._finish_edit)
        layout.addWidget(self.path)
        layout.addStretch()
        self._show_archive("")

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return self.layout().minimumSize()

    def sizeHint(self):  # noqa: N802 - Qt override
        return self.layout().sizeHint()

    def _edit_path(self):
        self.path_toggle.hide()
        self.path.show()
        self.path.setFocus(Qt.FocusReason.OtherFocusReason)

    def _finish_edit(self):
        if not self.path.text().strip():
            self.path.hide()
            self.path_toggle.show()

    def _show_archive(self, path: str):
        path = path.strip()
        name = Path(path).name if path else ""
        self.title.set_full_text(name or "点击选择 MOD，或拖到这里")
        self._hint.setText("点击更换压缩包" if name else "ZIP、7z 或 RAR 压缩包")
        self.setAccessibleName(f"更换 MOD，当前为 {name}" if name else "选择 MOD 压缩包")
        self.setAccessibleDescription(self._hint.text())
        self.setToolTip(literal_tooltip(path))
        if path or self.path.hasFocus():
            self.path_toggle.hide()
            self.path.show()
        else:
            self._finish_edit()
        self._refresh_icon()

    def _refresh_icon(self):
        name = "package" if self.path.text().strip() else "cloud-upload"
        self._icon.setPixmap(tabler_icon(self, name, 24, semantic="accent").pixmap(24, 24))

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "path"):
            self._refresh_icon()

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if self.hasFocus() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event):  # noqa: N802 - Qt override
        if self.isEnabled() and _local_archive(event):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):  # noqa: N802 - Qt override
        path = _local_archive(event)
        if self.isEnabled() and path:
            self.path.setText(path)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()
