# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD structure and bounded in-memory previews, independent of temporary directories."""

from PyQt6.QtCore import QBuffer, QIODevice, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QImageReader, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ThemedCard, WrappingLabel
from transbridge.ui.foundation.components.review import literal_tooltip, wrap_review_table


def installer_image(data: bytes) -> QPixmap:
    """Never use archive-provided paths or decode unbounded images on the UI thread."""
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    if bytes(reader.format()) not in {b"png", b"jpeg", b"gif", b"bmp", b"webp"}:
        return QPixmap()
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > 8_000_000:
        return QPixmap()
    if size.width() > 320 or size.height() > 170:
        reader.setScaledSize(size.scaled(QSize(320, 170), Qt.AspectRatioMode.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


class InstallerPreview(QTreeWidget):
    """Use display order to present steps and choices. Decisions always use the source key."""

    def __init__(self, rows, parent):
        super().__init__(parent)
        self.setAccessibleName("安装步骤和选项")
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setIndentation(14)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._nodes = {}
        self._rows = {}
        self._companions = {}
        self._fields = {}
        self._values = {}
        self._load(rows)
        self.expandAll()
        if self._nodes:
            self.setCurrentItem(next(iter(self._nodes.values())))

    def _load(self, rows):
        parents = {}
        previous = None
        for row in rows:
            if row.kind != "xml":
                continue
            *levels, field = row.context.split(" > ")
            names = (row.path, *levels)
            description = field == "选项描述"
            depth = {"安装步骤": 0, "选项组": 1, "选项名称": 2, "选项描述": 3}.get(field, 0)
            parent = self.invisibleRootItem()
            for level in range(1, min(depth, len(levels)) + 1):
                prefix = names[: level + 1]
                if prefix not in parents:
                    parents[prefix] = QTreeWidgetItem(parent, [levels[level - 1]])
                parent = parents[prefix]
            item = QTreeWidgetItem(parent)
            if depth < 3 and levels:
                parents[names] = item
            if depth < 2:
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            if (
                previous is not None
                and description
                and self._fields[previous.key] == "选项名称"
                and previous.path == row.path
                and previous.context.rpartition(" > ")[0] == row.context.rpartition(" > ")[0]
            ):
                self._companions[previous.key] = row
                self._companions[row.key] = previous
            item.setData(0, Qt.ItemDataRole.UserRole, row.key)
            self._nodes[row.key] = item
            self._rows[row.key] = row
            self._fields[row.key] = field
            self.update_translation(row.key, row.translation)
            previous = row

    def update_translation(self, key: str, text: str):
        if item := self._nodes.get(key):
            self._values[key] = text or self._rows[key].original
            label = "说明" if self._fields[key] == "选项描述" else self._values[key]
            item.setText(0, label.replace("\n", " "))
            item.setToolTip(0, literal_tooltip(self._values[key]))

    def current_row(self):
        node = self.currentItem()
        return self._rows.get(node.data(0, Qt.ItemDataRole.UserRole)) if node else None

    def parts(self):
        current = self.current_row()
        if current is None:
            return None, None
        companion = self._companions.get(current.key)
        if self._fields[current.key] == "选项描述":
            return companion, current
        return current, companion

    def select_key(self, key):
        self.setCurrentItem(self._nodes[key])

    def display_value(self, row):
        return self._values[row.key] if row else ""


class InstallerPage(QSplitter):
    """The selected option is shown with its own image, description and direct edit actions."""

    edit_requested = pyqtSignal()

    def __init__(self, tree, images, *, read_only):
        super().__init__(Qt.Orientation.Horizontal)
        self.tree = tree
        self._images = images
        self._image_key = None
        self._pixmap = QPixmap()
        self.setChildrenCollapsible(False)
        self.setHandleWidth(8)
        self.addWidget(wrap_review_table(tree))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setMinimumWidth(140)
        scroll.setAccessibleName("安装选项预览")
        self.addWidget(scroll)
        body = ThemedCard()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        self.title = WrappingLabel()
        self.title.setProperty("tbTaskSectionTitle", True)
        self.image = QLabel()
        self.image.setAccessibleName("安装选项图片")
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.description = WrappingLabel()
        for field in (self.title, self.image, self.description):
            field.setTextFormat(Qt.TextFormat.PlainText)
        self.edit_name = QPushButton("编辑名称")
        self.edit_description = QPushButton("编辑说明")
        self.edit_name.clicked.connect(lambda: self._edit(0))
        self.edit_description.clicked.connect(lambda: self._edit(1))
        for button, label in ((self.edit_name, self.title), (self.edit_description, self.description)):
            row = QHBoxLayout()
            row.addWidget(label, 1)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            button.setProperty("tbStartBrowse", True)
            button.setVisible(not read_only)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            layout.addLayout(row)
            if label == self.title:
                layout.addWidget(self.image)
        self._read_only = read_only
        layout.addStretch()
        scroll.setWidget(body)
        self.setSizes([210, 330])
        self.splitterMoved.connect(self._scale_image)

    def resizeEvent(self, event):  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._scale_image()

    def _scale_image(self):
        if not self._pixmap.isNull():
            width = self.widget(1).viewport().width() - 28
            width = min(max(1, width), self._pixmap.width())
            self.image.setPixmap(self._pixmap.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation))

    def _edit(self, part):
        if row := self.tree.parts()[part]:
            self.tree.select_key(row.key)
            self.edit_requested.emit()

    def refresh(self):
        name, description = self.tree.parts()
        current = name or description
        self.widget(1).setVisible(bool(current))
        if not current:
            return
        self.title.setText(self.tree.display_value(name))
        self.title.setVisible(bool(name))
        self.description.setText(self.tree.display_value(description))
        self.description.setVisible(bool(description))
        self.edit_name.setVisible(bool(not self._read_only and name and name.source != "skipped"))
        self.edit_description.setVisible(bool(not self._read_only and description and description.source != "skipped"))
        if current.image != self._image_key:
            self._image_key = current.image
            pixmap = installer_image(self._images.get(current.image, b"")) if current.image else QPixmap()
            self._pixmap = pixmap
            self._scale_image()
            self.image.setVisible(not pixmap.isNull())
