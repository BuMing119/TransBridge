# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Show the per-file impact of a Nexus update before committing all variants."""

from PyQt6.QtWidgets import QFormLayout, QHBoxLayout, QVBoxLayout, QWidget

from transbridge.ui.foundation.components import WrappingLabel, make_separator

from .presentation import action, badge, heading, note, section


class SourceReview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        card, intro = section(hero=True)
        self.title = heading("")
        self.summary = WrappingLabel()
        intro.addWidget(self.title)
        intro.addWidget(self.summary)
        figures = QHBoxLayout()
        self.counts = {}
        for field, caption in (("added", "新增"), ("changed", "原文变化"), ("removed", "移除")):
            column = QVBoxLayout()
            column.setSpacing(2)
            self.counts[field] = heading("")
            column.addWidget(self.counts[field])
            column.addWidget(note(caption))
            figures.addLayout(column, 1)
        intro.addLayout(figures)
        self.other = note()
        intro.addWidget(self.other)
        layout.addWidget(card)
        self.notice = WrappingLabel()
        layout.addWidget(self.notice)
        self.files = QFormLayout()
        self.files.setSpacing(6)
        layout.addLayout(self.files)

    def set_preview(self, preview, *, title):
        self.title.setText(title)
        items = preview.differences
        self.summary.setText(f"{len(items)} 个文件 · 全部 {preview.variant_count} 个翻译版本")
        for field, label in self.counts.items():
            label.setText(f"{sum(getattr(item, field) for item in items):,}")
        unverified = sum(item.unverified for item in items)
        self.other.setText(f"未变 {sum(item.unchanged for item in items):,} 条 · 无法核对原文 {unverified:,} 条")
        self.notice.setText("原文有变化或无法核对时，会保留旧译文并标为待复核。")
        while self.files.rowCount():
            self.files.removeRow(0)
        for index, item in enumerate(items):
            if index:
                self.files.addRow(make_separator())
            row = QHBoxLayout()
            row.addWidget(heading(item.source_name), 1)
            if item.changed or item.unverified:
                row.addWidget(badge("需复核", "warning"))
            toggle = action("查看详情", None, quiet=True)
            toggle.setCheckable(True)
            if index == 0:
                self.setFocusProxy(toggle)
            row.addWidget(toggle)
            self.files.addRow(row)
            self.files.addRow(note(f"新增 {item.added:,} · 原文变化 {item.changed:,} · 移除 {item.removed:,}"))
            details = note(
                f"未变 {item.unchanged:,} · 无法核对原文 {item.unverified:,} · 顺序变化 {item.reordered:,}\n"
                f"当前文件 · {item.current_path or '未保存路径'}\n新版文件 · {item.replacement_path}"
            )
            details.hide()
            toggle.toggled.connect(details.setVisible)
            self.files.addRow(details)
