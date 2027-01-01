# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Manage assistant models independently of the translator settings draft."""

from __future__ import annotations

from functools import partial

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.config.llm import MAX_CONCURRENT
from transbridge.config.model_presets import ModelPreset, ModelPresetError, ModelPresetStore, PresetDirectory
from transbridge.infra.llm_request_config import ANTHROPIC_DEFAULT_ENDPOINT, OPENAI_DEFAULT_ENDPOINT
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, configure_dialog
from transbridge.ui.tools.ai_translator.config_presenter import ConnectionTestResult
from transbridge.ui.workers import ApiWorker

from .connection_checks import SettingsConnectionController, llm_operation
from .page_common import password_editor, spin_box


def _check_preset(store, preset, key, revision):
    try:
        config = store.prepare_test(preset, api_key=key, expected_revision=revision)
    except ModelPresetError as exc:
        return ConnectionTestResult("warning", "检查模型设置", str(exc))
    result = llm_operation(config)()
    if result.level == "success":
        return ConnectionTestResult("success", "连接成功", "模型已响应，连接可用。")
    return result


def _perform(operation):
    try:
        return operation()
    except ModelPresetError as exc:
        return exc


def _button(text, parent):
    button = QPushButton(text, parent)
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    return button


def _note(text, parent):
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class ModelPresetDialog(QDialog):
    """Only explicit Save/Delete commits. Closing discards the current form."""

    saved = pyqtSignal(object, object)

    def __init__(self, store: ModelPresetStore, parent=None):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("助手模型预设")
        self.resize(520, 670)
        self._store = store
        self._directory: PresetDirectory | None = None
        self._selected = None
        self._worker = None
        self._writing = False
        self._closed = False
        layout = QVBoxLayout(self)
        self.picker = QComboBox(self)
        self.picker.setAccessibleName("选择要编辑的模型预设")
        self.picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        ComponentStyle.apply_static(self.picker, ComponentKind.INPUT)
        selection = QHBoxLayout()
        selection.addWidget(self.picker, 1)
        self.add_button = _button("新增", self)
        self.add_button.clicked.connect(lambda: self.picker.setCurrentIndex(self.picker.findData("")))
        selection.addWidget(self.add_button)
        layout.addLayout(selection)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.fields = QWidget(self.scroll)
        self.scroll.setWidget(self.fields)
        layout.addWidget(self.scroll, 1)
        self._build_fields()
        self.status = _note("", self)
        self.status.setAccessibleName("预设保存状态")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.delete_button = _button("删除", self)
        self.test_button = _button("测试连接", self)
        self.save_button = _button("保存预设", self)
        self.close_button = _button("关闭", self)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        actions.addWidget(self.test_button)
        actions.addWidget(self.save_button)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        self.test_status = _note("", self)
        layout.insertWidget(2, self.test_status)
        self.check = SettingsConnectionController(
            self.test_button,
            self.test_status,
            self._prepare_test,
            idle_text="测试连接",
            watched_inputs=(self.picker, *self._inputs()),
        )
        self.test_status.hide()
        self.test_button.clicked.connect(self.test_status.show)
        self.close_button.clicked.connect(self.reject)
        self.save_button.clicked.connect(self._save)
        self.delete_button.clicked.connect(self._delete)
        self.picker.currentIndexChanged.connect(self._select)
        self._run(self._store.load, writing=False)

    def _build_fields(self):
        form = QFormLayout(self.fields)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        def editor(label):
            widget = QLineEdit(self.fields)
            ComponentStyle.apply_static(widget, ComponentKind.INPUT)
            form.addRow(label, widget)
            return widget

        self.name_edit = editor("公开名称")
        self.name_edit.setMaxLength(80)
        self.purpose_edit = editor("公开用途")
        self.purpose_edit.setMaxLength(400)
        self.purpose_edit.setPlaceholderText("选填，例如适合语气与上下文")
        self.provider_combo = QComboBox(self.fields)
        self.provider_combo.addItem("OpenAI 兼容", "openai_compatible")
        self.provider_combo.addItem("Anthropic", "anthropic")
        ComponentStyle.apply_static(self.provider_combo, ComponentKind.INPUT)
        form.addRow("服务商", self.provider_combo)
        self.base_url_edit = editor("服务地址")
        self.account_edit = editor("账户名称")
        self.account_edit.setPlaceholderText("为此服务账户取一个本地名称")
        self.key_edit = password_editor(False, parent=self.fields)
        form.addRow("API 密钥", self.key_edit)
        self.model_edit = editor("模型名称")
        self.concurrent = spin_box(1, MAX_CONCURRENT, 1, self.fields)
        form.addRow("账户最大并发", self.concurrent)
        form.addRow(_note("同一服务地址和账户下的模型共用密钥和并发上限，修改会一起生效。", self.fields))
        self.context_window = spin_box(0, 4_000_000, 0, self.fields)
        self.output = spin_box(0, 1_000_000, 0, self.fields)
        for label, spin in (("上下文窗口", self.context_window), ("输出上限", self.output)):
            spin.setSpecialValueText("自动")
            form.addRow(label, spin)
        self.enabled = QCheckBox("启用预设", self.fields)
        self.default = QCheckBox("设为新会话默认模型", self.fields)
        self.allow_subtasks = QCheckBox("允许助手分配给子任务", self.fields)
        form.addRow(self.enabled)
        form.addRow(self.default)
        form.addRow(self.allow_subtasks)
        form.addRow(_note("允许分配后，助手可以将相关词条发送给这个服务。", self.fields))
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        for widget in (self.base_url_edit, self.account_edit):
            widget.textChanged.connect(self._account_changed)

    def _inputs(self):
        return (
            self.name_edit,
            self.purpose_edit,
            self.provider_combo,
            self.base_url_edit,
            self.account_edit,
            self.key_edit,
            self.model_edit,
            self.concurrent,
            self.context_window,
            self.output,
            self.enabled,
            self.default,
            self.allow_subtasks,
        )

    def _provider_changed(self):
        self.base_url_edit.setText(
            ANTHROPIC_DEFAULT_ENDPOINT if self.provider_combo.currentData() == "anthropic" else OPENAI_DEFAULT_ENDPOINT
        )
        self._account_changed()

    def _account_changed(self):
        self.key_edit.clear()
        self.key_edit.setPlaceholderText("请输入此账户的密钥")
        if self._directory is None:
            return
        account = self._directory.find_account(
            self.provider_combo.currentData(), self.base_url_edit.text(), self.account_edit.text()
        )
        if account:
            self.key_edit.setPlaceholderText("留空沿用此账户的密钥")
            self.concurrent.setValue(account.max_concurrent)

    def _select(self):
        directory = self._directory
        preset_id = self.picker.currentData()
        preset = (
            directory.get(preset_id)
            if preset_id
            else ModelPreset(name="", model="", account="", base_url=OPENAI_DEFAULT_ENDPOINT)
        )
        blockers = [QSignalBlocker(w) for w in self._inputs()]
        self.name_edit.setText(preset.name)
        self.purpose_edit.setText(preset.purpose)
        self.provider_combo.setCurrentIndex(self.provider_combo.findData(preset.provider))
        self.base_url_edit.setText(preset.base_url)
        self.account_edit.setText(preset.account)
        self._account_changed()
        self.model_edit.setText(preset.model)
        self.concurrent.setValue(preset.max_concurrent)
        self.output.setValue(preset.max_output_tokens)
        self.context_window.setValue(preset.assistant_context_window)
        self.enabled.setChecked(preset.enabled)
        self.default.setChecked(directory.default_id == preset_id if preset_id else not directory.presets)
        self.allow_subtasks.setChecked(preset.allow_subtasks)
        del blockers
        self.delete_button.setEnabled(bool(preset_id))
        self.add_button.setEnabled(bool(preset_id))
        if not self.check.is_running:
            self.test_status.hide()
        self._status("保存后立即生效，切换或关闭会放弃未保存的编辑。")
        self.scroll.verticalScrollBar().setValue(0)

    def _draft(self):
        return ModelPreset(
            preset_id=self.picker.currentData(),
            name=self.name_edit.text(),
            purpose=self.purpose_edit.text(),
            provider=self.provider_combo.currentData(),
            base_url=self.base_url_edit.text(),
            account=self.account_edit.text(),
            model=self.model_edit.text(),
            assistant_context_window=self.context_window.value(),
            max_output_tokens=self.output.value(),
            max_concurrent=self.concurrent.value(),
            enabled=self.enabled.isChecked(),
            allow_subtasks=self.allow_subtasks.isChecked(),
        )

    def _prepare_test(self):
        return partial(_check_preset, self._store, self._draft(), self.key_edit.text(), self._directory.revision)

    def _save(self):
        operation = partial(
            self._store.save,
            self._draft(),
            api_key=self.key_edit.text(),
            default=self.default.isChecked(),
            expected_revision=self._directory.revision,
        )
        self._run(operation, writing=True)

    def _delete(self):
        preset_id = self.picker.currentData()
        message = "删除所选预设？已绑定此预设的任务将无法继续发送。"
        if preset_id == self._directory.default_id:
            message += "这也会清空默认模型。"
        reply = QMessageBox.question(self, "删除模型预设", message, defaultButton=QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        operation = partial(
            self._store.delete, preset_id, expected_revision=self._directory.revision, replacement_id=""
        )
        self._run(operation, writing=True)

    def _run(self, operation, *, writing):
        if self._worker is not None:
            return
        self._writing = writing
        self._status("正在保存…" if writing else "正在读取预设…")
        self._set_busy(True)
        self._worker = ApiWorker(_perform, operation, route_http_errors=False, report_api_status=False)
        self._worker.result.connect(self._result)
        self._worker.error.connect(self._error)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _set_busy(self, busy):
        ready = not busy and self._directory is not None
        for widget in (self.picker, self.fields, self.save_button):
            widget.setEnabled(ready)
        self.delete_button.setEnabled(ready and bool(self.picker.currentData()))
        self.add_button.setEnabled(ready and bool(self.picker.currentData()))
        self.test_button.setEnabled(ready and not self.check.is_running)
        self.close_button.setEnabled(not self._writing)

    def _result(self, result):
        if self._closed:
            return
        self._worker = None
        if isinstance(result, ModelPresetError):
            self._error(str(result), known=True)
            return
        if self._writing:
            previous = self._directory.revision
            self.saved.emit(previous, previous + 1)
            self._selected = result.preset_id if result else ""
            self._directory = None
            with QSignalBlocker(self.key_edit):
                self.key_edit.clear()
            self._run(self._store.load, writing=False)
            return
        self._directory = result
        with QSignalBlocker(self.picker):
            self.picker.clear()
            for preset in result.presets:
                status = " · 默认" if result.default_id == preset.preset_id else ""
                if not preset.enabled:
                    status += " · 已停用"
                self.picker.addItem(f"{preset.name}{status} · {preset.model}", preset.preset_id)
            self.picker.addItem("＋ 新增预设", "")
            if self._selected is not None:
                self.picker.setCurrentIndex(max(0, self.picker.findData(self._selected)))
        self._set_busy(False)
        self._select()
        if self._selected is not None:
            self._status("预设已保存。" if self._selected else "预设已删除。")
        else:
            self.picker.setFocus()

    def _status(self, message, *, error=False):
        self.status.setText(message)
        self.status.setAccessibleDescription(message)
        ComponentStyle.apply_state(self.status, SemanticState.ERROR if error else SemanticState.INFO)

    def _error(self, message, *, known=False):
        if self._closed:
            return
        self._worker = None
        self._writing = False
        self._set_busy(False)
        self._status(message if known else "无法完成预设操作，请检查设置后重试。", error=True)

    def done(self, result):
        if self._writing:
            return
        self._closed = True
        self.check.close()
        self.key_edit.clear()
        super().done(result)
