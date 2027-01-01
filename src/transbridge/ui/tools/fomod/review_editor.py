# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Edit the selected installer text or apply one choice to matching selections."""

from PyQt6.QtCore import QEvent, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
    StatusBadge,
    ThemedCard,
    WrappingLabel,
    make_separator,
)
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon

from .installer_preview import installer_image
from .review_comparison import SourceText, changed_ranges
from .review_table import describe_source


def _heading(text):
    label = QLabel(text)
    label.setProperty("tbSectionHeading", True)
    return label


def _button(text, *, link=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    if link:
        button.setProperty("tbStartBrowse", True)
    return button


def _context(row):
    if row.kind == "xml":
        return "  ·  ".join(filter(None, (row.context.replace(" > ", "  /  "), row.reference.replace("\n", "、"))))
    return ""


def _hint(row):
    if row.kind == "pair" and row.needs_review:
        return "这是以前的哪个插件？"
    if row.source == "conflict" and len(row.candidates) == 1:
        return "请核对旧译是否适用于这一项。"
    if row.source == "skipped":
        return "这个安装界面的格式暂不支持修改。"
    return ""


class ReviewEditor(QScrollArea):
    action_requested = pyqtSignal(str, str)
    lookup_requested = pyqtSignal(str)

    def __init__(self, parent, *, read_only, lookup, images, ai_enabled=True):
        super().__init__(parent)
        self._images = images
        self._read_only = read_only
        self._ai_enabled = ai_enabled
        self._installer_visible = False
        self._image_key = ""
        self._current = None
        self._lookup_available = lookup
        self.setWidgetResizable(True)
        self.setFrameShape(self.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("翻译详情")
        body = ThemedCard()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(15, 12, 15, 12)
        layout.setSpacing(7)
        header = QHBoxLayout()
        self.status = StatusBadge()
        self.status.setProperty("tbStageBadge", True)
        header.addWidget(self.status)
        self.path = ElidedLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setProperty("tbSectionHeading", True)
        header.addWidget(self.path, 1)
        self.lookup = _button("查词", link=True)
        self.lookup.setToolTip("在词典里查找原文")
        self.lookup.clicked.connect(lambda: self.lookup_requested.emit(self.original.toPlainText()))
        header.addWidget(self.lookup)
        layout.addLayout(header)
        self.details = ElidedLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setProperty("tbTaskHint", True)
        layout.addWidget(self.details)
        self.hint = WrappingLabel()
        self.hint.setProperty("tbTaskHint", True)
        layout.addWidget(self.hint)
        self.divider = make_separator()
        layout.addWidget(self.divider)
        self._build_comparison(layout)
        self._build_actions()
        self._build_translation(layout)
        layout.addWidget(self.actions)
        self.preview = QLabel()
        self.preview.setAccessibleName("安装预览图片")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.preview)
        layout.addStretch(1)
        self.setWidget(body)
        self._icons()

    def _build_comparison(self, layout):
        versions = QGridLayout()
        versions.setColumnStretch(1, 1)
        versions.setHorizontalSpacing(12)
        layout.addLayout(versions)
        self.previous_title = _heading("旧版")
        self.previous = SourceText(previous=True)
        self.previous.setAccessibleName("旧版原文")
        self.old_title = _heading("旧译")
        self.old_text = SourceText()
        self.old_text.setAccessibleName("旧译")
        self.copy_old = _button("沿用旧译", link=True)
        self.copy_old.clicked.connect(lambda: self.action_requested.emit("use", self._current.candidates[0]))
        self.original_title = _heading("原文")
        self.original = SourceText()
        for i, (title, field) in enumerate((
            (self.previous_title, self.previous),
            (self.original_title, self.original),
            (self.old_title, self.old_text),
        )):
            title.setContentsMargins(0, 3, 0, 0)
            versions.addWidget(title, i, 0, Qt.AlignmentFlag.AlignTop)
            versions.addWidget(field, i, 1, 1, 1 if field is self.old_text else 2)
        versions.addWidget(self.copy_old, 2, 2)

    def _build_translation(self, layout):
        self.candidates = ElidedComboBox()
        self.candidates.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.candidates.setMinimumContentsLength(8)
        self.candidates.activated.connect(self._choose)
        self.translation_title = _heading("译文")
        self.text = QPlainTextEdit()
        self.text.setTabChangesFocus(True)
        self.text.textChanged.connect(self._edited)
        self.text.setMinimumHeight(68)
        self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text.setMaximumHeight(90)
        self.translation_title.setBuddy(self.text)
        tools = QHBoxLayout()
        tools.addWidget(self.translation_title)
        tools.addStretch()
        tools.addWidget(self.translate)
        tools.addWidget(self.revert)
        layout.addLayout(tools)
        layout.addWidget(self.candidates)
        layout.addWidget(self.text)
        for field in (self.text, self.candidates):
            ComponentStyle.apply_static(field, ComponentKind.INPUT)

    def _build_actions(self):
        self.actions = QWidget()
        self._buttons = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.actions)
        self._buttons.setContentsMargins(0, 0, 0, 0)
        self.use = _button("确认并下一条")
        ComponentStyle.apply_state(self.use, SemanticState.PRIMARY)
        self.keep = _button("保留原文")
        self.translate = _button("AI 翻译", link=True)
        self.revert = _button("恢复", link=True)
        self.use.setToolTip("Ctrl+Enter")
        self.translate.setToolTip("继续时用 AI 翻译所选内容")
        self.revert.setToolTip("撤销对所选内容的修改")
        self._buttons.addWidget(self.keep)
        self._buttons.addWidget(self.use)
        self._reflow()
        self.use.clicked.connect(lambda: self.action_requested.emit("use", self.text.toPlainText()))
        self.keep.clicked.connect(lambda: self.action_requested.emit("keep", ""))
        self.translate.clicked.connect(lambda: self.action_requested.emit("translate", ""))
        self.revert.clicked.connect(lambda: self.action_requested.emit("revert", ""))

    def _reflow(self):
        stack = self.keep.sizeHint().width() + self.use.sizeHint().width() + 39 > self.viewport().width()
        direction = QBoxLayout.Direction.TopToBottom if stack else QBoxLayout.Direction.LeftToRight
        self._buttons.setDirection(direction)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow()

    def _icons(self):
        for button, icon in ((self.lookup, "book"), (self.translate, "language"), (self.revert, "refresh")):
            button.setIcon(tabler_icon(button, icon, 16, semantic="accent"))

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "revert"):
            self._icons()

    def set_ai_enabled(self, enabled):
        self._ai_enabled = enabled

    def set_installer_visible(self, visible):
        self._installer_visible = visible
        self.preview.setVisible(bool(self._image_key) and not visible)

    def _choose(self, index):
        with QSignalBlocker(self.text):
            self.text.setPlainText(self.candidates.itemData(index) or "")
        self.use.setEnabled(index > 0)

    def _edited(self):
        text = self.text.toPlainText()
        self.use.setEnabled(bool(text.strip()))
        if self._current:
            self._show_status(self._current, "edit" if text.strip() else "")
        self.action_requested.emit("edit", text)

    def show_rows(self, rows, decisions):
        single = len(rows) == 1
        row = rows[0] if rows else None
        self._current = row if single else None
        pair = row is not None and row.kind == "pair"
        homogeneous = len({(item.kind, item.source) for item in rows}) == 1
        editable = homogeneous and row.source != "skipped" and not self._read_only
        self.divider.setVisible(single)
        self.original.setVisible(single)
        self.original_title.setVisible(single)
        self.lookup.setVisible(single and not pair and self._lookup_available)
        if not single:
            self.path.set_full_text("")
            self.path.setToolTip("")
        self._show_previous(self._current, editable)
        self.candidates.clear()
        choose = single and editable and bool(row.candidates) and (pair or row.source == "conflict")
        self.candidates.setVisible(choose)
        self.translation_title.setVisible(single)
        self.text.setVisible(single and not (pair and choose))
        self.actions.setVisible(editable)
        self._show_preview(row.image if single else "")
        self.revert.setVisible(editable)
        self.revert.setEnabled(any(item.key in decisions for item in rows))
        self.translate.setVisible(editable and not pair and self._ai_enabled)
        self.translate.setEnabled(not pair and self._ai_enabled)
        self.keep.setText("跳过" if pair else "保留原文")
        self.verticalScrollBar().setValue(0)
        if not single:
            self._show_batch(rows, decisions, editable, pair)
            return
        self.use.show()
        decision = decisions.get(row.key)
        self._show_details(row, decision.action if decision else "")
        self.original_title.setText("新版" if pair or row.previous_original else "原文")
        self.original.setAccessibleName("新版插件" if pair else "新版原文" if row.previous_original else "原文")
        self.original.setPlainText(row.original)
        removed, added = changed_ranges(self.previous.toPlainText(), self.original.toPlainText())
        self.previous.set_ranges(removed)
        self.original.set_ranges(added)
        self.text.setReadOnly(pair or not editable)
        self.translation_title.setText("旧版插件" if pair else "译文")
        self.text.setAccessibleName(self.translation_title.text())
        self.text.setPlaceholderText("输入译文" if editable else "暂无译文")
        if choose:
            prompt = "选择旧版插件" if pair else "选择已有译文"
            self.candidates.setAccessibleName(prompt)
            self.candidates.addItem(prompt)
            for value in row.candidates:
                self.candidates.addItem(value, value)
                self.candidates.setItemData(
                    self.candidates.count() - 1, literal_tooltip(value), Qt.ItemDataRole.ToolTipRole
                )
        proposed = row.translation
        if not proposed and row.source == "inferred" and len(row.candidates) == 1 and not pair:
            proposed = row.candidates[0]
        if decision:
            proposed = decision.text if decision.action == "use" else ""
            if decision.action != "use":
                self.text.setPlaceholderText("保留原文" if decision.action == "keep" else "将用 AI 翻译")
        if choose and proposed in row.candidates:
            self.candidates.setCurrentIndex(1 + row.candidates.index(proposed))
        with QSignalBlocker(self.text):
            self.text.setPlainText(proposed)
        self.use.setText("确认插件" if pair else "确认并下一条")
        self.use.setEnabled(bool(proposed.strip()) and (not pair or proposed in row.candidates))
        self._reflow()

    def _show_status(self, row, action):
        if action:
            label = {
                "keep": "跳过" if row.kind == "pair" else "保留原文",
                "use": "已采用",
                "edit": "已编辑",
                "translate": "待 AI 翻译",
            }
            self.status.set_status(label[action], SemanticState.SUCCESS if action == "use" else SemanticState.INFO)
        else:
            state = SemanticState.WARNING if row.needs_review else SemanticState.INFO
            self.status.set_status(describe_source(row), SemanticState.ERROR if row.source == "failed" else state)

    def _show_details(self, row, action):
        self._show_status(row, action)
        self.path.set_full_text(row.path)
        self.path.setToolTip(literal_tooltip("\n".join(filter(None, (row.path, row.context, row.reference)))))
        self.details.set_full_text(_context(row))
        self.details.setVisible(bool(self.details.full_text))
        self.details.setToolTip(literal_tooltip(self.details.full_text))
        hint = "" if action or self._read_only else _hint(row)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self.status.setToolTip(literal_tooltip(row.reason) if row.source != "dictionary" else "")

    def _show_previous(self, row, editable):
        before = row.previous_original if row else ""
        old = row.candidates[0] if row and row.candidates and (before or row.source == "changed") else ""
        self.previous.setPlainText(before)
        self.previous.setVisible(bool(before))
        self.previous_title.setVisible(bool(before))
        self.old_title.setVisible(bool(old))
        self.copy_old.setVisible(bool(old) and editable)
        self.old_text.setVisible(bool(old))
        self.old_text.setPlainText(old)

    def _show_batch(self, rows, decisions, editable, pair):
        eligible = (
            editable
            and not pair
            and rows[0].source == "inferred"
            and all(len(item.candidates) == 1 and item.key not in decisions for item in rows)
        )
        self.use.setText("沿用旧译")
        self.use.setEnabled(eligible)
        self.use.setVisible(eligible)
        self.status.set_status(f"已选 {len(rows):,} 条" if rows else "未选择", SemanticState.INFO)
        self.status.setToolTip("")
        self.details.hide()
        self.hint.setVisible(bool(rows) and not (editable or self._read_only))
        self.hint.setText("请把不同类型的内容分开修改。")

    def _show_preview(self, image_key):
        self._image_key = image_key
        self.preview.setVisible(bool(image_key) and not self._installer_visible)
        self.preview.clear()
        if image_key and not self._installer_visible:
            self.preview.setAccessibleDescription(image_key)
            pixmap = installer_image(self._images.get(image_key, b""))
            if pixmap.isNull():
                self.preview.setText("没有可用的预览图")
            else:
                self.preview.setPixmap(pixmap)
