# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Translation progress and shortcuts into individual kinds of installer text."""

from collections import Counter
from functools import partial
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.fomod.coverage import coverage
from transbridge.application.fomod.review import ReviewReport
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel, ThemedCard
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.shell.start_creation_panel import CreationButton
from transbridge.ui.shell.start_translation_progress import TranslationProgressBar

from .review_table import SOURCES


def _percentage(done: int, total: int) -> str:
    # A single outstanding field should never look like a fully translated installer.
    rounded = min(99.99, round(done * 100 / total, 2)) if done < total else 100
    return f"{rounded:g}%"


def _categories(report: ReviewReport):
    counts = Counter("pair" if row.kind == "pair" else row.source for row in report.rows)
    counts["notices"] = len(report.notices)
    categories = (
        ("pair", "list-details"),
        ("changed", "refresh"),
        ("conflict", "help-circle"),
        ("inferred", "help-circle"),
        ("failed", "alert-triangle"),
        ("skipped", "minus"),
        ("pending", "circle-dashed"),
        ("notices", "info-circle"),
        ("keep", "book"),
        ("old", "circle-check"),
        ("history", "list-details"),
        ("dictionary", "book"),
        ("manual", "user"),
        ("ai", "sparkles"),
    )
    labels = {"pair": "新旧插件", "notices": "翻译和打包提醒", **SOURCES}
    for source, icon in categories:
        if count := counts[source]:
            unit = "项" if source in {"pair", "notices"} else "条"
            yield source, f"{labels[source]}    {count:,} {unit}", icon
    if report.files:
        packed = sum(item["action"] == "keep" for item in report.files)
        yield "files", f"打包文件    {packed:,} 个" if packed else "查看文件", "package"


class ResultView(QScrollArea):
    """The same report view is used in the live translator and in read-only history."""

    filter_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("翻译结果")
        self._directory = None
        self._columns = 0
        self._choices = []
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(14)
        layout.addWidget(self._summary())
        self._grid = QGridLayout()
        self._grid.setSpacing(10)
        layout.addLayout(self._grid)
        layout.addStretch()
        self.setWidget(body)

    def _summary(self) -> ThemedCard:
        card = ThemedCard()
        card.setObjectName("startCenterCurrent")
        container = QVBoxLayout(card)
        container.setContentsMargins(20, 17, 20, 19)
        container.setSpacing(14)
        top = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("startCurrentBadge")
        top.addWidget(self.status)
        top.addStretch()
        self.scope = QLabel()
        self.scope.setProperty("tbSecondary", True)
        top.addWidget(self.scope)
        container.addLayout(top)
        identity = QHBoxLayout()
        identity.setSpacing(12)
        self._mark = QLabel()
        self._mark.setObjectName("startFolderTile")
        self._mark.setFixedSize(46, 46)
        self._mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        identity.addWidget(self._mark)
        names = QVBoxLayout()
        names.setSpacing(3)
        self.title = ElidedLabel()
        self.title.setObjectName("startCenterProjectTitle")
        self.detail = ElidedLabel()
        self.detail.setProperty("tbSecondary", True)
        for label in (self.title, self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            names.addWidget(label)
        identity.addLayout(names, 1)
        self.open_directory = QPushButton("打开文件夹")
        self.open_directory.setAutoDefault(False)
        ComponentStyle.apply_static(self.open_directory, ComponentKind.BUTTON)
        self.open_directory.clicked.connect(self._open_directory)
        identity.addWidget(self.open_directory)
        container.addLayout(identity)
        progress = QVBoxLayout()
        line = QHBoxLayout()
        self.numbers = QLabel()
        self.percent = QLabel()
        self.percent.setProperty("tbStartPanelHeading", True)
        line.addWidget(self.numbers, 1)
        line.addWidget(self.percent)
        progress.addLayout(line)
        self.bar = TranslationProgressBar()
        self.bar.setAccessibleName("翻译进度")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(7)
        progress.addWidget(self.bar)
        container.addLayout(progress)
        self.diff = QLabel()
        self.diff.setProperty("tbSecondary", True)
        self.diff.setWordWrap(True)
        container.addWidget(self.diff)
        return card

    def show_report(self, report: ReviewReport, output_path: str = "", *, archive_name: str = "") -> None:
        """Only published reports may expose the caller's verified archive location."""
        path = Path(output_path) if report.status == "published" and output_path else None
        self._directory = path.parent if path and path.is_absolute() else None
        self.open_directory.setVisible(self._directory is not None)
        self._glyph = "package" if path else "language"
        statuses = {
            "analysis": "翻译预览",
            "review": "打包前检查",
            "published": "已生成安装包" if path else "翻译记录",
        }
        self.status.setText(statuses[report.status])
        self.scope.setText({"plugins": "仅插件", "xml": "仅安装界面", "all": "插件和安装界面"}[report.scope])
        plugins = coverage(report, "plugin")
        interface = coverage(report, "xml")
        counts = plugins + interface
        total = counts["total"]
        done = total - counts["pending"] - counts["review"] - counts["keep"]
        title = path.name if path else archive_name or "翻译内容"
        self.title.set_full_text(title)
        self.title.setToolTip(literal_tooltip(str(path) if path else title))
        detail = "   ·   ".join(
            f"{name} {count:,} 条"
            for name, count in (("插件", plugins["total"]), ("安装界面", interface["total"]))
            if count
        )
        if self._directory:
            detail = str(self._directory)
        self.detail.set_full_text(detail)
        self.detail.setToolTip(literal_tooltip(detail))
        self.detail.setVisible(bool(detail))
        self.bar.setVisible(bool(total))
        self.percent.setVisible(bool(total))
        if total:
            self.numbers.setText(f"已翻译 {done:,} / {total:,} 条")
            self.percent.setText(_percentage(done, total))
            self.bar.set_counts(total, done, 0, 0)
            self.bar.setToolTip(self.numbers.text())
            self.bar.setAccessibleDescription(self.numbers.text())
        else:
            self.numbers.setText("需要先选择旧插件" if any(r.needs_review for r in report.rows) else "没有可翻译的文字")
        labels = {"added": "新增", "removed": "删除", "changed": "更改"}
        diff = "    ".join(f"{labels[key]} {count:,} 个" for key, count in report.diff if key in labels and count)
        self.diff.setText(f"文件变化    {diff}" if diff else "")
        self.diff.setVisible(bool(diff))
        for button in self._choices:
            self._grid.removeWidget(button)
            button.hide()
            button.deleteLater()
        self._choices.clear()
        for source, label, glyph in _categories(report):
            button = CreationButton(label, "", glyph, self.widget())
            button.setAutoDefault(False)
            button.clicked.connect(partial(self.filter_requested.emit, source))
            self._choices.append(button)
        self._columns = 0
        self._reflow()
        self._refresh_icons()
        self.verticalScrollBar().setValue(0)

    def _open_directory(self):
        if self._directory is None:
            return
        if not self._directory.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._directory))):
            QMessageBox.warning(self, "无法打开文件夹", "请检查文件夹是否已移动或删除。")

    def _reflow(self):
        columns = 2 if self.viewport().width() >= max(560, self.fontMetrics().height() * 29) else 1
        if columns == self._columns:
            return
        self._columns = columns
        for button in self._choices:
            self._grid.removeWidget(button)
        for index, button in enumerate(self._choices):
            self._grid.addWidget(button, index // columns, index % columns)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, int(columns > 1 and len(self._choices) > 1))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._reflow()

    def _refresh_icons(self):
        self._mark.setPixmap(tabler_icon(self, self._glyph, 24, semantic="accent").pixmap(24, 24))
        self.open_directory.setIcon(tabler_icon(self, "folder", 16))
        for button in self._choices:
            button.refresh_icons(self.palette())

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if hasattr(self, "_glyph") and event.type() in {QEvent.Type.PaletteChange, QEvent.Type.DevicePixelRatioChange}:
            self._refresh_icons()
        if event.type() == QEvent.Type.FontChange and hasattr(self, "_grid"):
            self._reflow()
