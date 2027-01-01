# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review all tracked files and any installation choices before previewing changes."""

from __future__ import annotations

from pathlib import PureWindowsPath

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, WrappingLabel, make_separator
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox

from .presentation import action, badge, heading, note, section, set_badge


def source_combo(name: str, parent: QWidget) -> QComboBox:
    combo = ElidedComboBox(parent)
    combo.setAccessibleName(name)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)
    ComponentStyle.apply_static(combo, ComponentKind.INPUT)
    return combo


def source_label(source, index):
    return PureWindowsPath(source.label or source.location).name or f"文件 {index}"


class SourcePairs(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        card, intro = section(hero=True)
        row = QHBoxLayout()
        self.title = heading("")
        row.addWidget(self.title, 1)
        self.status = badge()
        row.addWidget(self.status)
        intro.addLayout(row)
        self.details = WrappingLabel(parent=self)
        intro.addWidget(self.details)
        self.archive = note()
        files = QHBoxLayout()
        files.addWidget(self.archive, 1)
        self.more = action("保存位置", None, icon="folder", quiet=True)
        self.more.setCheckable(True)
        files.addWidget(self.more)
        intro.addLayout(files)
        self.path = note()
        self.more.toggled.connect(self.path.setVisible)
        intro.addWidget(self.path)
        layout.addWidget(card)
        self.form = QFormLayout()
        self.form.setSpacing(6)
        layout.addLayout(self.form)
        self.confirm = QCheckBox("我已核对版本和所有文件", self)
        self.confirm.toggled.connect(self.changed)
        layout.addWidget(self.confirm)
        self._choices: dict[str, QComboBox] = {}
        self.clear()

    def clear(self) -> None:
        self.mapping = None
        self._choices.clear()
        while self.form.rowCount():
            self.form.removeRow(0)
        self.confirm.setChecked(False)
        self.more.setChecked(False)
        self.path.hide()
        self.hide()

    def populate(self, mapping, sources, archive, *, manual: bool, title: str) -> None:
        self.clear()
        self.mapping = mapping
        self.title.setText(title)
        self.details.setText("无法自动确认本地压缩包的版本，请对照官网核对。" if manual else "")
        self.details.setVisible(manual)
        self.archive.setText(archive.name)
        self.path.setText(f"压缩包\n{archive}\n\n导出时还要用到这些原版文件，请保留目录\n{mapping.directory}")
        for index, source in enumerate(sources, 1):
            if index > 1:
                self.form.addRow(make_separator())
            self._add_source(source, index)
        self.show()
        self._changed()
        focus = next((choice for choice in self._choices.values() if not choice.currentData()), self.confirm)
        if focus.isEnabled():
            focus.setFocus()

    def _add_source(self, source, index):
        candidates = [item for item in self.mapping.candidates if item.source_id == source.source_id]
        label = source_label(source, index)
        choice = source_combo(f"选择新版 {label}", self)
        self._choices[source.source_id] = choice
        choice.addItem("选择安装选项", None)
        for item in candidates:
            choice.addItem(f"{item.relative_path} · {item.issue}" if item.issue else item.relative_path, item.path)
            if item.issue:
                choice.model().item(choice.count() - 1).setEnabled(False)
        missing = source.source_id in self.mapping.missing
        ambiguous = source.source_id in self.mapping.ambiguous
        if not missing and not ambiguous and len(candidates) == 1:
            choice.setCurrentIndex(1)
        choice.setEnabled(not missing)
        title = heading(label)
        title.setToolTip(source.location)
        status = badge()
        row = QHBoxLayout()
        row.addWidget(title, 1)
        row.addWidget(status, alignment=Qt.AlignmentFlag.AlignRight)
        self.form.addRow(row)
        self.form.addRow(choice)
        choice.setVisible(ambiguous and not missing)
        detail = note()
        self.form.addRow(detail)

        def describe(selected):
            if missing:
                set_badge(status, "缺少文件", "error")
                detail.setText(next((item.issue for item in candidates if item.issue), "压缩包中没有这个文件。"))
            elif selected <= 0:
                set_badge(status, "待选择", "warning")
                detail.setText("请核对安装目录，选择与工程对应的文件。")
            else:
                item = candidates[selected - 1]
                set_badge(status, "已选", "success")
                resources = f"\n配套资源 · {'、'.join(item.resources)}" if item.resources else ""
                detail.setText(f"{item.relative_path}{resources}")
            self._changed()

        choice.currentIndexChanged.connect(describe)
        describe(choice.currentIndex())

    def _changed(self):
        self.confirm.setChecked(False)
        choices = self.paths()
        count = sum(bool(path) for path in choices.values())
        ready = count == len(choices) and not self.mapping.missing
        set_badge(self.status, f"已选 {count} / {len(choices)}", "success" if ready else "warning")
        self.confirm.setEnabled(ready)
        self.changed.emit()

    def issue(self) -> str:
        if self.mapping is None:
            return "请选择原版压缩包。"
        if self.mapping.missing:
            return "文件或配套资源缺失，请返回上一步更换压缩包。"
        if any(not choice.currentData() for choice in self._choices.values()):
            return "请为每个文件选择一个安装选项。"
        return ""

    def paths(self) -> dict[str, str]:
        return {key: choice.currentData() for key, choice in self._choices.items()}
