# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Select local categories and upload with background cloud verification."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from threading import Event

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.project_upload import (
    FileOption as FileOption,
    Selection,
    SourceOption as SourceOption,
    UploadReceipt as UploadReceipt,
)
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    WrappingLabel,
    configure_dialog,
)
from transbridge.ui.operations.categorized_upload_progress import LatestProgress
from transbridge.ui.operations.upload_mode_dialog import apply_operation_access, confirm_force_upload
from transbridge.ui.operations.upload_transfer_view import UploadTransferView
from transbridge.ui.workers import ApiWorker


class CategorizedUploadDialog(QDialog):
    """Own UI selection and worker lifetime; injected callbacks own application authority."""

    def __init__(
        self,
        project_label: str,
        variant_label: str,
        target_label: str,
        *,
        load_preview: Callable,
        upload: Callable,
        retry_upload: Callable | None = None,
        batch: bool | None = True,
        categorized: bool = True,
        load_catalog: Callable | None = None,
        policy_access=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._kind = "分类" if categorized else "文件"
        self._file_label = "分类文件" if categorized else "文件"
        title = f"{'分类' if categorized else '普通'}上传到 ParaTranz"
        if load_catalog is None:
            title = f"{'批量' if batch else '当前插件'}{self._kind}上传到 ParaTranz"
        self._selection_title = title
        self.setWindowTitle(title)
        self.resize(850, 700)
        self._selection_size = self.size()
        self._batch = batch
        self._load_catalog = load_catalog
        self._load_preview = load_preview
        self._upload = upload
        self._retry_upload = retry_upload
        self._retry_count = 0
        self._retry_mode = "orig_only"
        self._sources: tuple[SourceOption, ...] | None = None
        self._catalog_loaded = False
        self._file_selected: dict[str, bool] = {}
        self._worker = None
        self._phase = ""
        self._cancel_event = Event()
        self._outcome = None
        self._error = None
        self._progress_mailbox: LatestProgress | None = None
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(100)
        self._progress_timer.timeout.connect(self._consume_progress)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._load_sources)
        self._build_widgets(project_label, variant_label, target_label)
        if policy_access is not None:
            apply_operation_access(self._mode, policy_access)
            if self._mode.currentIndex() < 0:
                self._setup.layout().insertWidget(1, WrappingLabel("项目政策未给当前账号开放任何上传操作。", self))
        self._sync_controls()
        QTimer.singleShot(0, self._load_sources)

    def _build_widgets(self, project: str, variant: str, target: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 18)
        self._setup = QWidget(self)
        root = QVBoxLayout(self._setup)
        root.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._setup, 1)
        self._scope = WrappingLabel(f"当前工程：{project}  ·  翻译版本：{variant}\nParaTranz 项目：{target}", self)
        root.addWidget(self._scope)
        source_label = "工程中的插件" if self._batch or self._load_catalog else "当前插件"
        self._source_actions = self._add_selection_header(root, source_label, "插件", self._set_all_sources)
        self._source_list = QListWidget(self)
        self._source_list.setAccessibleName("选择本次上传的插件")
        self._source_list.setMaximumHeight(130)
        self._source_list.itemChanged.connect(self._preview_changed if self._load_catalog else self._sources_changed)
        root.addWidget(self._source_list)
        self._single_source_label = WrappingLabel("", self)
        self._single_source_label.hide()
        root.addWidget(self._single_source_label)
        self._file_actions = self._add_selection_header(
            root, f"选择本次上传的{self._file_label}", self._file_label, self._set_all_files
        )
        self._files = QTreeWidget(self)
        self._files.setColumnCount(2)
        self._files.setHeaderLabels([self._file_label, "词条数"])
        self._files.setRootIsDecorated(False)
        header = self._files.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._files.setAccessibleName("选择本次上传的文件")
        self._files.itemChanged.connect(self._files_changed)
        root.addWidget(self._files, 1)
        self._summary = WrappingLabel("尚未读取文件", self)
        root.addWidget(self._summary)
        self._mode = QComboBox(self)
        for label, value in (
            ("仅更新原文（增量保留云端其他词条，不修改已有译文）", "orig_only"),
            ("仅安全导入译文（保留人工译文，不新增文件或词条）", "trans_safe"),
            ("仅强制导入差异译文（跳过空译文）", "trans_force"),
            ("增量更新原文并安全导入译文", "both"),
            ("仅填补云端空译文", "trans_fill_empty"),
        ):
            self._mode.addItem(label, value)
        self._mode.setAccessibleName("文件上传内容与覆盖策略")
        self._mode.setToolTip("译文导入需要 ParaTranz 项目管理员以上权限。")
        root.addWidget(self._mode)
        self._transfer = UploadTransferView(self)
        outer.addWidget(self._transfer)
        footer = QHBoxLayout()
        footer.addStretch()
        self._cancel = QPushButton("关闭", self)
        self._cancel.clicked.connect(self.reject)
        self._reload_button = QPushButton("重新加载", self)
        self._reload_button.clicked.connect(self._load_sources)
        self._change_selection = QPushButton("调整上传范围", self)
        self._change_selection.clicked.connect(self._return_to_selection)
        self._change_selection.hide()
        self._retry_button = QPushButton(self)
        self._retry_button.setToolTip("按上次上传的内容和策略补传；重新核验云端，已成功的文件不会重复上传。")
        self._retry_button.clicked.connect(self._request_retry)
        self._upload_button = QPushButton("上传所选分类" if self._kind == "分类" else "上传所选文件", self)
        self._upload_button.clicked.connect(self._request_upload)
        for button in (
            self._change_selection,
            self._reload_button,
            self._retry_button,
            self._upload_button,
            self._cancel,
        ):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            footer.addWidget(button)
        ComponentStyle.apply_state(self._upload_button, SemanticState.PRIMARY)
        outer.addLayout(footer)

    def _fit_transfer(self):
        if self._setup.isHidden():
            self.layout().activate()
            width = min(self._selection_size.width(), 560)
            self.resize(width, self.layout().totalHeightForWidth(width))

    def _return_to_selection(self):
        self._transfer.show_details(())
        self._transfer.heading.hide()
        self._change_selection.hide()
        self._setup.show()
        self.setWindowTitle(self._selection_title)
        self._selection_changed()
        self.resize(self._selection_size)

    def _add_selection_header(
        self, root: QVBoxLayout, title: str, items: str, set_checked: Callable[[bool], None]
    ) -> tuple[QPushButton, QPushButton]:
        header = QHBoxLayout()
        header.addWidget(QLabel(title, self))
        header.addStretch()
        select_all = QPushButton("全选", self)
        select_none = QPushButton("全部不选", self)
        select_all.clicked.connect(lambda: set_checked(True))
        select_none.clicked.connect(lambda: set_checked(False))
        for button in (select_all, select_none):
            button.setAccessibleName(f"{button.text()}{items}")
            button.setAutoDefault(False)
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            header.addWidget(button)
        root.addLayout(header)
        return select_all, select_none

    def selection(self) -> Selection:
        sources = tuple(
            self._source_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self._source_list.count())
            if self._source_list.item(index).checkState() == Qt.CheckState.Checked
        )
        files = tuple(
            self._files.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole)
            for index in range(self._files.topLevelItemCount())
            if self._files.topLevelItem(index).checkState(0) == Qt.CheckState.Checked
        )
        return Selection(sources, files, translation_mode=self._mode.currentData())

    def _load_sources(self) -> None:
        if self._worker is not None:
            return
        self._preview_timer.stop()
        if self._load_catalog is None:
            self._start_worker("load", self._load_preview)
        elif not self._catalog_loaded:
            self._start_worker("catalog", self._load_catalog)
        elif source_ids := self.selection().source_ids:
            self._start_worker("load", partial(self._load_preview, source_ids=source_ids))

    def _render_sources(self, sources: tuple[SourceOption, ...]) -> None:
        with QSignalBlocker(self._source_list):
            self._source_list.clear()
            for source in sources:
                item = QListWidgetItem(source.label, self._source_list)
                item.setData(Qt.ItemDataRole.UserRole, source.source_id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if source.selected else Qt.CheckState.Unchecked)
        if self._load_catalog is None:
            self._sources = sources
            self._sources_changed()
        else:
            self._catalog_loaded = True
            self._source_list.setVisible(len(sources) != 1)
            for button in self._source_actions:
                button.setVisible(len(sources) != 1)
            self._single_source_label.setVisible(len(sources) == 1)
            if len(sources) == 1:
                self._single_source_label.setText(sources[0].label)
            self._preview_changed()
        if not sources:
            self._transfer.set_status("当前工程没有可上传的插件。", SemanticState.INFO)

    def _set_all_sources(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self._source_list):
            for index in range(self._source_list.count()):
                self._source_list.item(index).setCheckState(state)
        if self._load_catalog is None:
            self._sources_changed()
        else:
            self._preview_changed()

    def _preview_changed(self, *_args) -> None:
        if self._worker is not None:
            return
        self._sources = None
        self._preview_timer.stop()
        if self.selection().source_ids:
            self._preview_timer.start()
        self._sources_changed()

    def _sources_changed(self, *_args) -> None:
        selected_sources = set(self.selection().source_ids)
        with QSignalBlocker(self._files):
            self._files.clear()
            for source in self._sources or ():
                if source.source_id not in selected_sources:
                    continue
                for file in source.files:
                    item = QTreeWidgetItem(self._files, [file.path, str(file.count)])
                    item.setToolTip(0, file.path)
                    item.setData(0, Qt.ItemDataRole.UserRole, file.file_key)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    checked = self._file_selected.get(file.file_key, True)
                    item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._selection_changed()

    def _files_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 0:
            self._file_selected[item.data(0, Qt.ItemDataRole.UserRole)] = item.checkState(0) == Qt.CheckState.Checked
            self._selection_changed()

    def _set_all_files(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self._files):
            for index in range(self._files.topLevelItemCount()):
                item = self._files.topLevelItem(index)
                self._file_selected[item.data(0, Qt.ItemDataRole.UserRole)] = checked
                item.setCheckState(0, state)
        self._selection_changed()

    def _selection_changed(self, *_args) -> None:
        selection = self.selection()
        selected = set(selection.file_keys)
        count = sum(file.count for source in self._sources or () for file in source.files if file.file_key in selected)
        self._summary.setText(
            f"已选择 {len(selection.source_ids)} 个插件、{len(selected)} 个{self._file_label}，共 {count} 条词条。"
        )
        if self._worker is None and not self._setup.isHidden():
            if self._preview_timer.isActive():
                message = "正在准备文件预览…"
            elif self._sources and not any(source.files for source in self._sources):
                message = "所选插件中没有可上传的文件。"
            else:
                message = ""
            self._transfer.set_status(message, SemanticState.INFO)
        self._sync_controls()

    def _request_upload(self) -> None:
        if self._worker is not None or self._sources is None or self._setup.isHidden():
            return
        selection = self.selection()
        if not selection.source_ids or not selection.file_keys or not selection.translation_mode:
            return
        if not confirm_force_upload(self, selection.translation_mode):
            return
        if self._load_catalog is not None:
            file_keys = set(selection.file_keys)
            source_ids = tuple(
                source.source_id for source in self._sources if any(file.file_key in file_keys for file in source.files)
            )
            selection = Selection(source_ids, selection.file_keys, selection.translation_mode)
        self._retry_count = len(selection.file_keys)
        self._retry_mode = selection.translation_mode
        self._start_worker("upload", partial(self._upload, selection))

    def _request_retry(self) -> None:
        if self._worker is None and self._retry_count and self._retry_upload is not None:
            if not confirm_force_upload(self, self._retry_mode):
                return
            self._start_worker("retry", self._retry_upload)

    def _start_worker(self, phase: str, operation: Callable) -> None:
        self._phase = phase
        self._cancel_event = Event()
        self._outcome = self._error = None
        transferring = phase in {"upload", "retry"}
        if transferring:
            if not self._setup.isHidden():
                self._selection_size = self.size()
                self._setup.hide()
            self._change_selection.hide()
            self.setWindowTitle("上传到 ParaTranz" if phase == "upload" else "补传到 ParaTranz")
        self._transfer.start(
            {
                "catalog": "正在读取工程中的插件…",
                "load": f"正在读取所选插件的{self._file_label}…",
                "upload": "正在上传所选文件",
                "retry": "正在补传未完成文件",
            }[phase]
        )
        mailbox = self._progress_mailbox = LatestProgress()
        cancel_event = self._cancel_event
        worker = ApiWorker(lambda: operation(mailbox.publish, cancel_event), route_http_errors=False)
        self._worker = worker
        worker.result.connect(lambda outcome: self._received(outcome, mailbox))
        worker.error.connect(lambda message: self._failed(message, mailbox))
        worker.finished.connect(lambda: self._finished(mailbox))
        self._progress_timer.start()
        self._sync_controls()
        self._fit_transfer()
        try:
            worker.start()
        except Exception as exc:
            self._error = str(exc)
            self._finished(mailbox)

    def _received(self, outcome, mailbox: LatestProgress) -> None:
        if mailbox is self._progress_mailbox:
            self._outcome = outcome

    def _failed(self, message: str, mailbox: LatestProgress) -> None:
        if mailbox is self._progress_mailbox:
            self._error = message

    def _finished(self, mailbox: LatestProgress) -> None:
        if mailbox is not self._progress_mailbox:
            return
        self._progress_timer.stop()
        update = mailbox.finish()
        if update is not None:
            self._render_progress(*update)
        self._progress_mailbox = None
        phase, outcome = self._phase, self._outcome
        reading = phase in {"catalog", "load"}
        self._worker = None
        self._transfer.finish_progress()
        if not reading:
            self.setWindowTitle("ParaTranz 上传结果")
            action = "补传" if phase == "retry" else "上传"
            if self._error is not None or outcome is None:
                self._transfer.heading.setText(f"{action}失败")
                self._transfer.heading.show()
                self._transfer.set_status("", SemanticState.ERROR)
                self._transfer.show_details((self._error or "操作未返回结果。",))
                self._change_selection.show()
            else:
                self._render_receipt(outcome)
        elif self._error is not None:
            action = "读取插件目录" if phase == "catalog" else f"读取{self._file_label}"
            self._transfer.set_status(f"{action}失败：{self._error}", SemanticState.ERROR)
        elif self._cancel_event.is_set():
            label = "插件" if phase == "catalog" else self._file_label
            self._transfer.set_status(f"已取消读取{label}", SemanticState.INFO)
        elif outcome is None:
            self._transfer.set_status("未能读取上传范围", SemanticState.ERROR)
        elif phase == "catalog" or (phase == "load" and self._load_catalog is None):
            self._render_sources(tuple(outcome))
        elif phase == "load":
            self._sources = tuple(outcome)
            self._sources_changed()
        self._phase = ""
        self._outcome = None
        self._sync_controls()
        if not reading:
            self._cancel.setDefault(True)
            self._cancel.setFocus()
            self._fit_transfer()

    def _render_receipt(self, receipt: UploadReceipt) -> None:
        self._retry_count = receipt.retry_count
        action = "补传" if self._phase == "retry" else "上传"
        completed = self._transfer.show_receipt(receipt, self._cancel_event.is_set(), action)
        self._change_selection.setVisible(not completed)

    def _consume_progress(self) -> None:
        mailbox = self._progress_mailbox
        update = mailbox.take() if mailbox is not None else None
        if update is not None:
            self._render_progress(*update)

    def _render_progress(self, current: int, total: int, message: str) -> None:
        self._transfer.show_progress(current, total, message)

    def _sync_controls(self) -> None:
        busy = self._worker is not None
        choosing = not self._setup.isHidden()
        self._upload_button.setVisible(choosing)
        for widget in (self._source_list, self._files):
            widget.setEnabled(not busy)
        selection = self.selection()
        for (select_all, select_none), count, selected in (
            (self._source_actions, self._source_list.count(), len(selection.source_ids)),
            (self._file_actions, self._files.topLevelItemCount(), len(selection.file_keys)),
        ):
            select_all.setEnabled(not busy and selected < count)
            select_none.setEnabled(not busy and selected > 0)
        has_selection = bool(selection.source_ids and selection.file_keys)
        can_reload = self._load_catalog is None or not self._catalog_loaded or bool(selection.source_ids)
        self._reload_button.setVisible(
            choosing and self._sources is None and not busy and not self._preview_timer.isActive() and can_reload
        )
        self._reload_button.setEnabled(not busy)
        self._retry_button.setVisible(not busy and self._retry_upload is not None and self._retry_count > 0)
        self._retry_button.setEnabled(not busy and not self._preview_timer.isActive() and self._retry_count > 0)
        self._retry_button.setText(f"重试未完成的文件（{self._retry_count:,}）")
        self._upload_button.setEnabled(
            choosing and not busy and self._sources is not None and has_selection and self._mode.currentIndex() >= 0
        )
        self._mode.setEnabled(not busy)
        self._cancel.setText("取消任务" if busy else "关闭" if choosing else "完成")
        self._cancel.setEnabled(not busy or not self._cancel_event.is_set())

    def done(self, result: int) -> None:
        if self._worker is not None:
            self._cancel_event.set()
            self._transfer.set_status("正在取消…", SemanticState.INFO)
            self._sync_controls()
        else:
            self._preview_timer.stop()
            super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._worker is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
