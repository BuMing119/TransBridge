# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit offline file choices, or a subset of a single export receipt."""

from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.mod_package.validation import PLUGIN_SUFFIXES
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import literal_tooltip, wrap_review_table

from .package_receipt import PackageChoice, PackageReceipt
from .presentation import action, heading, note


class PackageInputs(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent, receipt: PackageReceipt | None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        row = QHBoxLayout()
        self.title = heading("汉化文件")
        self.title.setMinimumHeight(40)
        row.addWidget(self.title, 1)
        if not receipt:
            row.addWidget(action("添加文件…", self.browse, icon="folder", quiet=True))
        layout.addLayout(row)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(("文件", "激活插件"))
        self.table.setAccessibleName("选择汉化文件，按空格勾选")
        self.table.setTabKeyNavigation(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.table.setMinimumHeight(4 * self.table.fontMetrics().lineSpacing() + 24)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 120)
        self.table.setColumnHidden(1, True)
        self.table.horizontalHeader().hide()
        self.table.itemChanged.connect(self._selection_changed)
        layout.addWidget(wrap_review_table(self.table, self), 1)
        self.resources = QCheckBox("只打包 Strings 或 BSA")
        self.resources.toggled.connect(self.changed)
        self.resources.setVisible(bool(receipt and any(row.has_resources for row in receipt.choices)))
        self.dsd_tip = note("条件译文需要 DSD 1.5 或更高版本。")
        layout.addWidget(self.dsd_tip)
        layout.addWidget(self.resources)
        self._plugin_tip = note("如果插件需要 Strings 或 BSA，请一并添加。")
        layout.addWidget(self._plugin_tip)
        if receipt:
            mixed = len({row.scheme_id for row in receipt.choices}) > 1
            if receipt.partial:
                layout.addWidget(note("部分文件导出失败或无法打包。请勾选要打包的文件。"))
            if mixed:
                layout.addWidget(note("请勾选同一译名方案下的文件。"))
            self._append(receipt.choices, checked=not receipt.partial and not mixed)
        self._selection_changed()

    def browse(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择汉化文件",
            "",
            "汉化文件 (*.esp *.esm *.esl *.strings *.dlstrings *.ilstrings *.bsa *.json)",
        )
        if paths:
            self._append(tuple(PackageChoice(Path(path)) for path in paths), checked=True)
            self._selection_changed()
            self.focus_selection()

    def focus_selection(self):
        for row in range(self.table.rowCount()):
            field = self.table.cellWidget(row, 1)
            if field and not field.text() and self.table.item(row, 0).checkState() == Qt.CheckState.Checked:
                field.setFocus()
                return
        self.table.setFocus()

    def _append(self, choices, *, checked):
        with QSignalBlocker(self.table):
            known = {
                item.data(Qt.ItemDataRole.UserRole).path: item
                for item in (self.table.item(i, 0) for i in range(self.table.rowCount()))
            }
            for choice in choices:
                path = choice.path
                if not choice.exported_plugin and not choice.dsd and path in known:
                    known[path].setCheckState(Qt.CheckState.Checked)
                    continue
                row = self.table.rowCount()
                self.table.insertRow(row)
                item = QTableWidgetItem(f"{path.parent.name} / {path.name}" if choice.scheme_id else path.name)
                item.setToolTip(literal_tooltip(str(path)))
                item.setData(Qt.ItemDataRole.UserRole, choice)
                item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, str(path))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, item)
                known[path] = item
                activation = choice.dsd["dsd"].get("plugin_name", "") if choice.dsd else ""
                if choice.needs_plugin or activation:
                    self.table.setColumnHidden(1, False)
                    self.table.horizontalHeader().show()
                if choice.needs_plugin:
                    name = QLineEdit()
                    name.setPlaceholderText("如 Demo.esp")
                    name.setAccessibleName(f"加载 {path.name} 的插件文件名")
                    ComponentStyle.apply_static(name, ComponentKind.INPUT)
                    name.textChanged.connect(self._selection_changed)
                    self.table.setCellWidget(row, 1, name)
                    self.table.setRowHeight(row, name.sizeHint().height() + 4)
                else:
                    editor = QTableWidgetItem(activation)
                    editor.setFlags(editor.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(row, 1, editor)

    def _selection_changed(self):
        selected = self.selected()
        self.title.setText(f"汉化文件 · 已选 {len(selected)}")
        self._plugin_tip.setVisible(
            any(
                not choice.exported_plugin and choice.path.suffix.casefold() in PLUGIN_SUFFIXES
                for choice, _ in selected
            )
        )
        self.dsd_tip.setVisible(any(choice.path.suffix.casefold() == ".json" for choice, _ in selected))
        self.changed.emit()

    def selected(self) -> tuple[tuple[PackageChoice, str], ...]:
        return tuple(
            (
                item.data(Qt.ItemDataRole.UserRole),
                (self.table.cellWidget(row, 1) or self.table.item(row, 1)).text().strip(),
            )
            for row in range(self.table.rowCount())
            if (item := self.table.item(row, 0)).checkState() == Qt.CheckState.Checked
        )
