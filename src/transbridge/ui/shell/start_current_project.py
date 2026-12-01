# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Current workspace summary and its actions on the start page."""

from __future__ import annotations

from PyQt6.QtCore import QDateTime, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPalette
from PyQt6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel, SemanticState, ThemedCard
from transbridge.ui.foundation.tabler_icons import tabler_icon, tabler_pixmap

from .start_translation_progress import TranslationProgressBar, stage_colors


class StartCurrentProject(ThemedCard):
    choose_source = pyqtSignal()
    resume = pyqtSignal()
    open_directory = pyqtSignal(str)
    settings = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("startCenterCurrent")
        self._catalog_path = ""
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 21, 24, 21)
        column.setSpacing(18)

        top = QHBoxLayout()
        self.caption = QLabel("●  当前工程")
        self.caption.setObjectName("startCurrentBadge")
        top.addWidget(self.caption)
        top.addStretch()
        self.modified = ElidedLabel()
        self.modified.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.modified.setProperty("tbSecondary", True)
        top.addWidget(self.modified, 2)
        column.addLayout(top)

        identity = QHBoxLayout()
        identity.setSpacing(14)
        self.mark = QLabel()
        self.mark.setObjectName("startFolderTile")
        self.mark.setFixedSize(46, 46)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity.addWidget(self.mark)
        names = QVBoxLayout()
        names.setSpacing(3)
        self.title = ElidedLabel("从文件新建工程")
        self.title.setObjectName("startCenterProjectTitle")
        self.file_chip = ElidedLabel()
        self.file_chip.setObjectName("startSourceChip")
        self.file_chip.setTextFormat(Qt.TextFormat.PlainText)
        self.detail = ElidedLabel()
        self.detail.setProperty("tbSecondary", True)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        names.addWidget(self.title)
        metadata = QHBoxLayout()
        metadata.setSpacing(8)
        metadata.addWidget(self.file_chip, 1)
        metadata.addWidget(self.detail, 1)
        names.addLayout(metadata)
        identity.addLayout(names, 1)
        column.addLayout(identity)

        self.progress = QWidget()
        progress = QVBoxLayout(self.progress)
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(5)
        status = QHBoxLayout()
        status.addWidget(QLabel("翻译进度"))
        status.addStretch()
        self.numbers = QLabel()
        status.addWidget(self.numbers)
        progress.addLayout(status)
        self.bar = TranslationProgressBar()
        self.bar.setObjectName("startTranslationProgress")
        self.bar.setAccessibleName("翻译进度")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(7)
        progress.addWidget(self.bar)
        self.legend = QLabel()
        progress.addWidget(self.legend)
        column.addWidget(self.progress)

        self.actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.actions.setSpacing(6)
        self.choose = self._button("选择源文件", self.choose_source, primary=True)
        self.choose.setObjectName("startCenterChooseSource")
        self.continue_button = self._button("继续翻译", self.resume, primary=True)
        self.continue_button.setObjectName("startCenterContinue")
        self.actions.addStretch()
        extra = QHBoxLayout()
        self.directory_button = self._button(
            "打开目录", lambda: self.open_directory.emit(self._catalog_path), layout=extra
        )
        self.settings_button = self._button("工程设置", self.settings, layout=extra)
        self.actions.addLayout(extra)
        column.addLayout(self.actions)

    def set_compact(self, narrow):
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        self.actions.setDirection(direction)

    def _button(self, title, signal, *, primary=False, layout=None):
        button = QPushButton(title)
        button.setAccessibleName(title)
        ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        if primary:
            ComponentStyle.apply_state(button, SemanticState.PRIMARY)
        else:
            button.setProperty("tbStartUtility", True)
        button.clicked.connect(signal)
        (self.actions if layout is None else layout).addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        return button

    def refresh_icons(self, palette):
        self.legend.setText(
            "　".join(
                f'<span style="color:{color.name()}">●</span> {label}'
                for color, label in zip(stage_colors(palette), ("已翻译", "已校对", "有疑问"), strict=True)
            )
        )
        self.mark.setPixmap(tabler_icon(self.mark, "folder", 24, semantic="accent", palette=palette).pixmap(24, 24))
        for button, glyph in ((self.directory_button, "folder"), (self.settings_button, "settings")):
            button.setIcon(tabler_icon(button, glyph, 15, palette=palette))
        color = palette.color(QPalette.ColorRole.Base)
        self.continue_button.setIcon(QIcon(tabler_pixmap("player-play", 14, color, dpr=self.devicePixelRatioF())))

    def render(self, state, current, catalog_item):
        self._catalog_path = catalog_item.path if catalog_item is not None and catalog_item.available else ""
        self.title.set_full_text(state.active_project_name if current else "从文件新建工程")
        source = state.active_source_name if current else ""
        self.file_chip.set_full_text(source)
        self.file_chip.setMaximumWidth(self.file_chip.fontMetrics().horizontalAdvance(source) + 18)
        self.file_chip.setVisible(bool(source))
        detail = state.active_source_detail or "尚未添加源文件"
        if source:
            detail = f"{state.active_total:,} 条原文" if state.active_total is not None else ""
        self.detail.set_full_text(detail if current else "ESP、ESM、ESL 插件")
        for label in (self.title, self.file_chip, self.detail):
            label.setToolTip(label.full_text)
        self.caption.setText("●  当前工程" if current else "开始翻译")
        timestamp = QDateTime.fromString(catalog_item.updated_at if catalog_item else "", Qt.DateFormat.ISODate)
        self.modified.set_full_text(
            "更新于 " + timestamp.toLocalTime().toString("yyyy-MM-dd HH:mm") if timestamp.isValid() else ""
        )
        self.modified.setToolTip(self.modified.full_text)
        self.modified.setVisible(bool(self.modified.full_text))
        total, translated = state.active_total, state.active_translated
        measured = current and total is not None and total > 0 and translated is not None
        self.progress.setVisible(measured)
        if measured:
            percentage = 100 if translated == total else min(99, round(translated * 100 / total))
            self.numbers.setText(f"{translated:,} / {total:,} 条已翻译 · {percentage}%")
            self.bar.set_counts(total, translated, state.active_proofread, state.active_questionable)
            self.legend.setToolTip(self.bar.toolTip())
        self.choose.setVisible(not current)
        self.continue_button.setVisible(current)
        self.settings_button.setVisible(current)
        self.directory_button.setVisible(bool(self._catalog_path))
