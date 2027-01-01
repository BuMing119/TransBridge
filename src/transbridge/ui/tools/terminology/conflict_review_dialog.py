# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review the actual alternatives and evidence before recording a draft decision."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.terminology.conflict_usage import conflict_usage
from transbridge.application.terminology.conflicts import ConflictResolutionOperation
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.components.review import style_dialog_buttons, wrap_review_table
from transbridge.ui.foundation.components.text_comparison import TextComparison

from .draft_write_queue import DraftWriteDiscarded, draft_failure_message


@dataclass(frozen=True, slots=True)
class ConflictReviewChoice:
    operation: ConflictResolutionOperation
    translation: str | None = None
    plugin_id: str | None = None


class _EvidenceModel(QAbstractTableModel):
    headers = ("原文", "译文", "插件", "来源", "条目", "上下文")

    def __init__(self, evidence, parent=None):
        super().__init__(parent)
        self._items = tuple(evidence)

    def rowCount(self, parent=QModelIndex()):  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802 - Qt API
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802 - Qt API
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        item = self._items[index.row()]
        return (
            item.original,
            item.translation,
            item.plugin_scope or "整个工程",
            " → ".join(item.source_chain),
            item.entry_key,
            item.context,
        )[index.column()]


class ConflictReviewDialog(QDialog):
    save_requested = pyqtSignal(object)

    def __init__(self, details, parent=None):
        super().__init__(parent)
        self.details = details
        self.choice = None
        self._saving = False
        self._submitted = False
        self._context_active = True
        self.setWindowTitle("选择采用的译名")
        self.resize(960, 620)
        outer = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        body = QWidget(scroll)
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        title = QLabel(f"原名：{details.conflict.normalized_original}", self)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        current = (
            "；".join(
                f"{item.scope.plugin_id or '整个工程'}：{'已停用' if item.suppressed else item.translation}"
                for item in details.decisions
            )
            or "尚未决定"
        )
        self.current_label = QLabel(f"当前草稿决定：{current}", self)
        self.current_label.setTextFormat(Qt.TextFormat.PlainText)
        self.current_label.setWordWrap(True)
        layout.addWidget(self.current_label)
        self.judgment_label = QLabel(self)
        self.judgment_label.setTextFormat(Qt.TextFormat.PlainText)
        self.judgment_label.setWordWrap(True)
        self.judgment_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notes = getattr(details.conflict, "notes", "")
        canonical = getattr(details.conflict, "recommended_translation", None)
        self.judgment_label.setText(
            (
                f"LLM 判定为同一术语，归并译名：{canonical}。原词条译文不变。\n"
                if str(getattr(details.conflict, "status", "")) == "equivalent"
                else ""
            )
            + (f"判断说明：{notes}" if notes else "")
        )
        judgment_scroll = QScrollArea(self)
        judgment_scroll.setWidgetResizable(True)
        judgment_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        judgment_scroll.setWidget(self.judgment_label)
        judgment_scroll.setMaximumHeight(100)
        judgment_scroll.hide()
        judgment_toggle = QPushButton("查看 LLM 判断说明", self)
        ComponentStyle.apply_static(judgment_toggle, ComponentKind.BUTTON)
        judgment_toggle.setCheckable(True)
        judgment_toggle.setVisible(bool(self.judgment_label.text()))
        judgment_toggle.toggled.connect(judgment_scroll.setVisible)
        layout.addWidget(judgment_toggle)
        layout.addWidget(judgment_scroll)
        self.candidates_label = QLabel(
            "选择采用的译名，再保存；需要自定义译名可展开进阶选项。",
            self,
        )
        self.candidates_label.setTextFormat(Qt.TextFormat.PlainText)
        self.candidates_label.setWordWrap(True)
        layout.addWidget(self.candidates_label)
        layout.addWidget(QLabel(f"全部来源证据（{len(details.evidence)} 条；出现次数仅供参考）", self))
        self.evidence = QTableView(self)
        self.evidence.setModel(_EvidenceModel(details.evidence, self.evidence))
        self.evidence.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.evidence.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.evidence.setWordWrap(False)
        self.evidence.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column in (2, 3, 4, 5):
            self.evidence.hideColumn(column)
        self.evidence.setMaximumHeight(120)
        layout.addWidget(wrap_review_table(self.evidence))
        self.reader = TextComparison("完整原文", "完整译文")
        self.original_text, self.translation_text = self.reader.left, self.reader.right
        layout.addWidget(self.reader, 1)
        self.evidence.selectionModel().currentRowChanged.connect(self._read_evidence)
        form = QFormLayout()
        self.operation = QComboBox(self)
        self.operation.addItem("统一采用译名", ConflictResolutionOperation.UNIFY)
        self.operation.addItem("仅为指定插件采用译名", ConflictResolutionOperation.PLUGIN_EXCEPTION)
        self.operation.addItem("排除此术语（发布后停用）", ConflictResolutionOperation.IGNORE)
        self.translation = QComboBox(self)
        self.translation.setEditable(True)
        self.translation.addItems([variant.normalized_translation for variant in details.conflict.variants])
        if canonical:
            self.translation.setCurrentText(canonical)
        self.candidate_group = QButtonGroup(self)
        self.candidate_buttons = []
        choices = QVBoxLayout()
        for usage in conflict_usage(details.conflict, details.evidence):
            button = QRadioButton(f"{usage.translation}（{usage.count} 条去重词条）", self)
            button.setProperty("translation", usage.translation)
            button.setToolTip(usage.translation)
            button.clicked.connect(lambda _checked=False, text=usage.translation: self.translation.setCurrentText(text))
            self.candidate_group.addButton(button)
            self.candidate_buttons.append(button)
            choices.addWidget(button)
        layout.insertLayout(layout.indexOf(self.candidates_label) + 1, choices)
        selected_plugin = getattr(details.conflict, "status", "") == "plugin_exception"
        effective = next(
            (
                item
                for item in details.decisions
                if not item.suppressed and bool(item.scope.plugin_id) == selected_plugin
            ),
            None,
        )
        if effective is not None:
            self.translation.setCurrentText(effective.translation)
        self.plugin = QComboBox(self)
        for field in (self.operation, self.translation, self.plugin):
            ComponentStyle.apply_static(field, ComponentKind.INPUT)
        self.plugin.addItems(list(details.plugin_ids))
        if selected_plugin and effective is not None:
            self.operation.setCurrentIndex(1)
            self.plugin.setCurrentText(effective.scope.plugin_id)
        elif getattr(details.conflict, "status", "") == "ignored":
            self.operation.setCurrentIndex(2)
        form.addRow("处理方式", self.operation)
        form.addRow("采用译名（可输入）", self.translation)
        form.addRow("插件", self.plugin)
        self.advanced = QWidget(self)
        self.advanced.setLayout(form)
        self.advanced_toggle = QPushButton("进阶选项：自定义译名、插件特例或排除", self)
        ComponentStyle.apply_static(self.advanced_toggle, ComponentKind.BUTTON)
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self.advanced.setVisible)
        layout.addWidget(self.advanced_toggle)
        layout.addWidget(self.advanced)
        self.advanced.setVisible(self.operation.currentIndex() != 0)
        self.advanced_toggle.setChecked(self.operation.currentIndex() != 0)
        self.keep_button = QPushButton("确认保留当前译名", self)
        ComponentStyle.apply_static(self.keep_button, ComponentKind.BUTTON)
        self.keep_button.setVisible(effective is not None)
        self.keep_button.clicked.connect(lambda: self._keep(effective))
        layout.addWidget(self.keep_button)
        self.explanation = QLabel("保存只修改当前草稿；检查发布影响并发布后才会用于后续翻译。", self)
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        self.error = QLabel(self)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setAccessibleName("审核决定保存状态")
        layout.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存审核决定")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("稍后处理")
        style_dialog_buttons(self.buttons, primary=QDialogButtonBox.StandardButton.Save)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        self.operation.currentIndexChanged.connect(self._update_controls)
        self.translation.currentTextChanged.connect(self._update_controls)
        self._update_controls()
        self._initial_inputs = self._inputs()
        if details.evidence:
            self.evidence.selectRow(0)
        context_invalidated = getattr(parent, "context_invalidated", None)
        if context_invalidated is not None:
            context_invalidated.connect(self._context_changed)

    def _read_evidence(self, index, _previous):
        if index.isValid():
            item = self.details.evidence[index.row()]
            self.reader.set_texts(item.original, item.translation)
            self.evidence.setToolTip(f"来源：{' → '.join(item.source_chain)}\n条目：{item.entry_key}")

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        available = self.screen().availableGeometry()
        frame_margin = self.frameGeometry().height() - self.height()
        self.resize(
            min(self.width(), available.width() - 24), min(self.height(), available.height() - frame_margin - 24)
        )
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    def _keep(self, decision):
        if decision is None or self._saving or not self._context_active:
            return
        self.operation.setCurrentIndex(1 if decision.scope.plugin_id else 0)
        self.translation.setCurrentText(decision.translation)
        if decision.scope.plugin_id:
            self.plugin.setCurrentText(decision.scope.plugin_id)
        self._save()

    def _update_controls(self, *_args):
        operation = self.operation.currentData()
        excluded = operation is ConflictResolutionOperation.IGNORE
        scoped = operation is ConflictResolutionOperation.PLUGIN_EXCEPTION
        editable = not self._saving and self._context_active
        self.candidate_group.setExclusive(False)
        for button in self.candidate_buttons:
            button.setChecked(not excluded and button.property("translation") == self.translation.currentText())
            button.setEnabled(editable and not excluded)
        self.candidate_group.setExclusive(True)
        self.operation.setEnabled(editable)
        self.translation.setEnabled(not excluded and (not self._saving or not self._context_active))
        self.plugin.setEnabled(editable and scoped)
        self.keep_button.setEnabled(editable)
        valid = excluded or (bool(self.translation.currentText().strip()) and (not scoped or self.plugin.count() > 0))
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(editable and valid)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setEnabled(not self._saving)
        self.explanation.setText(
            "排除会在发布后停用此原名的项目范围决定；已有插件特例保持不变，可在草稿中分别停用。"
            if excluded
            else "保存只修改当前草稿；检查发布影响并发布后才会用于后续翻译。"
        )

    def _save(self):
        if not self.buttons.button(QDialogButtonBox.StandardButton.Save).isEnabled():
            return
        operation = self.operation.currentData()
        if operation is ConflictResolutionOperation.IGNORE:
            answer = QMessageBox.question(
                self,
                "排除此术语",
                "确认在下一次发布后停用此原名的项目范围决定吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.choice = ConflictReviewChoice(
            operation,
            None if operation is ConflictResolutionOperation.IGNORE else self.translation.currentText().strip(),
            self.plugin.currentText() if operation is ConflictResolutionOperation.PLUGIN_EXCEPTION else None,
        )
        self._submitted = True
        self.set_saving(True)
        self.save_requested.emit(self.choice)

    @property
    def has_unsaved_inputs(self) -> bool:
        return self._submitted or self._inputs() != self._initial_inputs

    def _inputs(self) -> tuple:
        return self.operation.currentData(), self.translation.currentText(), self.plugin.currentText()

    def _context_changed(self) -> None:
        self._context_active = False
        # Keep the submitted text available for selection and copying in the old context.
        text = self.translation.currentText()
        self.translation.clear()
        self.translation.setEditText(text)
        self.translation.lineEdit().setReadOnly(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("关闭")
        self.set_saving(self._saving)

    def set_saving(self, saving: bool) -> None:
        self._saving = saving
        self._update_controls()
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("正在保存…" if saving else "保存审核决定")
        if self._context_active:
            self.error.setText("正在保存草稿，请稍候…" if saving else "")
        else:
            self.error.setText(
                "工程或翻译版本已变化，正在完成原版本的保存。输入可复制，保存结束后可关闭。"
                if saving
                else "工程或翻译版本已变化，此窗口不再接受保存。输入已保留，可复制后关闭；请切回原版本并重新打开审核。"
            )

    def saved(self, _result=None) -> None:
        self.set_saving(False)
        self._submitted = False
        self._initial_inputs = self._inputs()
        self.accept()

    def save_failed(self, error: object) -> None:
        self.set_saving(False)
        if isinstance(error, DraftWriteDiscarded):
            # The workbench close confirmation already authorized discarding this choice.
            super().reject()
            return
        recovery = (
            "审核决定已保留，可重试；若草稿已变化，请复制输入后取消并重新打开审核。"
            if self._context_active
            else "工程或翻译版本已变化，输入未保存且已保留，可复制后关闭；请切回原版本并重新打开审核。"
        )
        self.error.setText(f"未能保存。{draft_failure_message(error)}\n{recovery}")

    def reject(self) -> None:
        if self._saving:
            return
        if self.has_unsaved_inputs:
            answer = QMessageBox.question(
                self,
                "放弃未保存的审核决定？",
                "审核决定尚未保存到草稿。确定放弃这些输入吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._saving:
            event.ignore()
        else:
            super().closeEvent(event)
