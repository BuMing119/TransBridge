# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
StringsTab: 词条管理标签页，支持筛选、浏览及批量操作。
双击词条后弹出 StringDetailDialog 进行查看和编辑。
"""

from contextlib import closing
from copy import copy
from threading import Event

from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.tasks import CancellationToken
from transbridge.paratranz.api.paratranz_files_api import ParatranzFilesAPI
from transbridge.paratranz.api.paratranz_strings_api import ParatranzStringsAPI
from transbridge.ui.foundation.adapters import DomainBrushes, ThemeView
from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ..workers import ApiWorker, ParaTranzOperation, ParaTranzRequestConnection, get_http_error_bus
from ._delete_confirmation import confirm_cloud_removal
from ._strings_common import _STAGE_LABELS, _extract_list, apply_stage_brush, populate_strings_table
from ._ui_primitives import (
    StringsPagerBar,
    style_paratranz_button,
    style_paratranz_input,
    style_paratranz_table,
)
from .string_detail_dialog import StringDetailDialog
from .string_dialogs import _CreateStringDialog
from .string_query_feedback import StringQueryFeedback
from .string_stage_actions import StringStageActions


class StringsTab(QWidget):
    def __init__(
        self,
        ctx,
        parent=None,
        *,
        theme_view: ThemeView | None = None,
        domain_brushes: DomainBrushes | None = None,
    ):
        super().__init__(parent)
        self._ctx = ctx
        self._theme_view = theme_view
        self._domain_brushes = domain_brushes
        self._workers: list[ApiWorker] = []
        self._strings: list[dict] = []
        self._files: list[dict] = []
        self._project_id: int | None = None
        self._files_gen = 0
        self._strings_gen = 0
        self._loaded_query: dict | None = None
        self._active_query: dict | None = None
        self._restored_query = None
        self._file_cancel = Event()
        self._retry_files = False
        self._query_cancel = Event()
        self._stage_actions = StringStageActions(self)
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)
        ctx.paratranz_permissions_changed.connect(self._refresh_permissions)

    def _init_ui(self):
        layout = QVBoxLayout(self)

        # 筛选栏
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(QLabel("文件:"))
        self._file_combo = QComboBox()
        self._file_combo.setMinimumWidth(120)
        self._file_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._file_combo.setMinimumContentsLength(6)
        style_paratranz_input(self._file_combo)
        filter_row.addWidget(self._file_combo, 1)

        filter_row.addWidget(QLabel("状态:"))
        self._stage_combo = QComboBox()
        for val, name in _STAGE_LABELS.items():
            self._stage_combo.addItem(name, val)
        style_paratranz_input(self._stage_combo)
        filter_row.addWidget(self._stage_combo)

        self._query_btn = QPushButton("查询")
        style_paratranz_button(self._query_btn, SemanticState.PRIMARY)
        self._query_btn.setEnabled(False)
        self._query_btn.clicked.connect(self.load_strings)
        filter_row.addWidget(self._query_btn)
        layout.addLayout(filter_row)

        # 工具栏
        toolbar = FilterFlowLayout()
        toolbar.setSpacing(6)
        self._create_btn = QPushButton("创建词条")
        style_paratranz_button(self._create_btn)
        self._create_btn.clicked.connect(self._create_string)
        self._create_btn.setEnabled(False)
        self._batch_stage_btn = QPushButton("批量设置状态")
        style_paratranz_button(self._batch_stage_btn)
        self._batch_stage_btn.clicked.connect(self._batch_set_stage)
        self._batch_del_btn = QPushButton("批量删除")
        self._batch_del_btn.setAccessibleName("批量删除所选词条")
        style_paratranz_button(self._batch_del_btn, SemanticState.ERROR)
        self._batch_del_btn.clicked.connect(self._batch_delete)
        toolbar.addWidget(self._create_btn)
        for btn in (self._batch_stage_btn, self._batch_del_btn):
            btn.setEnabled(False)
            toolbar.addWidget(btn)
        layout.addLayout(toolbar)
        self._feedback = StringQueryFeedback(self)
        self._query_status = self._feedback.status
        layout.addWidget(self._feedback)

        # 词条列表
        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(["键名", "原文", "译文", "状态", "所属文件", "操作者", "更新时间"])
        style_paratranz_table(
            self._table,
            fixed_widths={0: 135, 3: 76, 4: 130, 5: 80, 6: 108},
            stretch_columns=(1, 2),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setAccessibleName("ParaTranz 词条列表")
        self._table.setToolTip("双击词条可查看详情/编辑")
        self._table.setAccessibleDescription("词条状态同时显示为文字；双击所选行可查看或编辑详情。")
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.itemDoubleClicked.connect(self._on_double_clicked)
        layout.addWidget(self._table, stretch=1)

        # 底部统一分页栏
        self._pager = StringsPagerBar(
            self,
            on_prev=lambda: self._change_page(-1),
            on_next=lambda: self._change_page(1),
        )
        self._prev_btn = self._pager.prev_btn
        self._next_btn = self._pager.next_btn
        self._page_spin = self._pager.page_spin
        self._page_size_combo = self._pager.page_size_combo
        layout.addWidget(self._pager)

    def _on_project_changed(self, project):
        self._query_cancel.set()
        self._file_cancel.set()
        self._feedback.project_changed(project)
        self._files_gen += 1
        self._strings_gen += 1
        self._project_id = project.get("id") if project else None
        self._strings = []
        self._files = []
        self._retry_files = False
        self._file_combo.setToolTip("")
        self._loaded_query = None
        self._active_query = None
        self._table.setRowCount(0)
        self._file_combo.clear()
        self._file_combo.addItem("全部文件", None)
        self._page_spin.setValue(1)
        if self._restored_query and project:
            query, filename = self._restored_query
            self._restored_query = None
            self._page_spin.setValue(query["page"])
            self._page_size_combo.setCurrentIndex(self._page_size_combo.findData(query["page_size"]))
            self._stage_combo.setCurrentIndex(
                self._stage_combo.findData(-2 if query["stage"] is None else query["stage"])
            )
            if query["file_id"] is not None:
                self._select_file(query["file_id"], filename)
        self._query_btn.setEnabled(bool(self._project_id))
        self._update_paging_buttons(row_count=0)
        self._query_status.setText("选择项目查看词条")
        self._create_btn.setEnabled(bool(self._project_id) and self._ctx.is_admin())
        if self._project_id:
            self._load_files_for_filter()
            self.load_strings()

    def _load_files_for_filter(self):
        scope = ParaTranzRequestConnection.capture(self._ctx.config)
        config = copy(self._ctx.config)
        cooldown = self._feedback.cooldown(config)
        self._file_cancel.set()
        self._retry_files = False
        cancel = self._file_cancel = Event()
        pid = self._project_id
        self._files_gen += 1
        gen = self._files_gen

        def _fetch():
            with closing(ParatranzFilesAPI(token=config.token, config=config, cooldown=cooldown)) as api:
                data = api.list_files(pid, cancellation=CancellationToken(cancel))
            return data if isinstance(data, list) else []

        def _on_done(files):
            if sip.isdeleted(self) or self._files_gen != gen or not scope.matches(self._ctx.config):
                return
            self._file_combo.setToolTip("")
            selected_id, selected_name = self._file_combo.currentData(), self._file_combo.currentText()
            self._files = files
            self._file_combo.clear()
            self._file_combo.addItem("全部文件", None)
            for f in files:
                self._file_combo.addItem(f.get("name", str(f.get("id"))), f.get("id"))
            if selected_id is not None:
                self._select_file(selected_id, selected_name)

        def _on_error(error):
            if sip.isdeleted(self) or self._files_gen != gen or not scope.matches(self._ctx.config):
                return
            if getattr(error, "status", None) == 401:
                self._feedback.failed(error, self._active_query or self._query_options())
                return
            if getattr(error, "status", None) == 429:
                self._retry_files = True
                self._file_combo.setToolTip("文件列表受限流影响，下次查询时重试。")
                return
            answer = QMessageBox.warning(
                self,
                "无法加载文件列表",
                f"文件列表加载失败：{error}\n\n点击“重试”重新加载文件筛选；取消后仍可查询全部文件的词条。",
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Retry and self._files_gen == gen and self._project_id == pid:
                self._load_files_for_filter()

        self._start_read(_fetch, cancel, _on_done, _on_error)

    def _select_file(self, file_id: int, name: str) -> None:
        index = self._file_combo.findData(file_id)
        if index < 0:
            self._file_combo.addItem(name, file_id)
            index = self._file_combo.count() - 1
        self._file_combo.setCurrentIndex(index)

    def filter_by_file(self, file_id: int, name: str = "") -> None:
        """Select the specified cloud file and reload strings from page 1."""
        if not self._project_id:
            return
        self._select_file(file_id, name or str(file_id))
        self._page_spin.setValue(1)
        self.load_strings()

    def _start_read(self, fetch, cancel, done, failed):
        worker = ApiWorker(fetch, route_http_errors=False, cancel_read_on_close=cancel.set)
        worker.result.connect(done)
        worker.exception.connect(failed)
        self.destroyed.connect(cancel.set)

        def release():
            self._workers.remove(worker)
            if not sip.isdeleted(self):
                self.destroyed.disconnect(cancel.set)

        worker.finished.connect(release)
        self._workers.append(worker)
        try:
            worker.start()
        except RuntimeError as exc:
            release()
            failed(exc)

    def _query_options(self) -> dict:
        stage = self._stage_combo.currentData()
        return {
            "file_id": self._file_combo.currentData(),
            "stage": stage if stage != -2 else None,
            "page": self._page_spin.value(),
            "page_size": self._page_size_combo.currentData(),
        }

    def load_strings(self):
        if not self._project_id:
            return
        if self._retry_files:
            self._load_files_for_filter()
        self._query_cancel.set()
        cancel = self._query_cancel = Event()
        scope = ParaTranzRequestConnection.capture(self._ctx.config)
        config = copy(self._ctx.config)
        cooldown = self._feedback.cooldown(config)
        self._feedback.new_query()
        pid = self._project_id
        query = self._active_query = self._query_options()
        self._strings_gen += 1
        gen = self._strings_gen
        self._strings = []
        self._loaded_query = None
        self._table.setRowCount(0)
        self._update_paging_buttons(row_count=0)
        self._query_status.setText(f"正在加载第 {query['page']} 页…")

        def _fetch():
            def retry_wait(seconds):
                if not cancel.is_set():
                    self._feedback.waiting.emit(gen, seconds)

            with closing(
                ParatranzStringsAPI(
                    token=config.token,
                    config=config,
                    cooldown=cooldown,
                    retry_wait=retry_wait,
                )
            ) as api:
                return _extract_list(
                    api.list_strings(
                        pid,
                        page=query["page"],
                        page_size=query["page_size"],
                        file=query["file_id"],
                        stage=query["stage"],
                        cancellation=CancellationToken(cancel),
                    )
                )

        def _on_done(strings):
            if sip.isdeleted(self) or self._strings_gen != gen or not scope.matches(self._ctx.config):
                return
            self._feedback.cancel.hide()
            self._loaded_query = query
            self._on_strings_loaded(strings)

        def _on_error(error):
            if sip.isdeleted(self) or self._strings_gen != gen or not scope.matches(self._ctx.config):
                return
            if self._feedback.login.isHidden() and not self._feedback.failed(error, query):
                self._query_status.setText(f"第 {query['page']} 页加载失败：{error}\n请点击查询重试。")

        self._start_read(_fetch, cancel, _on_done, _on_error)

    def _cancel_query(self):
        self._query_cancel.set()
        self._strings_gen += 1
        self._feedback.clear()
        self._query_status.setText("查询已取消")

    def has_relogin_action(self):
        return self._feedback.login.isVisible()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._feedback.login.isHidden():
            get_http_error_bus().inline_auth_changed.emit(self._ctx)

    def hideEvent(self, event):
        super().hideEvent(event)
        if not self._feedback.login.isHidden():
            get_http_error_bus().inline_auth_changed.emit(self._ctx)

    def _change_page(self, offset: int) -> None:
        query = self._loaded_query or self._active_query
        if not self._project_id or query is None:
            return
        self._page_spin.setValue(query["page"] + offset)
        self.load_strings()

    def _update_paging_buttons(self, *, row_count: int | None) -> None:
        has_project = bool(self._project_id)
        query = self._loaded_query or self._active_query or self._query_options()
        self._pager.update_state(
            has_project=has_project, page=query["page"], page_size=query["page_size"], row_count=row_count
        )

    def _on_strings_loaded(self, strings: list):
        self._strings = strings
        if self._loaded_query is None:
            self._loaded_query = self._query_options()
        page = self._loaded_query["page"]
        self._update_paging_buttons(row_count=len(strings))
        if self._feedback.login.isHidden():
            self._query_status.setText(
                f"第 {page} 页 · 共 {len(strings)} 条" if strings else f"第 {page} 页没有匹配的词条"
            )
        populate_strings_table(self._table, strings, self._domain_brushes)

    def apply_domain_brushes(self, domain_brushes: DomainBrushes) -> None:
        """Refresh only visual roles; row items, selection and loaded strings stay intact."""

        self._domain_brushes = domain_brushes
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 3)
            payload = None if item is None else item.data(Qt.ItemDataRole.UserRole)
            stage = payload.get("stage", 0) if isinstance(payload, dict) else 0
            apply_stage_brush(self._table, row, stage, self._domain_brushes)
        self._table.viewport().update()

    def _on_selection_changed(self):
        rows = {i.row() for i in self._table.selectedItems()}
        is_admin = self._ctx.is_admin()
        self._batch_stage_btn.setEnabled(self._stage_actions.available())
        self._batch_del_btn.setEnabled(len(rows) >= 1 and is_admin)

    def _refresh_permissions(self):
        self._create_btn.setEnabled(bool(self._project_id) and self._ctx.is_admin())
        self._on_selection_changed()

    def _on_double_clicked(self, item: QTableWidgetItem):
        row = item.row()
        if not self._strings or row >= len(self._strings):
            return
        query = self._loaded_query or self._query_options()
        dlg = StringDetailDialog(
            self._strings,
            row,
            self._ctx,
            self._project_id,
            **query,
            parent=self,
            theme_view=self._theme_view,
            domain_brushes=self._domain_brushes,
        )
        dlg.strings_updated.connect(self.load_strings)
        dlg.exec()
        if dlg.was_modified():
            self.load_strings()

    def _batch_set_stage(self):
        self._stage_actions.run()

    def _batch_delete(self):
        pid = self._project_id
        rows = list({i.row() for i in self._table.selectedItems()})
        ids = [self._table.item(r, 0).data(Qt.ItemDataRole.UserRole).get("id") for r in rows]
        reply = confirm_cloud_removal(
            self,
            f"确定要删除选中的 {len(ids)} 条词条吗？",
            action_text="删除词条",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if pid != self._project_id:
            self._query_status.setText("项目已切换，未删除此前选择的词条。请重新选择词条。")
            return
        config = self._ctx.config

        def _delete():
            api = ParatranzStringsAPI(token=config.token, config=config)
            return api.batch_strings(pid, "delete", ids)

        w = ApiWorker(ParaTranzOperation(config, _delete))
        w.result.connect(lambda _: self.load_strings() if self._project_id == pid else None)
        w.error.connect(lambda e: QMessageBox.critical(self, "删除失败", e) if self._project_id == pid else None)
        w.start()
        self._workers.append(w)

    def _create_string(self):
        pid = self._project_id
        dlg = _CreateStringDialog(self._files, self)
        if not dlg.exec():
            return
        if pid != self._project_id:
            self._query_status.setText("项目已切换，未在当前项目创建词条。请重新填写。")
            return
        data = dlg.get_data()
        config = self._ctx.config

        def _create():
            api = ParatranzStringsAPI(token=config.token, config=config)
            return api.create_string(pid, data)

        w = ApiWorker(ParaTranzOperation(config, _create))
        w.result.connect(lambda _: self.load_strings() if self._project_id == pid else None)
        w.error.connect(lambda e: QMessageBox.critical(self, "创建失败", e) if self._project_id == pid else None)
        w.start()
        self._workers.append(w)
