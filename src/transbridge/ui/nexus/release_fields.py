# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Edit optional page changes separately from the distributable's metadata."""

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.contracts import Selection
from transbridge.application.nexus.release_plan import ReleaseMetadata, display_name_error
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .presentation import action, note


def _labeled(title: str, editor: QWidget) -> QWidget:
    row = QWidget()
    layout = QVBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    label = note(title)
    label.setBuddy(editor)
    editor.setAccessibleName(title)
    layout.addWidget(label)
    layout.addWidget(editor)
    return row


class ReleaseFields(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        form = QVBoxLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)
        self.mode = ElidedComboBox()
        self.mode.addItem("添加新文件")
        self.mode.currentIndexChanged.connect(self._switch_mode)
        self._mode_row = _labeled("发布方式", self.mode)
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如 Chinese Translation")
        self.version = QLineEdit()
        self.version.setPlaceholderText("例如 1.2.0")
        self.category = ElidedComboBox()
        for label, key in (("主文件", "main"), ("可选文件", "optional"), ("其他文件", "miscellaneous")):
            self.category.addItem(label, key)
        self._required = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._required.setSpacing(10)
        self._required.addWidget(self._mode_row, 1, Qt.AlignmentFlag.AlignTop)
        for label, field, stretch in (
            ("显示名称（英文）", self.name, 2),
            ("版本号", self.version, 1),
            ("文件分类", self.category, 1),
        ):
            row = _labeled(label, field)
            if field is self.name:
                self._name_error = note()
                ComponentStyle.apply_state(self._name_error, SemanticState.ERROR)
                self._name_error.hide()
                row.layout().addWidget(self._name_error)
                field.textChanged.connect(self._validate_name)
            self._required.addWidget(row, stretch, Qt.AlignmentFlag.AlignTop)
        form.addLayout(self._required)

        self.archive_previous = QCheckBox("归档旧版本")
        self.sync_version = QCheckBox("同步页面版本号")
        self.edit_summary = QCheckBox("修改页面简介")
        self.edit_body = QCheckBox("修改页面正文")
        self._options = QWidget()
        options = FilterFlowLayout(self._options)
        options.setSpacing(12)
        for option in (self.archive_previous, self.sync_version, self.edit_summary, self.edit_body):
            options.addWidget(option)
            option.toggled.connect(self.changed)
        form.addWidget(self._options)
        self.summary = QLineEdit()
        self.summary.setAccessibleName("页面简介")
        self.summary.setPlaceholderText("简要介绍汉化内容")
        self.body = QPlainTextEdit()
        self.body.setAccessibleName("页面正文")
        self.body.setPlaceholderText("页面正文支持 BBCode")
        for option, field in ((self.edit_summary, self.summary), (self.edit_body, self.body)):
            option.toggled.connect(field.setVisible)
            form.addWidget(field)
            field.hide()

        self.details = action("文件说明与更新日志", None, icon="book", quiet=True)
        self.details.setCheckable(True)
        self.details.toggled.connect(
            lambda show: self.details.setText("收起说明与更新日志" if show else "文件说明与更新日志")
        )
        form.addWidget(self.details, 0, Qt.AlignmentFlag.AlignLeft)
        self.description = QLineEdit()
        self.changelog = QPlainTextEdit()
        self.changelog.setPlaceholderText("每行一条，留空则不发布日志")
        for label, field in (("文件说明", self.description), ("更新日志", self.changelog)):
            row = _labeled(label, field)
            self.details.toggled.connect(row.setVisible)
            form.addWidget(row)
            row.hide()

        self.category.currentIndexChanged.connect(self.changed)
        for editor in (self.name, self.version, self.description, self.changelog, self.summary, self.body):
            editor.textChanged.connect(self.changed)
            ComponentStyle.apply_static(editor, ComponentKind.INPUT)
        for editor in (self.mode, self.category):
            ComponentStyle.apply_static(editor, ComponentKind.INPUT)
        for editor, lines in ((self.changelog, 4), (self.body, 8)):
            editor.setMaximumHeight(editor.fontMetrics().lineSpacing() * lines + 20)
            editor.setTabChangesFocus(True)
        self.set_target(None)

    def _validate_name(self, name: str) -> None:
        message = display_name_error(name) if name else ""
        self._name_error.setText(message)
        self._name_error.setVisible(bool(message))
        self.name.setAccessibleDescription(message)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        narrow = event.size().width() < max(590, 40 * self.fontMetrics().horizontalAdvance("汉"))
        direction = QBoxLayout.Direction
        self._required.setDirection(direction.TopToBottom if narrow else direction.LeftToRight)

    @property
    def updating(self) -> bool:
        return self.mode.currentIndex() == 1

    def _switch_mode(self) -> None:
        self.archive_previous.setVisible(self.updating)
        self.changed.emit()

    def set_target(self, selection: Selection | None, *, keep_edits: bool = False) -> None:
        """A new destination cannot inherit selected edits to a previous page."""
        with QSignalBlocker(self):
            self._mode_row.setVisible(bool(selection and selection.file))
            self._options.setVisible(bool(selection))
            if not keep_edits:
                self.mode.removeItem(1)
                if selection and selection.file:
                    self.mode.addItem("更新已有文件")
                    self.mode.setCurrentIndex(1)
                self.edit_summary.setChecked(False)
                self.edit_body.setChecked(False)
            if not self.edit_summary.isChecked():
                self.summary.setText(selection.page.summary or "" if selection else "")
            if not self.edit_body.isChecked():
                self.body.setPlainText(selection.page.description or "" if selection else "")
        self.changed.emit()

    def apply(self, metadata: ReleaseMetadata) -> None:
        with QSignalBlocker(self):
            self.name.setText(metadata.name)
            self.version.setText(metadata.version)
            self.category.setCurrentIndex(self.category.findData(metadata.category))
            self.description.setText(metadata.description)
            self.changelog.setPlainText(metadata.changelog)
            self.details.setChecked(bool(metadata.description or metadata.changelog))
            self.archive_previous.setChecked(metadata.archive_previous)
            self.sync_version.setChecked(metadata.sync_version)
            self.edit_summary.setChecked(metadata.summary is not None)
            self.edit_body.setChecked(metadata.page_description is not None)
            if metadata.summary is not None:
                self.summary.setText(metadata.summary)
            if metadata.page_description is not None:
                self.body.setPlainText(metadata.page_description)
        self.changed.emit()

    def metadata(self) -> ReleaseMetadata:
        return ReleaseMetadata(
            name=self.name.text(),
            version=self.version.text(),
            category=self.category.currentData() or "",
            description=self.description.text(),
            changelog=self.changelog.toPlainText(),
            archive_previous=self.updating and self.archive_previous.isChecked(),
            sync_version=self.sync_version.isChecked(),
            summary=self.summary.text() if self.edit_summary.isChecked() else None,
            page_description=self.body.toPlainText() if self.edit_body.isChecked() else None,
        )
