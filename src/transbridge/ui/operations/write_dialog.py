# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Write-plan execution feedback, retained until the user closes the result."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from transbridge.application.io.export_log import record_overwrite_stop
from transbridge.application.io.native_write import directory_output_filename
from transbridge.application.preflight.sources import existing_reference
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.text_encoding import TEXT_FORMATS

from .execution_dialog import ExecutionPlanDialog
from .export_format_combo import ExportFormatComboBox
from .preflight_view import PreflightCheckStatus
from .write_actions import add_write_actions, confirm_overwrite, needs_result_view, requires_overwrite
from .write_destinations import DIRECTORY, ORIGINAL
from .write_json_export import FORMAT_NAMES
from .write_scheme_fields import configure_scheme_fields
from .write_schemes import PREFIX
from .write_window_layout import install_write_layout


class WritePlanDialog(ExecutionPlanDialog):
    """Keep task results on the GUI thread and require fresh preflight for retries."""

    plan_input_changed = pyqtSignal()
    scheme_comparison_requested = pyqtSignal(object)
    operation_label = "导出"
    show_transfer_counts = False
    show_plan_summary = False
    choice_editor_type = ExportFormatComboBox

    def __init__(self, plan, _context=None, parent=None) -> None:
        self._rendering = False
        self._path_buttons = []
        self._path_rows = {}
        self._has_selected_schemes = False
        self._overwrite = None
        self._save_original_button = None
        self._automatic_export = False
        self._approved_targets = None
        self._write_actions = []
        self._action_context = None
        self._retry_only = False
        self._legacy_plugin_target = False
        source = getattr(getattr(_context, "active_slot", None), "source_snapshot", None)
        self._source_reference = source.source.uri if source is not None else ""
        self._source_format = str(getattr(source, "format_id", ""))
        self._source_name = (
            source.source.display_name or Path(self._source_reference).name if source is not None else "export"
        )
        super().__init__(plan, parent)
        if parent is not None:
            self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowTitle("导出文件")
        self.setAccessibleName("导出文件")
        self.setAccessibleDescription("选择输出格式和保存位置后导出文件")
        self.setMinimumWidth(580)
        self._fields_group.setTitle("导出选项")
        self._source_label = QLabel(self)
        self._source_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._source_label.setWordWrap(True)
        self._source_label.setTextFormat(Qt.TextFormat.PlainText)
        source_name = (
            source.source.display_name or Path(self._source_reference).name if source is not None else "当前文件"
        )
        self._source_label.setText(
            f"导出所选来源：{len(getattr(_context, 'slots', {}))} 个文件"
            if plan.is_batch
            else f"当前文件：{source_name}\n{FORMAT_NAMES.get(self._source_format, self._source_format)}"
        )
        self._preflight_button.hide()
        self._edit_button.hide()
        self._confirm_button.setText("导出")
        self._confirm_button.setAccessibleName("导出")
        self._confirm_button.setEnabled(True)
        ComponentStyle.apply_state(self._confirm_button, SemanticState.PRIMARY)
        footer = self.layout().itemAt(self.layout().count() - 1).layout()
        footer.removeWidget(self._confirm_button)
        buttons = self.findChild(QDialogButtonBox)
        buttons.addButton(self._confirm_button, QDialogButtonBox.ButtonRole.ActionRole)
        self._transfer_summary = QLabel(self)
        self._transfer_summary.setWordWrap(True)
        self._transfer_summary.setTextFormat(Qt.TextFormat.PlainText)
        self._transfer_summary.setAccessibleName("套用匹配统计")
        ComponentStyle.apply_static(self._transfer_summary, ComponentKind.NOTIFICATION)
        ComponentStyle.apply_state(self._transfer_summary, SemanticState.INFO)
        self._transfer_summary.hide()
        self._encoding_label = QLabel(self)
        self._encoding_label.setWordWrap(True)
        self._encoding_label.setTextFormat(Qt.TextFormat.PlainText)
        self._encoding_label.setAccessibleName("本次导出的文本编码")
        self._options_scroll, self._feedback = install_write_layout(self)
        self._sync_encoding_label()

    def bind_write_actions(self, facade, ref, owner):
        self._action_context = (facade, ref, owner)

    def start_retry(self):
        self._retry_only = True
        self.setWindowTitle("重试失败的文件")
        self._source_label.setText(self._plan.scope_summary + "\n" + self._plan.target)
        self._fields_group.hide()
        self._confirm_button.setText("重试失败的文件")
        self._confirm_button.setAccessibleName("重试失败的文件")
        self._confirm()

    def render_plan(self, plan) -> None:
        self._rendering = True
        self._path_buttons = []
        self._path_rows = {}
        self._has_selected_schemes = any(
            field.field_id.startswith(PREFIX) and field.value == "true" for field in plan.editable_fields
        )
        self._overwrite = None
        self._save_original_button = None
        if hasattr(self, "_transfer_summary"):
            self._transfer_summary.hide()
        try:
            super().render_plan(plan)
            if hasattr(self, "_feedback"):
                self._feedback.show_status(False)
            self._confirm_button.setEnabled(True)
            self._legacy_plugin_target = (
                self._native_plugin_destination()
                and self._field_edits.get("target_path") is not None
                and not self._field_edits["plugin_path"].text()
                and bool(self._field_edits["target_path"].text())
            )
            for field_id, editor in tuple(self._field_edits.items()):
                row, _role = self._fields.getWidgetPosition(editor)
                if field_id == "overwrite_confirmed":
                    self._overwrite = editor
                    self._fields.setRowVisible(editor, False)
                    editor.toggled.connect(self._options_changed)
                elif field_id == "output_format":
                    editor.currentIndexChanged.connect(self._output_format_changed)
                elif field_id == "destination_mode":
                    editor.currentIndexChanged.connect(self._destination_changed)
                elif field_id == "pack_bsa":
                    editor.setText("将 STRINGS 打包为 BSA（默认不勾选）")
                    editor.setToolTip("仅打包本次本地化字符串资源；不勾选时生成散装文件。")
                    editor.toggled.connect(self._clear_overwrite)
                    editor.toggled.connect(self._options_changed)
                elif field_id in {"plugin_path", "target_path", "output_directory"}:
                    label = self._fields.labelForField(editor)
                    self._fields.takeRow(row)
                    container = QWidget(self)
                    layout = QHBoxLayout(container)
                    layout.setContentsMargins(0, 0, 0, 0)
                    layout.addWidget(editor, 1)
                    browse = QPushButton("浏览…" if field_id == "plugin_path" else "选择目录…", container)
                    browse.setAccessibleName("选择要套用的插件" if field_id == "plugin_path" else "选择输出目录")
                    ComponentStyle.apply_static(browse, ComponentKind.BUTTON)
                    browse.clicked.connect(
                        self._browse_plugin
                        if field_id == "plugin_path"
                        else self._browse_directory
                        if field_id == "output_directory"
                        else self._browse_output
                    )
                    layout.addWidget(browse)
                    self._path_buttons.append(browse)
                    if field_id == "plugin_path":
                        editor.setPlaceholderText("留空则导出当前文件；选择 ESP / ESM / ESL 套用当前译文")
                        clear = QPushButton("使用当前文件", container)
                        ComponentStyle.apply_static(clear, ComponentKind.BUTTON)
                        clear.clicked.connect(lambda: self._select_plugin(""))
                        layout.addWidget(clear)
                        self._path_buttons.append(clear)
                        editor.textEdited.connect(self._plugin_path_changed)
                    else:
                        if field_id == "output_directory":
                            editor.setPlaceholderText("保留原文件名")
                        else:
                            editor.setPlaceholderText("选择目录后自动填入文件名，也可修改完整路径")
                        if field_id != "output_directory" or plan.is_batch:
                            restore = QPushButton("清空输出位置" if plan.is_batch else "保存回原文件", container)
                            if not plan.is_batch:
                                self._save_original_button = restore
                            ComponentStyle.apply_static(restore, ComponentKind.BUTTON)
                            restore.clicked.connect(self._restore_output)
                            layout.addWidget(restore)
                            self._path_buttons.append(restore)
                        editor.textChanged.connect(self._clear_overwrite)
                    editor.textChanged.connect(self._options_changed)
                    self._fields.insertRow(row, label, container)
                    self._path_rows[field_id] = container
            configure_scheme_fields(self)
        finally:
            self._rendering = False
        self._sync_destination_fields()
        self._sync_encoding_label()

    def _options_changed(self, *_args) -> None:
        if self._rendering or self._execution_running or self._preflight_running:
            return
        self._preflight = None
        self._automatic_export = False
        self._confirm_button.setEnabled(True)
        for editor in self._field_edits.values():
            editor.setEnabled(True)
        self._clear_details()
        self._progress.hide()
        self._feedback.show_status(False)
        self._transfer_summary.hide()
        self._sync_destination_fields()
        self.plan_input_changed.emit()

    def _plugin_path_changed(self, value: str) -> None:
        del value
        self._legacy_plugin_target = False
        self._field_edits["target_path"].clear()
        if self._overwrite is not None:
            self._overwrite.setChecked(False)

    def _output_format_changed(self, *_args) -> None:
        if self._rendering:
            return
        self._legacy_plugin_target = False
        mode = self._field_edits.get("destination_mode")
        if mode is not None:
            mode.setCurrentIndex(mode.findData(DIRECTORY))
        for field in ("target_path", "output_directory"):
            if field in self._field_edits:
                self._field_edits[field].clear()
        plugin = self._field_edits.get("plugin_path")
        if plugin is not None:
            plugin.clear()
        self._clear_overwrite()
        self._options_changed()
        self._sync_encoding_label()

    def _sync_encoding_label(self) -> None:
        if hasattr(self, "_encoding_label"):
            editor = self._field_edits.get("output_format")
            selected = self._source_format if editor is None else editor.currentData()
            summary = self._plan.text_encoding_summary if selected in {"auto", *TEXT_FORMATS} else ""
            self._encoding_label.setText(summary)
            self._encoding_label.setVisible(bool(summary))

    def _destination_changed(self, *_args) -> None:
        self._clear_overwrite()
        self._options_changed()

    def _native_plugin_destination(self) -> bool:
        if "destination_mode" not in self._field_edits:
            return False
        format_editor = self._field_edits.get("output_format")
        selected = format_editor.currentData() if format_editor is not None else self._source_format
        return selected == ("auto" if self._plan.is_batch else "plugin.sse")

    def _directory_destination(self) -> bool:
        plugin = self._field_edits.get("plugin_path")
        return (
            self._native_plugin_destination()
            and not self._legacy_plugin_target
            and not (plugin is not None and plugin.text().strip())
        )

    def _sync_destination_fields(self) -> None:
        multiple = self._has_selected_schemes
        directory_destination = self._directory_destination()
        original = directory_destination and self._field_edits["destination_mode"].currentData() == ORIGINAL
        mode = self._field_edits.get("destination_mode")
        if mode is not None:
            self._fields.setRowVisible(mode, directory_destination and not multiple)
        for field, widget in self._path_rows.items():
            if field == "plugin_path":
                self._fields.setRowVisible(widget, mode is None or self._native_plugin_destination())
            elif field == "output_directory":
                show_directory = self._plan.is_batch or directory_destination
                self._fields.setRowVisible(widget, show_directory and not (original or multiple))
            elif field == "target_path":
                self._fields.setRowVisible(widget, not (directory_destination or multiple))
        self._sync_save_original()

    def edited_values(self) -> tuple[tuple[str, str], ...]:
        fields = super().edited_values()
        directory_destination = self._directory_destination()
        excluded = {"target_path"} if directory_destination else {"destination_mode"}
        if not self._plan.is_batch and not directory_destination:
            excluded.add("output_directory")
        return tuple((key, value) for key, value in fields if key not in excluded)

    def _select_plugin(self, path: str) -> None:
        if self._execution_running or self._preflight_running:
            return
        self._field_edits["plugin_path"].setText(path)
        self._plugin_path_changed(path)
        self._options_changed()

    def _browse_plugin(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "选择要套用当前译文的插件",
            self._field_edits["plugin_path"].text(),
            "游戏插件 (*.esp *.esm *.esl);;所有文件 (*)",
        )
        if path:
            self._select_plugin(path)

    def _browse_output(self) -> None:
        if self._execution_running or self._preflight_running:
            return
        if self._directory_destination():
            self._browse_directory()
            return
        plugin = self._field_edits.get("plugin_path")
        plugin_path = plugin.text().strip() if plugin is not None else ""
        filename = Path(plugin_path or self._source_name)
        format_editor = self._field_edits.get("output_format")
        output_format = format_editor.currentData() if format_editor is not None else self._source_format
        filename = directory_output_filename(filename, output_format)
        current = self._field_edits["target_path"].text().strip()
        reference = current or existing_reference(plugin_path or self._source_reference)
        directory = QFileDialog.getExistingDirectory(
            self,
            "选择输出目录",
            str(Path(reference).parent) if reference else "",
        )
        if directory:
            self._field_edits["target_path"].setText(str(Path(directory) / filename))
            if self._overwrite is not None:
                self._overwrite.setChecked(False)

    def _browse_directory(self) -> None:
        if self._execution_running or self._preflight_running:
            return
        editor = self._field_edits["output_directory"]
        initial = editor.text().strip()
        if not initial and not self._plan.is_batch:
            reference = existing_reference(self._source_reference)
            initial = str(Path(reference).parent) if reference else ""
        path = QFileDialog.getExistingDirectory(
            self, "选择批量输出目录" if self._plan.is_batch else "选择输出目录", initial
        )
        if path:
            editor.setText(path)
            self._clear_overwrite()

    def _restore_output(self) -> None:
        if self._execution_running or self._preflight_running:
            return
        if self._plan.is_batch:
            self._field_edits["output_directory"].clear()
        else:
            reference = self._original_output_path()
            if not reference:
                self._sync_save_original()
                return
            self._field_edits["target_path"].setText(reference)
        self._clear_overwrite()

    def _original_output_path(self) -> str:
        choice = self._field_edits.get("output_format")
        output_format = choice.currentData() if choice is not None else self._source_format
        # Even the two JSON schemas must not overwrite one another as "original".
        if output_format != self._source_format:
            return ""
        plugin = self._field_edits.get("plugin_path")
        reference = plugin.text().strip() if plugin is not None and plugin.text().strip() else self._source_reference
        return existing_reference(reference)

    def _sync_save_original(self) -> None:
        if self._save_original_button is not None:
            available = bool(self._original_output_path())
            self._save_original_button.setEnabled(available)
            self._save_original_button.setToolTip(
                "使用原文件路径；点击导出后确认覆盖，覆盖前自动备份。"
                if available
                else "原文件不可用或输出格式已改变，请另存为。"
            )

    def _clear_overwrite(self, *_args) -> None:
        if self._overwrite is not None:
            self._overwrite.setChecked(False)

    def set_preflight_running(self, running: bool) -> None:
        if running:
            self._transfer_summary.hide()
            for action in self._write_actions:
                action.hide()
                action.deleteLater()
            self._write_actions.clear()
            self._fields_group.setVisible(not self._retry_only)
        super().set_preflight_running(running)
        if not running and self._automatic_export:
            # Worker completion releases the preflight lease. Submitting from
            # render_preflight would race that completion and its cleanup.
            QTimer.singleShot(0, self._finish_automatic_export)

    def render_preflight(self, result) -> None:
        super().render_preflight(result)
        self._transfer_summary.hide()
        if not result.ready:
            messages = tuple(
                dict.fromkeys(
                    item.reason or item.label
                    for item in result.checks
                    if item.status is PreflightCheckStatus.BLOCKED
                    and item.check_id not in {"TRANSFER_MATCH_SUMMARY", "LOCKED_HIDDEN"}
                )
            )
            self._checks.setText("\n".join(messages) or "无法导出，请检查所选文件和输出位置。")
        self._feedback.show_status(not result.ready)
        self._checks_scroll.horizontalScrollBar().setValue(0)
        self._checks_scroll.verticalScrollBar().setValue(0)

    def _sync_controls(self):
        super()._sync_controls()
        if self._execution_running:
            self._automatic_export = False
        self._confirm_button.setEnabled(not self._execution_running and not self._preflight_running)
        self._preflight_button.hide()
        self._edit_button.hide()

    def _confirm(self):
        awaiting_submit = self._automatic_export and self._preflight is not None
        if self._execution_running or self._preflight_running or awaiting_submit:
            return
        if self._preflight is not None and self._preflight.ready:
            # A still-current result may also be supplied by an existing host.
            # Every field edit invalidates it; submit rechecks target revisions.
            super()._confirm()
            return
        self._automatic_export = True
        self._request_preflight()

    def _finish_automatic_export(self):
        if not self._automatic_export or self._execution_running or self._preflight_running:
            return
        self._automatic_export = False
        result = self._preflight
        if result is None:
            return
        approved, self._approved_targets = self._approved_targets, None
        if approved is not None and approved != result.target_fingerprints:
            record_overwrite_stop(result, target_changed=True)
            self.render_preflight_error("目标文件已变化，未导出。请核对输出位置后重新导出并确认替换。")
            return
        if requires_overwrite(result) and self._overwrite is not None and not self._overwrite.isChecked():
            if confirm_overwrite(self, result):
                self._overwrite.setChecked(True)
                self._approved_targets = result.target_fingerprints
                self._confirm()
                return
            record_overwrite_stop(result, target_changed=False)
            self.render_preflight_error("已取消替换，未导出文件。可选择其他输出位置。")
            return
        if self._overwrite is not None:
            with QSignalBlocker(self._overwrite):
                self._overwrite.setChecked(False)
        if result.ready:
            super()._confirm()
        else:
            for editor in self._field_edits.values():
                editor.setEnabled(True)

    def render_preflight_error(self, message):
        self._automatic_export = False
        self._approved_targets = None
        self._clear_overwrite()
        for editor in self._field_edits.values():
            editor.setEnabled(True)
        super().render_preflight_error(message)
        self._sync_controls()

    def _set_status(self, text, status, semantic):
        super()._set_status(text, status, semantic)
        self._checks_scroll.horizontalScrollBar().setValue(0)
        self._feedback.show_status(True)

    def render_execution(self, activity, result) -> None:
        if self._execution_running and activity.is_terminal:
            self._transfer_summary.hide()
            if result is not None and self._action_context is not None:
                self._write_actions = add_write_actions(self.findChild(QDialogButtonBox), result, *self._action_context)
                if self._plan.is_batch or needs_result_view(result):
                    self._confirm_button.hide()
                    self._options_scroll.hide()
                    self._feedback.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                self._details_button.setText("查看原因" if result.diagnostics else "查看详情")
        super().render_execution(activity, result)
