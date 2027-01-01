# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Pair original plugins with translation files and collect the selected rows."""

from __future__ import annotations

from dataclasses import replace
import logging
from pathlib import Path
from threading import Event

from PyQt6.QtCore import Qt, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.projects.dictionary_batch import (
    BatchResult,
    BatchTarget,
    ScanResult,
    run_batch,
    scan_inputs,
)
from transbridge.application.projects.dictionary_batch.formats import PLUGIN_SUFFIXES
from transbridge.application.tasks.controls import CancellationToken
from transbridge.config.text_encoding import TEXT_LANGUAGES
from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    WrappingLabel,
    configure_dialog,
    make_primary_button,
)
from transbridge.ui.foundation.components.review import literal_tooltip, style_readonly_field, wrap_review_table
from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.workers import ApiWorker

from .file_cells import FileCellDelegate
from .inputs import ALL_TRANSLATIONS, AddFilesButton, choose_plugin
from .model import PairModel

_logger = logging.getLogger(__name__)


def _button(parent, text, slot):
    button = QPushButton(text, parent)
    button.setAutoDefault(False)
    ComponentStyle.apply_static(button, ComponentKind.BUTTON)
    button.clicked.connect(slot)
    return button


class BatchDictionaryDialog(QDialog):
    def __init__(self, context, parent: QWidget | None = None):
        super().__init__(parent)
        self._target = BatchTarget.from_context(context)
        self._plugins: tuple[Path, ...] = ()
        self._replacement: int | None = None
        self._worker: ApiWorker | None = None
        self._cancel = Event()
        self.changed = False
        self.model = PairModel(self)
        self.setWindowTitle("批量存入词典")
        self.setAcceptDrops(True)
        self.resize(960, 600)
        configure_dialog(self)
        self._build()
        self._sync()

    def _build(self):
        target = self._target
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        game = "Skyrim SE" if target.game == "skyrimse" else target.game
        languages = dict(TEXT_LANGUAGES)
        source = languages[target.encodings.source_language]
        destination = languages[target.encodings.target_language]
        self.target_label = QLabel(f"个人库　·　{game}　·　{source} → {destination}", self)
        self.target_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.target_label)
        self.tools = QWidget(self)
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        self.add_plugins = AddFilesButton(self.tools, originals=True)
        self.add_translations = AddFilesButton(self.tools, originals=False)
        self.add_plugins.files_selected.connect(lambda paths: self._scan(plugins=paths))
        self.add_translations.files_selected.connect(lambda paths: self._scan(translations=paths))
        self.add_translations.strings_selected.connect(lambda paths: self._scan(strings=paths))
        self.rescan = _button(self.tools, "自动配对", lambda: self._scan())
        self.remove = _button(self.tools, "移除选中项", self._remove)
        self.clear = _button(self.tools, "清空列表", self._clear)
        tools.addWidget(self.add_plugins)
        tools.addWidget(self.add_translations)
        tools.addWidget(self.rescan)
        tools.addStretch()
        tools.addWidget(self.remove)
        tools.addWidget(self.clear)
        layout.addWidget(self.tools)

        self.table = QTableView(self)
        self.table.setModel(self.model)
        self.file_cells = FileCellDelegate(self.table)
        self.file_cells.browse.connect(self._edit, Qt.ConnectionType.QueuedConnection)
        for column in (0, 1):
            self.table.setItemDelegateForColumn(column, self.file_cells)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(64)
        configure_accessible_widget(self.table, name="原文插件与译文配对列表")
        self.empty = QWidget(self.table.viewport())
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(self.empty)
        folder = QLabel(self.empty)
        folder.setPixmap(tabler_icon(self, "folder", 36, semantic="accent").pixmap(36, 36))
        empty_layout.addStretch()
        empty_layout.addWidget(folder, alignment=Qt.AlignmentFlag.AlignCenter)
        self.drop_label = QLabel(self.empty)
        empty_layout.addWidget(self.drop_label, alignment=Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch()
        QVBoxLayout(self.table.viewport()).addWidget(self.empty)
        layout.addWidget(wrap_review_table(self.table, self), 1)
        self.summary = WrappingLabel()
        layout.addWidget(self.summary)
        self.details = QPlainTextEdit(self)
        style_readonly_field(self.details)
        self.details.setAcceptDrops(False)
        self.details.setMaximumHeight(self.details.fontMetrics().lineSpacing() * 4 + 22)
        configure_accessible_widget(self.details, name="配对与导入结果")
        layout.addWidget(self.details)
        self.status = WrappingLabel()
        self.status.hide()
        layout.addWidget(self.status)
        self.progress = QProgressBar(self)
        ComponentStyle.apply_static(self.progress, ComponentKind.PROGRESS)
        self.progress.hide()
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.keep = QRadioButton("保留", self)
        self.overwrite = QRadioButton("覆盖", self)
        self.keep.setChecked(True)
        self.keep.setToolTip("保留个人库中的译文，只添加新词条。")
        self.overwrite.setToolTip("用新译文覆盖个人库中的译文。同一词条以最后导入的译文为准。")
        buttons.addWidget(QLabel("已有译文", self))
        buttons.addWidget(self.keep)
        self.retry = _button(self, "重试失败项", lambda: self._run(failures_only=True))
        self.retry.setToolTip("仅重试勾选的失败项。")
        self.close_btn = _button(self, "关闭", self.reject)
        self.save = make_primary_button("存入词典", self)
        self.save.setAutoDefault(False)
        self.save.clicked.connect(self._run)
        buttons.addWidget(self.overwrite)
        buttons.addStretch()
        buttons.addWidget(self.retry)
        buttons.addWidget(self.close_btn)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.table.activated.connect(self._edit)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.selectionModel().currentRowChanged.connect(self._detail)
        self.model.dataChanged.connect(self._sync)

    def _sync(self):
        busy = self._worker is not None
        count = len(self.model.selected())
        self.tools.setEnabled(not busy)
        self.rescan.setEnabled(bool(self.model.rowCount()))
        self._selection_changed()
        self.clear.setEnabled(bool(self._plugins or self.model.rowCount()))
        self.table.setEnabled(not busy)
        self.keep.setEnabled(not busy)
        self.overwrite.setEnabled(not busy)
        empty = self.model.rowCount() == 0
        self.empty.setVisible(empty and not busy)
        self.drop_label.setText("拖放译文文件或文件夹到此处" if self._plugins else "拖放文件或文件夹到此处")
        self.summary.setVisible(not empty or bool(self._plugins))
        show_results = self.model.has_results()
        self.table.setColumnHidden(2, show_results)
        for column in range(4, self.model.columnCount()):
            self.table.setColumnHidden(column, not show_results)
        self.retry.setVisible(bool(self.model.selected(failures_only=True)))
        self.retry.setEnabled(not busy)
        self.save.setEnabled(not busy and count > 0)
        self.save.setText(f"存入词典（{count}）")
        self.progress.setVisible(busy)
        self.close_btn.setText("取消任务" if busy else "关闭")
        self.close_btn.setEnabled(not busy or not self._cancel.is_set())
        self.summary.setText(
            f"原文插件 {len(self._plugins)} 个　译文文件 {self.model.rowCount()} 份　{self.model.summary()}"
        )
        self._detail()

    def _selection_changed(self):
        self.remove.setEnabled(self.table.selectionModel().hasSelection())

    def _detail(self):
        text = self.model.detail(self.table.currentIndex().row())
        self.details.setPlainText(text)
        self.details.setVisible(bool(text))

    def _message(self, text: str, *, error: bool = False):
        self.status.setText(text)
        self.status.setToolTip("")
        self.status.setVisible(bool(text))
        state = SemanticState.ERROR if error else SemanticState.INFO
        if self.status.property("tbSemanticState") != state:
            ComponentStyle.apply_state(self.status, state)

    def _edit(self, index):
        if self._worker or not index.isValid() or index.column() > 1 or index.row() >= self.model.rowCount():
            return
        row = index.row()
        pair = self.model.pair_at(row)
        if index.column() == 0:
            if not pair.blocked:
                choose_plugin(self.table, index, pair, lambda plugin: self._bind(row, pair, plugin))
            return
        path, _ = QFileDialog.getOpenFileName(self, "更换译文文件", "", ALL_TRANSLATIONS)
        if path:
            self._scan(translations=(Path(path),), replacement=row)

    def _bind(self, row, pair, plugin):
        if plugin == pair.translation:
            self._message("原文和译文不能是同一个文件。", error=True)
            return
        if plugin not in self._plugins:
            self._plugins += (plugin,)
        self._message("")
        updated = replace(pair, plugin=plugin, note="已手动指定原文插件。", issue=None)
        self.model.change_pair(row, updated, manual=True)

    def _remove(self):
        self.model.remove({index.row() for index in self.table.selectionModel().selectedRows()})
        self._message("")
        self._sync()

    def _clear(self):
        self._plugins = ()
        self.model.rescan(())
        self._message("")
        self._sync()

    def dragEnterEvent(self, event):  # noqa: N802 - Qt override
        if self._worker is None and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):  # noqa: N802 - Qt override
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if self._worker or not paths:
            event.ignore()
            return
        plugins, translations = [], []
        for path in paths:
            (plugins if path.suffix.casefold() in PLUGIN_SUFFIXES else translations).append(path)
        self._scan(plugins=tuple(plugins), translations=tuple(translations))
        event.acceptProposedAction()

    def _scan(self, *, plugins=(), translations=(), strings=(), replacement=None):
        if self._worker:
            return
        self._replacement = replacement
        existing = self.model.translations() if replacement is None else ()
        self._start(scan_inputs, self._plugins + plugins, translations, fixed_inputs=existing + strings, scanning=True)

    def _run(self, *, failures_only: bool = False):
        pairs = self.model.selected(failures_only=failures_only)
        if not self._worker and pairs:
            self._start(run_batch, self._target, pairs, scanning=False, overwrite=self.overwrite.isChecked())

    def _start(self, operation, *args, scanning: bool, **kwargs):
        self._cancel = Event()
        if not scanning:
            kwargs["progress"] = lambda current, total, path: worker.progress.emit(current, total, path.name)
        worker = ApiWorker(
            operation,
            *args,
            **kwargs,
            cancellation=CancellationToken(self._cancel),
            cancel_read_on_close=self._cancel.set,
            route_http_errors=False,
            report_api_status=False,
        )
        worker.progress.connect(self._show_progress)
        worker.result.connect(self._scanned if scanning else self._imported)
        worker.error.connect(self._failed)
        worker.finished.connect(self._finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        self.progress.setRange(0, 0)
        self._message("正在识别文件并配对…" if scanning else "正在存入个人库…")
        self._sync()
        try:
            worker.start()
        except Exception:
            _logger.exception("Could not start dictionary batch worker")
            self._worker = None
            worker.deleteLater()
            self._message("无法开始处理，请重试。", error=True)
            self._sync()

    @pyqtSlot(int, int, str)
    def _show_progress(self, current, total, name):
        if self.sender() is self._worker and not self._cancel.is_set():
            self.progress.setRange(0, total)
            self.progress.setValue(current - 1)
            self._message(f"正在存入个人库　{current} / {total}　{name}")

    @pyqtSlot(object)
    def _scanned(self, result: ScanResult):
        if self.sender() is not self._worker:
            return
        if self._cancel.is_set():
            self._message("已取消配对，列表保持不变。")
            return
        if self._replacement is not None:
            self._replace_translation(self._replacement, result)
            return
        self._plugins = result.plugins
        self.model.rescan(result.pairs, self._plugins)
        if result.pairs:
            self.table.selectRow(0)
        if result.issues:
            self._message(f"发现 {len(result.issues)} 个问题。{result.issues[0]}", error=True)
            self.status.setToolTip(literal_tooltip("\n".join(result.issues)))
        elif not result.pairs:
            self._message("" if self._plugins else "未找到支持的文件。")
        else:
            self._message("")

    def _replace_translation(self, index: int, result: ScanResult):
        if len(result.pairs) != 1:
            self._message("请选择一份译文文件。", error=True)
            return
        pair = result.pairs[0]
        previous = self.model.pair_at(index)
        if pair.translation != previous.translation and pair.translation in self.model.translations():
            self._message("该译文已在列表中。", error=True)
            return
        if pair.translation == previous.plugin:
            self._message("原文插件和译文不能是同一文件。", error=True)
            return
        # A manual binding applies only to the file the user actually paired.
        self.model.change_pair(index, pair, manual=False)
        self._message("")

    @pyqtSlot(object)
    def _imported(self, results: tuple[BatchResult, ...]):
        if self.sender() is not self._worker:
            return
        self.changed |= any(item.changed for item in results)
        self.model.record(results)
        cancelled = any(r.status in ("cancelled", "pending") for r in results)
        failures = sum(r.status == "failed" for r in results)
        prefix = "导入完成"
        if cancelled:
            prefix = "已取消，之前导入的译文已保存"
        elif failures:
            prefix = f"{failures} 份译文导入失败"
        self._message(
            f"{prefix}　新增 {sum(r.inserted for r in results)} 条　更新 {sum(r.updated for r in results)} 条　"
            f"无变化 {sum(r.unchanged for r in results)} 条　保留已有译文 {sum(r.protected for r in results)} 条",
            error=bool(failures),
        )

    @pyqtSlot(str)
    def _failed(self, message):
        if self.sender() is self._worker:
            if self._cancel.is_set():
                self._message("任务已取消。")
            else:
                _logger.warning("Dictionary batch failed: %s", message)
                self._message("导入失败，请检查所选文件和个人库文件夹。", error=True)

    @pyqtSlot()
    def _finished(self):
        if self.sender() is self._worker:
            self._worker = None
            self._sync()

    def reject(self):
        if self._worker:
            self._cancel.set()
            self.close_btn.setEnabled(False)
            self._message("正在取消，请稍候…")
            return
        super().reject()
