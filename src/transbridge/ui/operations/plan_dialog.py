# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared Qt presentation for write and FOMOD plans."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
)

from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    configure_dialog,
)
from transbridge.ui.foundation.components.review import style_dialog_buttons

from .plan_view import EditableControl, OperationPlanViewState
from .preflight_view import OperationPreflightResult, PreflightCheckStatus


class OperationPlanDialog(QDialog):
    """Presentation only: feature coordinators own draft mapping and submit."""

    choice_editor_type = QComboBox

    preflight_requested = pyqtSignal(str, object)
    return_to_edit_requested = pyqtSignal(str, object)
    confirm_requested = pyqtSignal(str, object)

    def __init__(self, plan: OperationPlanViewState, parent=None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setModal(False)
        self._plan = plan
        self._preflight: OperationPreflightResult | None = None
        self._field_edits: dict[str, QLineEdit | QCheckBox | QComboBox] = {}
        self.setWindowTitle(plan.title)
        configure_accessible_widget(self, name=plan.title, description="检查文件和输出位置，确认后开始")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self._summary = QLabel()
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setWordWrap(True)
        self._summary.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        configure_accessible_widget(self._summary, name="输出摘要")
        ComponentStyle.apply_static(self._summary, ComponentKind.NOTIFICATION)
        self._summary_scroll = QScrollArea(self)
        self._summary_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._summary_scroll.setWidgetResizable(True)
        self._summary_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._summary_scroll.setMinimumHeight(90)
        self._summary_scroll.setMaximumHeight(180)
        self._summary_scroll.setWidget(self._summary)
        configure_accessible_widget(self._summary_scroll, name="输出摘要详情")
        layout.addWidget(self._summary_scroll)
        self._fields_group = QGroupBox("输出选项")
        self._fields_group.setProperty("tbTaskPanel", True)
        self._fields = QFormLayout(self._fields_group)
        self._fields.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addWidget(self._fields_group)
        self._checks = QLabel()
        self._checks.setTextFormat(Qt.TextFormat.PlainText)
        self._checks.setWordWrap(True)
        configure_accessible_widget(self._checks, name="文件检查状态")
        ComponentStyle.apply_static(self._checks, ComponentKind.NOTIFICATION)
        ComponentStyle.apply_state(self._checks, SemanticState.INFO)
        self._checks_scroll = QScrollArea(self)
        self._checks_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._checks_scroll.setWidgetResizable(True)
        self._checks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._checks_scroll.setFixedHeight(120)
        self._checks_scroll.setWidget(self._checks)
        configure_accessible_widget(self._checks_scroll, name="文件检查详情")
        layout.addWidget(self._checks_scroll)
        self._preflight_button = QPushButton("检查文件")
        self._edit_button = QPushButton("返回编辑")
        self._confirm_button = QPushButton("确认并开始")
        for button in (self._preflight_button, self._edit_button, self._confirm_button):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            button.setAccessibleName(button.text())
        ComponentStyle.apply_state(self._confirm_button, SemanticState.WARNING)
        self._confirm_button.setEnabled(False)
        footer = QHBoxLayout()
        footer.addWidget(self._preflight_button)
        footer.addWidget(self._edit_button)
        footer.addWidget(self._confirm_button)
        footer.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        style_dialog_buttons(buttons)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        layout.addLayout(footer)
        self._preflight_button.clicked.connect(self._request_preflight)
        self._edit_button.clicked.connect(self._return_to_edit)
        self._confirm_button.clicked.connect(self._confirm)
        self.render_plan(plan)

    def render_plan(self, plan: OperationPlanViewState) -> None:
        self._plan = plan
        self._preflight = None
        self._confirm_button.setEnabled(False)
        self._checks.setText(plan.submit_disabled_reason or "尚未检查文件")
        update_accessible_state(self._checks, self._checks.text())
        self._checks.setProperty("tbStatusId", "not-run")
        ComponentStyle.apply_state(self._checks, SemanticState.INFO)
        self._summary.setText(
            f"目标：{plan.target}\n"
            f"范围：{plan.scope_summary}\n"
            f"模式：{plan.mode_summary}\n"
            f"冲突：{plan.conflict_summary}\n"
            f"备份：{plan.backup_summary}"
        )
        self._summary_scroll.verticalScrollBar().setValue(0)
        while self._fields.rowCount():
            self._fields.removeRow(0)
        self._field_edits.clear()
        for field in plan.editable_fields:
            if field.control is EditableControl.BOOLEAN:
                editor = QCheckBox(
                    "我确认覆盖已存在的输出文件（覆盖前备份）"
                    if field.field_id == "overwrite_confirmed"
                    else field.label
                )
                editor.setChecked(field.value.casefold() == "true")
            elif field.control is EditableControl.CHOICE:
                editor = self.choice_editor_type()
                for value, label in field.options:
                    editor.addItem(label, value)
                editor.setCurrentIndex(editor.findData(field.value))
            else:
                editor = QLineEdit(field.value)
            editor.setEnabled(field.enabled)
            editor.setAccessibleName(field.label)
            ComponentStyle.apply_static(editor, ComponentKind.INPUT)
            self._fields.addRow(field.label, editor)
            self._field_edits[field.field_id] = editor
        self._fields_group.setVisible(bool(self._field_edits))

    def render_preflight(self, result: OperationPreflightResult) -> None:
        if result.request_digest != self._plan.request_digest:
            raise ValueError("cannot render a preflight for a different plan")
        self._preflight = result
        lines = []
        icons = {
            PreflightCheckStatus.PASSED: "✓",
            PreflightCheckStatus.WARNING: "!",
            PreflightCheckStatus.BLOCKED: "×",
        }
        # A domain-specific remedy supersedes the shared conflict summary for display only.
        has_output_conflict = any(item.check_id == "FOMOD_OVERWRITE_CONFIRMATION_REQUIRED" for item in result.checks)
        for item in result.checks:
            if item.status is PreflightCheckStatus.PASSED or (has_output_conflict and item.check_id == "OVERWRITE"):
                continue
            suffix = f"：{item.reason}" if item.reason else ""
            lines.append(f"{icons[item.status]} {item.label}{suffix}")
        self._checks.setText("\n".join(lines) or "✓ 检查通过")
        update_accessible_state(self._checks, self._checks.text())
        statuses = {item.status for item in result.checks}
        if PreflightCheckStatus.BLOCKED in statuses:
            status_id, semantic_state = "blocked", SemanticState.ERROR
        elif PreflightCheckStatus.WARNING in statuses:
            status_id, semantic_state = "warning", SemanticState.WARNING
        else:
            status_id, semantic_state = "passed", SemanticState.SUCCESS
        self._checks.setProperty("tbStatusId", status_id)
        ComponentStyle.apply_state(self._checks, semantic_state)
        self._confirm_button.setEnabled(result.ready and result.confirmation_token is not None)
        for editor in self._field_edits.values():
            editor.setEnabled(False)

    def edited_values(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (
                field_id,
                ("true" if editor.isChecked() else "false")
                if isinstance(editor, QCheckBox)
                else str(editor.currentData() or "")
                if isinstance(editor, QComboBox)
                else editor.text(),
            )
            for field_id, editor in self._field_edits.items()
        )

    def _request_preflight(self) -> None:
        self.preflight_requested.emit(self._plan.session_id, self.edited_values())

    def _return_to_edit(self) -> None:
        self._preflight = None
        self._confirm_button.setEnabled(False)
        for editor in self._field_edits.values():
            editor.setEnabled(True)
        self.return_to_edit_requested.emit(self._plan.session_id, self.edited_values())

    def _confirm(self) -> None:
        token = None if self._preflight is None else self._preflight.confirmation_token
        if token is not None:
            self.confirm_requested.emit(self._plan.session_id, token)
