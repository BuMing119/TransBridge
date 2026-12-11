# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Source-selection form for the first Workbench step."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import make_separator
from transbridge.ui.projection_types import CollectionSlot


@dataclass(frozen=True, slots=True)
class SourceInputCallbacks:
    select_slot: Callable[[int], None]
    new_slot: Callable[[], None]
    import_json: Callable[[], None]
    remove_slot: Callable[[], None]
    apply_migration: Callable[[], None]
    start_parse: Callable[[], None]


class SourceInputView(QWidget):
    """Own source form widgets and file-picker interactions."""

    def __init__(self, callbacks: SourceInputCallbacks, parent=None) -> None:
        super().__init__(parent)
        self._callbacks = callbacks
        self._build()

    def set_locked(self, locked: bool):
        """已加载集合时锁定所有输入控件；新建模式时解锁。"""
        enabled = not locked
        self.esp_radio.setEnabled(enabled)
        self.eet_only_radio.setEnabled(enabled)
        self.esp_browse_button.setEnabled(enabled)
        self.eet_browse_button.setEnabled(enabled)
        self.eet_clear_button.setEnabled(enabled)
        self.xt_browse_button.setEnabled(enabled)
        self.xt_clear_button.setEnabled(enabled)
        self.translated_plugin_browse_button.setEnabled(enabled)
        self.translated_plugin_clear_button.setEnabled(enabled)
        self.sst_browse_button.setEnabled(enabled)
        self.sst_clear_button.setEnabled(enabled)
        self.strings_browse_button.setEnabled(enabled)
        self.strings_clear_button.setEnabled(enabled)
        self.strings_language.setEnabled(enabled)
        self.parse_button.setVisible(enabled)
        self.apply_migration_button.setVisible(not enabled)

    def set_migration_availability(self, slot: CollectionSlot | None):
        """根据当前slot状态更新迁移源按钮的可用性（每种迁移源只能配置一次）。"""
        if slot is None:
            return

        # ESP 路径永远锁定
        self.esp_browse_button.setEnabled(False)

        # EET: 如果已有eet_path则禁用
        eet_enabled = slot.eet_path is None
        self.eet_browse_button.setEnabled(eet_enabled)
        self.eet_clear_button.setEnabled(False)  # 已加载集合不允许清除

        # XT: 如果已有xt_path则禁用
        xt_enabled = slot.xt_path is None
        self.xt_browse_button.setEnabled(xt_enabled)
        self.xt_clear_button.setEnabled(False)

        # SST: 如果已有sst_path则禁用
        sst_enabled = getattr(slot, "sst_path", None) is None
        self.sst_browse_button.setEnabled(sst_enabled)
        self.sst_clear_button.setEnabled(False)

        # Strings: 如果已有strings_path则禁用
        strings_enabled = slot.strings_path is None
        self.strings_browse_button.setEnabled(strings_enabled)
        self.strings_clear_button.setEnabled(False)
        self.strings_language.setEnabled(strings_enabled)

        # 检查是否有可配置的迁移源
        has_available = eet_enabled or xt_enabled or sst_enabled or strings_enabled
        self.apply_migration_button.setEnabled(has_available)

    def _source_mode_changed(self):
        esp_mode = self.esp_radio.isChecked()
        # EET 模式：仅隐藏 ESP 插件行；XT/已翻译插件仍可作为译文更新源
        self.esp_row_widget.setVisible(esp_mode)
        # EET 行：ESP 模式为可选（有清除按钮），EET 模式为必填（隐藏清除按钮）
        self.eet_clear_button.setVisible(esp_mode)
        if esp_mode:
            self.eet_input.setPlaceholderText("可选，导入 ESP-ESM Translator 已有译文")
            self.parse_button.setText("▶ 解析插件")
        else:
            self.eet_input.setPlaceholderText("选择 ESP-ESM Translator 文件…")
            self.parse_button.setText("▶ 解析来源文件")

    def _build(self) -> None:
        box = QGroupBox("步骤1：源文件选择")
        outer = QVBoxLayout(self)
        outer.addWidget(box)
        outer.setContentsMargins(0, 0, 0, 0)
        layout = QVBoxLayout(box)
        layout.setSpacing(6)

        slot_row = QHBoxLayout()
        slot_row.addWidget(QLabel("当前集合："))
        self.slot_combo = QComboBox()
        self.slot_combo.setMinimumWidth(180)
        self.slot_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.slot_combo.currentIndexChanged.connect(self._callbacks.select_slot)
        slot_row.addWidget(self.slot_combo, stretch=1)
        self.new_button = self._button("＋ 新建", 64, self._callbacks.new_slot)
        slot_row.addWidget(self.new_button)
        self.import_json_button = self._button("导入 JSON", 80, self._callbacks.import_json)
        slot_row.addWidget(self.import_json_button)
        self.remove_button = self._button("✕ 移除", 64, self._callbacks.remove_slot)
        self.remove_button.setEnabled(False)
        slot_row.addWidget(self.remove_button)
        layout.addLayout(slot_row)

        layout.addWidget(make_separator(box))

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("解析来源："))
        self.source_group = QButtonGroup(self)
        self.esp_radio = QRadioButton("ESP 插件（标准）")
        self.eet_only_radio = QRadioButton("ESP-ESM Translator")
        self.eet_only_radio.setToolTip(
            "按内容识别两种独立格式：ESP-ESM Translator XML (.xml) 和 ESP-ESM Translator EET (.eet)。"
        )
        self.esp_radio.setChecked(True)
        self.source_group.addButton(self.esp_radio, 0)
        self.source_group.addButton(self.eet_only_radio, 1)
        source_row.addWidget(self.esp_radio)
        source_row.addWidget(self.eet_only_radio)
        source_row.addStretch()
        layout.addLayout(source_row)
        self.esp_radio.toggled.connect(self._source_mode_changed)

        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.esp_row_widget, self.esp_input, self.esp_browse_button, _ = self._file_row(
            "选择 .esp / .esm / .esl 文件…", self.browse_esp, clear=False
        )
        self.form.addRow("插件文件 *", self.esp_row_widget)
        self.eet_row_widget, self.eet_input, self.eet_browse_button, self.eet_clear_button = self._file_row(
            "可选，导入 ESP-ESM Translator 已有译文", self.browse_eet
        )
        self.form.addRow("ESP-ESM Translator 文件", self.eet_row_widget)
        self.xt_row_widget, self.xt_input, self.xt_browse_button, self.xt_clear_button = self._file_row(
            "可选，导入 xTranslator XML 已有译文", self.browse_xt
        )
        self.form.addRow("xTranslator XML", self.xt_row_widget)
        (
            self.translated_plugin_row_widget,
            self.translated_plugin_input,
            self.translated_plugin_browse_button,
            self.translated_plugin_clear_button,
        ) = self._file_row("可选，从已汉化插件提取译文", self.browse_translated_plugin)
        self.form.addRow("已翻译插件", self.translated_plugin_row_widget)
        self.sst_row_widget, self.sst_input, self.sst_browse_button, self.sst_clear_button = self._file_row(
            "可选，从 xTranslator SST 导入译文", self.browse_sst
        )
        self.form.addRow("xTranslator SST", self.sst_row_widget)

        self.strings_row_widget = QWidget()
        strings_row = QHBoxLayout(self.strings_row_widget)
        strings_row.setContentsMargins(0, 0, 0, 0)
        self.strings_input = self._read_only_input("可选，从 Strings 文件导入翻译（本地化插件）")
        self.strings_browse_button = self._button("浏览", 60, self.browse_strings_dir)
        self.strings_clear_button = self._clear_button(self.strings_input)
        strings_row.addWidget(self.strings_input)
        strings_row.addWidget(self.strings_browse_button)
        strings_row.addWidget(self.strings_clear_button)
        self.strings_language = QComboBox()
        self.strings_language.addItems([
            "chinese",
            "english",
            "german",
            "french",
            "spanish",
            "italian",
            "japanese",
            "polish",
            "russian",
        ])
        self.strings_language.setFixedWidth(100)
        strings_row.addWidget(self.strings_language)
        self.strings_apply_all = QCheckBox("全部")
        self.strings_apply_all.setToolTip("勾选后将Strings路径应用到所有已加载集合")
        strings_row.addWidget(self.strings_apply_all)
        self.form.addRow("Strings 目录", self.strings_row_widget)

        layout.addLayout(self.form)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

        action_row = QHBoxLayout()
        action_row.addStretch()
        self.apply_migration_button = QPushButton("应用迁移源")
        self.apply_migration_button.setFixedHeight(32)
        self.apply_migration_button.setVisible(False)
        self.apply_migration_button.clicked.connect(self._callbacks.apply_migration)
        action_row.addWidget(self.apply_migration_button)
        self.parse_button = QPushButton("▶ 解析插件")
        self.parse_button.setFixedHeight(32)
        self.parse_button.clicked.connect(self._callbacks.start_parse)
        action_row.addWidget(self.parse_button)
        layout.addLayout(action_row)

    @staticmethod
    def _button(text: str, width: int, callback: Callable[[], None]) -> QPushButton:
        button = QPushButton(text)
        button.setFixedWidth(width)
        button.clicked.connect(callback)
        return button

    @staticmethod
    def _read_only_input(placeholder: str) -> QLineEdit:
        field = QLineEdit()
        field.setPlaceholderText(placeholder)
        field.setReadOnly(True)
        return field

    @staticmethod
    def _clear_button(field: QLineEdit) -> QPushButton:
        button = QPushButton("✕")
        button.setFixedWidth(28)
        button.setToolTip("清除")
        button.clicked.connect(field.clear)
        return button

    def _file_row(
        self,
        placeholder: str,
        browse: Callable[[], None],
        *,
        clear: bool = True,
    ) -> tuple[QWidget, QLineEdit, QPushButton, QPushButton | None]:
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        field = self._read_only_input(placeholder)
        browse_button = self._button("浏览", 60, browse)
        clear_button = self._clear_button(field) if clear else None
        row.addWidget(field)
        row.addWidget(browse_button)
        if clear_button is not None:
            row.addWidget(clear_button)
        return widget, field, browse_button, clear_button

    def browse_esp(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择插件文件（可多选）",
            "",
            "ESP/ESM/ESL 文件 (*.esp *.esm *.esl);;所有文件 (*)",
        )
        if not paths:
            return
        self.esp_paths = paths
        self.esp_input.setText(paths[0] if len(paths) == 1 else f"已选择 {len(paths)} 个文件")
        self.esp_input.setToolTip("\n".join(paths))

    def browse_eet(self) -> None:
        self._browse_file(
            self.eet_input,
            "选择 ESP-ESM Translator 文件",
            "ESP-ESM Translator EET (*.eet);;ESP-ESM Translator XML (*.xml);;所有文件 (*)",
        )

    def browse_xt(self) -> None:
        self._browse_file(self.xt_input, "选择 xTranslator XML 文件", "xTranslator XML (*.xml);;所有文件 (*)")

    def browse_translated_plugin(self) -> None:
        self._browse_file(
            self.translated_plugin_input,
            "选择已翻译插件文件",
            "ESP/ESM/ESL 文件 (*.esp *.esm *.esl);;所有文件 (*)",
        )

    def browse_sst(self) -> None:
        self._browse_file(self.sst_input, "选择 xTranslator SST 文件", "xTranslator SST (*.sst);;所有文件 (*)")

    def _browse_file(self, field: QLineEdit, title: str, file_filter: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, title, "", file_filter)
        if path:
            field.setText(path)

    def browse_strings_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择 Strings 目录", "")
        if directory:
            self.strings_input.setText(directory)
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 Strings 文件",
            "",
            "Strings 文件 (*.strings *.dlstrings *.ilstrings);;所有文件 (*)",
        )
        if path:
            self.strings_input.setText(str(Path(path).parent))
