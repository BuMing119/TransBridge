# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File selection and optional update and packaging choices for FOMOD translation."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.fileops import DEFAULT_PRESET, PRESETS
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ThemedCard, make_separator
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox

from .archive_drop import ArchiveDrop
from .archive_path import ArchivePath
from .archive_section import ArchiveSection, UpdateSection

_PRESET_LABELS = {
    "常规 mod": "插件和安装界面",
    "含脚本 mod": "插件、安装界面和脚本",
    "仅插件（最小）": "仅插件",
}


class ArchiveScroll(QScrollArea):
    """Stack the settings under the drop area when the two columns no longer fit."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("选择 MOD 和翻译设置")
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(16)
        self._opened = None

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        width = self.viewport().width()
        horizontal = width >= max(620, self.fontMetrics().horizontalAdvance("汉") * 38)
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if horizontal else QBoxLayout.Direction.TopToBottom)

    def reveal(self, fields):
        if fields.isVisible():
            self._opened = fields
            QTimer.singleShot(0, self._reveal_opened)

    def _reveal_opened(self):
        if self._opened is not None and self._opened.isVisible():
            self.ensureWidgetVisible(self._opened, 0, 6)
        self._opened = None


def _path_row(label: str, placeholder: str, pick):
    row = QHBoxLayout()
    row.setSpacing(8)
    editor = ArchivePath(label)
    editor.setPlaceholderText(placeholder)
    button = QPushButton("选择…")
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    button.setAccessibleName(f"选择{label}")
    button.clicked.connect(pick)
    row.addWidget(editor, 1)
    row.addWidget(button)
    return row, editor


def _heading(text: str, field):
    title = QLabel(text)
    title.setObjectName("startCreationTitle")
    title.setBuddy(field)
    return title


def _switch(fields, label: str, *, checked=False):
    row = QHBoxLayout()
    button = QPushButton("已关闭")
    button.setAccessibleName(label)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setCheckable(True)
    button.toggled.connect(lambda on: button.setText("已开启" if on else "已关闭"))
    button.setChecked(checked)
    ComponentStyle.apply_static(button, ComponentKind.BADGE)
    title = QLabel(label)
    title.setBuddy(button)
    row.addWidget(title)
    row.addStretch()
    row.addWidget(button)
    fields.addLayout(row)
    return button


def _settings(panel, profiles):
    card = ThemedCard()
    fields = QVBoxLayout(card)
    fields.setContentsMargins(18, 12, 18, 12)
    fields.setSpacing(8)
    panel._lang_combo = ElidedComboBox()
    panel._lang_combo.setAccessibleName("翻译为")
    for profile in profiles:
        panel._lang_combo.addItem(profile.display_name, profile.locale)
    panel._lang_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    panel._lang_combo.setMinimumContentsLength(8)
    language = QHBoxLayout()
    language.addWidget(_heading("翻译为", panel._lang_combo))
    language.addSpacing(8)
    language.addWidget(panel._lang_combo, 1)
    fields.addLayout(language)
    panel._ai_check = _switch(fields, "AI 翻译", checked=True)
    panel._ai_check.setToolTip("先用已有译文和词典。关闭 AI 后，没翻译的部分保留原文。")
    panel._review_check = _switch(fields, "打包前检查译文")
    fields.addWidget(make_separator())
    panel._fmt_combo = ElidedComboBox()
    panel._fmt_combo.addItem("ZIP", "zip")
    panel._fmt_combo.addItem("7z", "7z")
    panel._fmt_combo.setAccessibleName("压缩格式")
    panel._fmt_combo.setMinimumContentsLength(5)
    destination, panel._out_edit = _path_row("保存位置", "保存在原文件旁边", panel._pick_out)
    save = QHBoxLayout()
    save.addWidget(_heading("保存为", panel._out_edit))
    save.addStretch()
    save.addWidget(panel._fmt_combo)
    fields.addLayout(save)
    fields.addLayout(destination)
    return card


def _optional_form(name: str):
    body = ThemedCard()
    body.setAccessibleName(name)
    form = QFormLayout(body)
    form.setContentsMargins(16, 8, 16, 8)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(6)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    body.hide()
    return body, form


def _update_fields(panel, layout):
    panel._update_toggle = UpdateSection(panel._form_body)
    layout.addWidget(panel._update_toggle)
    panel._update_body, form = _optional_form("更新已有汉化")
    previous, panel._old_edit = _path_row("以前的汉化包", "沿用已有译文", panel._pick_old)
    form.addRow("以前的汉化包", previous)
    original, panel._original_edit = _path_row("以前的原版 MOD", "可选，与汉化包同一版", panel._pick_original)
    form.addRow("以前的原版 MOD", original)
    panel._history_btn = QPushButton("从翻译记录中选择…", panel._update_body)
    panel._history_btn.setAutoDefault(False)
    panel._history_btn.setProperty("tbStartBrowse", True)
    panel._history_btn.clicked.connect(panel._choose_history)
    if getattr(panel._ctx, "task_store", None) is not None:
        form.addRow("", panel._history_btn)
    else:
        panel._history_btn.hide()
    panel._update_toggle.toggled.connect(panel._update_body.setVisible)
    layout.addWidget(panel._update_body)


def _packaging_fields(panel, layout):
    panel._advanced_toggle = ArchiveSection("选择打包内容", "package", panel._form_body)
    panel._filter_summary = panel._advanced_toggle.summary
    panel._filter_summary.setAccessibleName("打包内容")
    layout.addWidget(panel._advanced_toggle)
    panel._advanced_body, form = _optional_form("选择打包内容")
    panel._preset_combo = ElidedComboBox()
    for key in PRESETS:
        panel._preset_combo.addItem(_PRESET_LABELS.get(key, key), key)
    panel._preset_combo.setCurrentIndex(panel._preset_combo.findData(DEFAULT_PRESET))
    form.addRow("打包内容", panel._preset_combo)
    panel._keep_ext_edit = QLineEdit()
    panel._keep_ext_edit.setPlaceholderText("例如 .dds, .wav")
    panel._keep_ext_edit.setClearButtonEnabled(True)
    form.addRow("也打包这些文件", panel._keep_ext_edit)
    panel._strip_ext_edit = QLineEdit()
    panel._strip_ext_edit.setPlaceholderText("例如 .tmp")
    panel._strip_ext_edit.setClearButtonEnabled(True)
    panel._strip_ext_edit.setToolTip("两栏都填了的文件类型不会打包。")
    form.addRow("不打包这些文件", panel._strip_ext_edit)
    layout.addWidget(panel._advanced_body)


def build_archive_form(panel, profiles) -> QScrollArea:
    scroll = ArchiveScroll(panel)
    panel._form_body = QWidget(scroll)
    body = QVBoxLayout(panel._form_body)
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(8)
    panel._archive_drop = ArchiveDrop(panel._form_body)
    panel._archive_drop.clicked.connect(panel._pick_new)
    panel._new_edit = panel._archive_drop.path
    panel._path_toggle = panel._archive_drop.path_toggle
    scroll.columns.addWidget(panel._archive_drop, 5)
    scroll.columns.addWidget(_settings(panel, profiles), 4)
    body.addLayout(scroll.columns, 7)
    _update_fields(panel, body)
    _packaging_fields(panel, body)
    body.addStretch(1)
    scroll.setWidget(panel._form_body)
    panel._update_toggle.clicked.connect(lambda: scroll.reveal(panel._update_body))
    panel._advanced_toggle.clicked.connect(lambda: scroll.reveal(panel._advanced_body))
    for editor in (
        panel._lang_combo,
        panel._fmt_combo,
        panel._preset_combo,
        panel._keep_ext_edit,
        panel._strip_ext_edit,
    ):
        ComponentStyle.apply_static(editor, ComponentKind.INPUT)
    return scroll
