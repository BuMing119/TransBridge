# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench-aligned navigation and edit panels for ParaTranz StringDetailDialog."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from transbridge.converter.translation_entry import (
    STAGE_CHECKED,
    STAGE_LOCKED,
    STAGE_QUESTIONABLE,
    STAGE_REVIEWED,
    STAGE_TRANSLATED,
)
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.status_feedback import StatusLabel, open_text_details

from ._strings_common import _STAGE_LABELS
from ._ui_primitives import make_paratranz_button, style_paratranz_button, style_paratranz_input
from .string_navigation import NavItemDelegate


def apply_detail_stage_badge(badge: QLabel, stage: int | None) -> None:
    """Update the Workbench-style semantic stage pill in StringDetailDialog."""

    if stage is None:
        badge.setText("")
        badge.hide()
        return
    badge.setText(_STAGE_LABELS.get(stage, str(stage)))
    state = {
        STAGE_REVIEWED: SemanticState.SUCCESS,
        STAGE_TRANSLATED: SemanticState.INFO,
        STAGE_CHECKED: SemanticState.INFO,
        STAGE_QUESTIONABLE: SemanticState.WARNING,
        STAGE_LOCKED: SemanticState.ERROR,
    }.get(stage, SemanticState.DEFAULT)
    ComponentStyle.apply_state(badge, state)
    badge.show()


def _muted_label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setProperty("tbParaTranzMuted", True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _build_filter_panel(dialog) -> QFrame:
    panel = QFrame(dialog)
    panel.setProperty("tbParaTranzCard", True)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(8, 6, 8, 6)
    layout.setSpacing(4)

    layout.addWidget(_muted_label("翻译状态", panel))
    dialog._stage_checks = {}
    stages = [
        (0, "未翻译"),
        (1, "已翻译"),
        (2, "有疑问"),
        (3, "已检查"),
        (5, "已审核"),
        (9, "已锁定"),
        (-1, "已隐藏"),
    ]
    stage_grid = QGridLayout()
    stage_grid.setSpacing(4)
    for i, (val, name) in enumerate(stages):
        cb = QCheckBox(name, panel)
        cb.setToolTip(name)
        cb.stateChanged.connect(lambda _: dialog._on_filter_changed())
        dialog._stage_checks[val] = cb
        stage_grid.addWidget(cb, i // 2, i % 2)
    layout.addLayout(stage_grid)

    layout.addSpacing(4)

    layout.addWidget(_muted_label("修改者", panel))
    dialog._modifier_group = QButtonGroup(panel)
    dialog._modifier_group.setExclusive(True)
    mod_row = QVBoxLayout()
    mod_row.setSpacing(2)
    for id_, label in [(0, "全部"), (1, "最后由我修改"), (2, "最后由他人修改")]:
        rb = QRadioButton(label, panel)
        rb.setToolTip(label)
        dialog._modifier_group.addButton(rb, id_)
        if id_ == 0:
            rb.setChecked(True)
        mod_row.addWidget(rb)
    dialog._modifier_group.buttonClicked.connect(lambda _: dialog._apply_nav_filter())
    layout.addLayout(mod_row)

    clear_btn = make_paratranz_button("清除筛选", dialog._clear_filter)
    layout.addWidget(clear_btn)
    return panel


def build_nav_panel(dialog) -> QWidget:
    """Build the left collapsible filter panel, stage-tinted nav list, and pager."""

    nav_widget = QWidget(dialog)
    nav_widget.setMinimumWidth(190)
    nav_layout = QVBoxLayout(nav_widget)
    nav_layout.setContentsMargins(0, 0, 6, 0)
    nav_layout.setSpacing(6)

    dialog._filter_toggle = QPushButton("展开筛选", nav_widget)
    style_paratranz_button(dialog._filter_toggle)
    dialog._filter_toggle.setCheckable(True)
    dialog._filter_toggle.toggled.connect(dialog._on_filter_toggle)
    nav_layout.addWidget(dialog._filter_toggle)

    dialog._filter_panel = _build_filter_panel(dialog)
    dialog._filter_panel.setVisible(False)
    nav_layout.addWidget(dialog._filter_panel)

    dialog._nav_list = QListWidget(nav_widget)
    dialog._nav_list.setProperty("tbParaTranzNavList", True)
    dialog._nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    dialog._nav_delegate = NavItemDelegate(dialog._nav_list, domain_brushes=dialog._domain_brushes)
    dialog._nav_list.setItemDelegate(dialog._nav_delegate)
    dialog._nav_list.setAccessibleName("词条导航")
    ComponentStyle.apply_static(dialog._nav_list, ComponentKind.TABLE)
    dialog._nav_list.currentRowChanged.connect(dialog._on_nav_row_changed)
    nav_layout.addWidget(dialog._nav_list, stretch=1)

    dialog._page_lbl = _muted_label("", nav_widget)
    dialog._page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    dialog._page_lbl.setWordWrap(True)
    nav_layout.addWidget(dialog._page_lbl)

    page_row = QHBoxLayout()
    page_row.setSpacing(6)
    dialog._prev_page_btn = make_paratranz_button("上一页", dialog._load_prev_page)
    dialog._next_page_btn = make_paratranz_button("下一页", dialog._load_next_page)
    page_row.addWidget(dialog._prev_page_btn, 1)
    page_row.addWidget(dialog._next_page_btn, 1)
    nav_layout.addLayout(page_row)
    return nav_widget


def build_edit_panel(dialog) -> QWidget:
    """Build the Workbench-aligned right context header, split editor, and action footer."""

    right = QWidget(dialog)
    right.setMinimumWidth(360)
    right_layout = QVBoxLayout(right)
    right_layout.setContentsMargins(6, 0, 0, 0)
    right_layout.setSpacing(8)

    header_card = QFrame(right)
    header_card.setProperty("tbParaTranzCard", True)
    header_layout = QVBoxLayout(header_card)
    header_layout.setContentsMargins(12, 8, 12, 8)
    header_layout.setSpacing(4)

    top_row = QHBoxLayout()
    top_row.setSpacing(8)
    dialog._det_key = StatusLabel(parent=header_card)
    dialog._det_key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if (size := dialog._det_key.font().pointSizeF()) > 0:
        mono.setPointSizeF(size)
    dialog._det_key.setFont(mono)
    top_row.addWidget(dialog._det_key, 1)

    dialog._stage_badge = QLabel("", header_card)
    dialog._stage_badge.setTextFormat(Qt.TextFormat.PlainText)
    dialog._stage_badge.setProperty("tbStageBadge", "true")
    dialog._stage_badge.hide()
    top_row.addWidget(dialog._stage_badge)

    dialog._copy_key_btn = make_paratranz_button("复制 Key", dialog._copy_key, enabled=False)
    top_row.addWidget(dialog._copy_key_btn)

    def show_metadata():
        message = f"Key\n{dialog._det_key.message}\n\n上下文\n{dialog._det_ctx.message}"
        open_text_details(dialog, "词条 Key 和上下文", message)

    metadata = make_paratranz_button("详情…", show_metadata)
    metadata.setAccessibleName("查看完整词条 Key 和上下文")
    top_row.addWidget(metadata)
    header_layout.addLayout(top_row)

    ctx_row = QHBoxLayout()
    ctx_row.setSpacing(6)
    ctx_row.addWidget(_muted_label("上下文:", header_card))
    dialog._det_ctx = StatusLabel("—", header_card)
    dialog._det_ctx.setProperty("tbParaTranzMuted", True)
    dialog._det_ctx.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    ctx_row.addWidget(dialog._det_ctx, 1)
    header_layout.addLayout(ctx_row)
    right_layout.addWidget(header_card)

    splitter = QSplitter(Qt.Orientation.Vertical, right)
    splitter.setProperty("tbParaTranzSplitter", True)
    splitter.setHandleWidth(5)
    splitter.setChildrenCollapsible(False)

    orig_pane = QWidget(splitter)
    orig_layout = QVBoxLayout(orig_pane)
    orig_layout.setContentsMargins(0, 0, 0, 4)
    orig_layout.setSpacing(4)
    orig_bar = QHBoxLayout()
    orig_bar.setSpacing(6)
    orig_bar.addWidget(_muted_label("原文（只读）", orig_pane))
    orig_bar.addStretch(1)
    dialog._copy_orig_btn = make_paratranz_button("复制原文", dialog._copy_original, enabled=False)
    dialog._use_orig_btn = make_paratranz_button("代入原文", dialog._use_original, enabled=False)
    orig_bar.addWidget(dialog._copy_orig_btn)
    orig_bar.addWidget(dialog._use_orig_btn)
    orig_layout.addLayout(orig_bar)

    dialog._det_orig = QTextEdit(orig_pane)
    dialog._det_orig.setReadOnly(True)
    dialog._det_orig.setMinimumHeight(80)
    dialog._det_orig.setAccessibleName("原文（只读）")
    style_paratranz_input(dialog._det_orig)
    orig_layout.addWidget(dialog._det_orig, 1)

    trans_pane = QWidget(splitter)
    trans_layout = QVBoxLayout(trans_pane)
    trans_layout.setContentsMargins(0, 4, 0, 0)
    trans_layout.setSpacing(4)
    trans_bar = QHBoxLayout()
    trans_bar.setSpacing(6)
    trans_bar.addWidget(_muted_label("译文", trans_pane))
    trans_bar.addStretch(1)
    dialog._char_count_label = _muted_label("0 → 0 字", trans_pane)
    trans_bar.addWidget(dialog._char_count_label)
    trans_layout.addLayout(trans_bar)

    dialog._trans_edit = QTextEdit(trans_pane)
    dialog._trans_edit.setPlaceholderText("译文（可编辑）")
    dialog._trans_edit.setMinimumHeight(100)
    dialog._trans_edit.setAccessibleName("译文（可编辑）")
    style_paratranz_input(dialog._trans_edit)
    dialog._trans_edit.textChanged.connect(dialog._update_char_count)
    trans_layout.addWidget(dialog._trans_edit, 1)

    splitter.addWidget(orig_pane)
    splitter.addWidget(trans_pane)
    splitter.setSizes([180, 260])
    right_layout.addWidget(splitter, 1)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    dialog._prev_btn = make_paratranz_button("上一条", dialog._go_prev)
    dialog._next_btn = make_paratranz_button("下一条", dialog._go_next)
    btn_row.addWidget(dialog._prev_btn)
    btn_row.addWidget(dialog._next_btn)
    btn_row.addStretch(1)
    btn_row.addWidget(_muted_label("状态:", right))
    dialog._stage_edit = QComboBox(right)
    for val, name in _STAGE_LABELS.items():
        if val != -2:
            dialog._stage_edit.addItem(name, val)
    style_paratranz_input(dialog._stage_edit)
    dialog._stage_edit.currentIndexChanged.connect(dialog._on_stage_edit_changed)
    btn_row.addWidget(dialog._stage_edit)

    dialog._save_btn = make_paratranz_button("保存", dialog._save, state=SemanticState.PRIMARY)
    dialog._save_btn.setMinimumWidth(84)
    btn_row.addWidget(dialog._save_btn)
    right_layout.addLayout(btn_row)
    return right


__all__ = ["apply_detail_stage_badge", "build_edit_panel", "build_nav_panel"]
