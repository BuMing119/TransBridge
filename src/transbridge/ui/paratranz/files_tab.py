# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
FilesTab: 文件管理标签页，列表 + 文件详情 + 上传/更新/下载操作。
"""

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_files_api import ParatranzFilesAPI
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel, SemanticState
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ..workers import ApiWorker, ParaTranzOperation
from ._delete_confirmation import confirm_cloud_removal
from ._ui_primitives import (
    ParaTranzFooterBar,
    format_paratranz_timestamp,
    right_align_item,
    style_paratranz_button,
    style_paratranz_card_group,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)


def _fmt_pct(translated, total):
    if total:
        return f"{translated / total * 100:.0f}%"
    return "—"


class FilesTab(QWidget):
    file_activated = pyqtSignal(int)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._files: list[dict] = []
        self._project_id: int | None = None
        self._gen = 0
        self._context_gen = 0
        self._operation_gen = 0
        self._operation_busy = False
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)
        ctx.paratranz_permissions_changed.connect(lambda: self._update_buttons(self._selected_file() is not None))

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # 工具栏（默认仅保留刷新与上传新文件；选中项操作由选择条承担）
        toolbar = FilterFlowLayout()
        toolbar.setSpacing(6)
        self._refresh_btn = QPushButton("刷新")
        style_paratranz_button(self._refresh_btn)
        self._refresh_btn.clicked.connect(self.load_files)
        self._upload_btn = QPushButton("上传新文件")
        style_paratranz_button(self._upload_btn, SemanticState.PRIMARY)
        self._upload_btn.clicked.connect(self._upload_new)
        self._reupload_btn = QPushButton("更新原文")
        style_paratranz_button(self._reupload_btn)
        self._reupload_btn.clicked.connect(self._reupload)
        self._import_btn = QPushButton("导入译文")
        style_paratranz_button(self._import_btn)
        self._import_btn.clicked.connect(self._import_translation)
        self._download_btn = QPushButton("下载翻译")
        style_paratranz_button(self._download_btn)
        self._download_btn.clicked.connect(self._download_translation)
        self._delete_btn = QPushButton("删除文件")
        self._delete_btn.setAccessibleName("删除所选 ParaTranz 文件")
        style_paratranz_button(self._delete_btn, SemanticState.ERROR)
        self._delete_btn.clicked.connect(self._delete_file)

        for button in (self._refresh_btn, self._upload_btn):
            toolbar.addWidget(button)
        layout.addLayout(toolbar)

        # 主分割区
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setProperty("tbParaTranzSplitter", True)
        splitter.setChildrenCollapsible(False)

        # 上半：文件列表
        self._table = QTableWidget(0, 8)
        self._table.setHorizontalHeaderLabels([
            "文件名",
            "总词条",
            "已翻译",
            "有疑问",
            "已检查",
            "已审核",
            "进度",
            "最后修改",
        ])
        style_paratranz_table(
            self._table,
            fixed_widths={1: 72, 2: 72, 3: 68, 4: 72, 5: 72, 6: 64, 7: 108},
            stretch_columns=(0,),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setToolTip("双击文件可在词条页按该文件筛选")
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.itemDoubleClicked.connect(self._on_double_clicked)

        self._selection_bar = ParaTranzFooterBar(
            self._table, (self._reupload_btn, self._import_btn, self._download_btn, self._delete_btn), "已选文件操作"
        )
        splitter.addWidget(wrap_paratranz_table_surface(self._table, self))

        # 下半：文件详情
        self._detail_box = style_paratranz_card_group(QGroupBox("文件详情 · 选择文件查看详情"))
        detail_layout = QGridLayout(self._detail_box)
        detail_layout.setHorizontalSpacing(14)
        detail_layout.setVerticalSpacing(6)
        self._det_id = QLabel("—")
        self._det_hash = QLabel("—")
        self._det_words = QLabel("—")
        self._det_created = QLabel("—")
        self._det_updated = QLabel("—")

        def _muted(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setProperty("tbParaTranzMuted", True)
            return lbl

        detail_layout.addWidget(_muted("文件 ID:"), 0, 0)
        detail_layout.addWidget(self._det_id, 0, 1)
        detail_layout.addWidget(_muted("总词数:"), 0, 2)
        detail_layout.addWidget(self._det_words, 0, 3)
        detail_layout.addWidget(_muted("创建时间:"), 1, 0)
        detail_layout.addWidget(self._det_created, 1, 1)
        detail_layout.addWidget(_muted("更新时间:"), 1, 2)
        detail_layout.addWidget(self._det_updated, 1, 3)
        detail_layout.addWidget(_muted("原文 MD5:"), 2, 0)
        detail_layout.addWidget(self._det_hash, 2, 1, 1, 3)
        detail_layout.setColumnStretch(1, 1)
        detail_layout.setColumnStretch(3, 1)
        splitter.addWidget(self._detail_box)
        splitter.setSizes([460, 110])

        layout.addWidget(splitter, stretch=1)
        footer = QHBoxLayout()
        self._progress_slot = QWidget()
        policy = self._progress_slot.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._progress_slot.setSizePolicy(policy)
        progress_row = QHBoxLayout(self._progress_slot)
        progress_row.setContentsMargins(0, 0, 0, 0)
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 0)  # 不确定模式
        ComponentStyle.apply_static(self._progress_bar, ComponentKind.PROGRESS)
        self._progress_bar.hide()
        self._progress_lbl = ElidedLabel("")
        self._progress_lbl.setProperty("tbParaTranzMuted", True)
        self._progress_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._progress_lbl.hide()
        progress_row.addWidget(self._progress_bar, stretch=1)
        progress_row.addWidget(self._progress_lbl, stretch=2)
        for widget in (self._progress_lbl, self._progress_bar):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        self._progress_slot.hide()
        footer.addWidget(self._progress_slot, 1)
        footer.addWidget(self._selection_bar.footer(self), 2)
        layout.addLayout(footer)

        self._update_buttons(False)

    def _update_buttons(self, has_selection: bool):
        if self._operation_busy:
            self._set_op_buttons_enabled(False)
            return
        is_admin = self._ctx.is_admin()
        self._upload_btn.setEnabled(bool(self._project_id) and is_admin)
        self._reupload_btn.setEnabled(has_selection and is_admin)
        self._import_btn.setEnabled(has_selection and is_admin)
        self._download_btn.setEnabled(has_selection)
        self._delete_btn.setEnabled(has_selection and is_admin)

    def _on_project_changed(self, project: dict | None):
        self._gen += 1
        self._context_gen += 1
        self._operation_gen += 1
        self._project_id = project.get("id") if project else None
        self._files = []
        self._table.setRowCount(0)
        self._hide_progress()
        self._on_selection_changed()
        if self._project_id:
            self.load_files()

    def load_files(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        self._gen += 1
        gen = self._gen

        def _fetch():
            api = ParatranzFilesAPI(token=config.token, config=config)
            data = api.list_files(pid)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                for k in ("data", "results"):
                    if isinstance(data.get(k), list):
                        return data[k]
            return []

        def _on_done(files):
            if self._gen != gen:
                return
            self._on_files_loaded(files)

        w = ApiWorker(ParaTranzOperation(config, _fetch))
        w.result.connect(_on_done)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "加载失败", f"{e}\n可用“刷新”重新加载。") if self._gen == gen else None
        )
        w.start()
        self._workers.append(w)

    def _on_files_loaded(self, files: list):
        self._files = files
        self._table.setRowCount(len(files))
        for row, f in enumerate(files):
            total = f.get("total", 0)
            translated = f.get("translated", 0)
            cells = [
                f.get("name", ""),
                str(total),
                str(translated),
                str(f.get("disputed", 0)),
                str(f.get("checked", 0)),
                str(f.get("reviewed", 0)),
                _fmt_pct(translated, total),
                f.get("modifiedAt", "")[:10] if f.get("modifiedAt") else "—",
            ]
            for col, val in enumerate(cells):
                item = right_align_item(val) if 1 <= col <= 6 else QTableWidgetItem(val)
                item.setData(Qt.ItemDataRole.UserRole, f)
                self._table.setItem(row, col, item)
        self._on_selection_changed()

    def _selected_file(self) -> dict | None:
        rows = self._table.selectedItems()
        if not rows:
            return None
        return rows[0].data(Qt.ItemDataRole.UserRole)

    def file_name(self, file_id: int) -> str:
        return next((f["name"] for f in self._files if f.get("id") == file_id and f.get("name")), str(file_id))

    def _on_double_clicked(self, item: QTableWidgetItem) -> None:
        file_data = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(file_data, dict):
            file_data = self._selected_file()
        file_id = file_data.get("id") if isinstance(file_data, dict) else None
        if isinstance(file_id, int) and not isinstance(file_id, bool):
            self.file_activated.emit(file_id)

    def _on_selection_changed(self):
        f = self._selected_file()
        self._update_buttons(f is not None)
        self._selection_bar.update_selection(1 if f is not None else 0, label="已选 1 个文件")
        if f:
            self._detail_box.setTitle("文件详情")
            self._det_id.setText(str(f.get("id", "—")))
            self._det_hash.setText(f.get("hash", "—") or "—")
            self._det_words.setText(str(f.get("words", "—")))
            self._det_created.setText(format_paratranz_timestamp(f.get("createdAt")))
            self._det_updated.setText(format_paratranz_timestamp(f.get("updatedAt")))
        else:
            self._detail_box.setTitle("文件详情 · 选择文件查看详情")
            for label in (self._det_id, self._det_hash, self._det_words, self._det_created, self._det_updated):
                label.setText("—")

    def _show_progress(self, msg: str):
        self._operation_busy = True
        self._progress_lbl.set_full_text(msg)
        self._progress_lbl.setToolTip(msg)
        self._progress_slot.show()
        self._progress_bar.show()
        self._progress_lbl.show()
        self._set_op_buttons_enabled(False)

    def _hide_progress(self):
        self._operation_busy = False
        self._progress_bar.hide()
        self._progress_lbl.hide()
        self._progress_slot.hide()
        self._progress_lbl.set_full_text("")
        self._progress_lbl.setToolTip("")
        f = self._selected_file()
        self._update_buttons(f is not None)

    def _set_op_buttons_enabled(self, enabled: bool):
        for btn in (self._upload_btn, self._reupload_btn, self._import_btn, self._download_btn, self._delete_btn):
            btn.setEnabled(enabled)

    def _run_file_op(
        self, fn, *, progress_msg: str, success_msg: str, error_title: str, write_target="", on_success=None
    ):
        self._operation_gen += 1
        operation_gen = self._operation_gen
        self._show_progress(progress_msg)

        def _on_done(result):
            if self._operation_gen != operation_gen:
                return
            self._hide_progress()
            QMessageBox.information(self, "成功", success_msg)
            if on_success and self._operation_gen == operation_gen:
                on_success(result)

        def _on_error(e):
            if self._operation_gen != operation_gen:
                return
            self._hide_progress()
            QMessageBox.critical(self, error_title, e)

        def _auth_failed(_):
            if self._operation_gen == operation_gen:
                self._hide_progress()

        w = ApiWorker(ParaTranzOperation(self._ctx.config, fn, _auth_failed, write_target=write_target))
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _upload_new(self):
        pid, context_gen = self._project_id, self._context_gen
        path, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if not path or self._context_gen != context_gen:
            return
        config = self._ctx.config

        def _upload():
            api = ParatranzFilesAPI(token=config.token, config=config)
            return api.upload_file(pid, path)

        self._run_file_op(
            _upload,
            progress_msg="正在上传文件…",
            success_msg="文件已上传",
            error_title="上传文件",
            write_target="文件是否已上传",
            on_success=lambda _: self.load_files(),
        )

    def _reupload(self):
        pid, context_gen = self._project_id, self._context_gen
        f = self._selected_file()
        if not f:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择新原文文件")
        if not path or self._context_gen != context_gen:
            return
        config = self._ctx.config
        fid = f.get("id")

        def _reupload():
            api = ParatranzFilesAPI(token=config.token, config=config)
            return api.reupload_file(pid, fid, path)

        self._run_file_op(
            _reupload,
            progress_msg="正在更新原文…",
            success_msg="原文已更新",
            error_title="更新原文",
            write_target="原文是否已更新",
            on_success=lambda _: self.load_files(),
        )

    def _import_translation(self):
        pid, context_gen = self._project_id, self._context_gen
        f = self._selected_file()
        if not f:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择译文文件")
        if not path or self._context_gen != context_gen:
            return
        config = self._ctx.config
        fid = f.get("id")

        def _import():
            api = ParatranzFilesAPI(token=config.token, config=config)
            return api.update_file_translation(pid, fid, path)

        self._run_file_op(
            _import,
            progress_msg="正在导入译文…",
            success_msg="译文已导入",
            error_title="导入译文",
            write_target="译文是否已导入",
            on_success=lambda _: self.load_files(),
        )

    def _download_translation(self):
        pid, context_gen = self._project_id, self._context_gen
        f = self._selected_file()
        if not f:
            return
        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存译文文件", f.get("name", "translation") + ".json", "JSON 文件 (*.json)"
        )
        if not save_path or self._context_gen != context_gen:
            return
        config = self._ctx.config
        fid = f.get("id")

        def _download():
            import json

            api = ParatranzFilesAPI(token=config.token, config=config)
            data = api.get_file_translation(pid, fid)
            Path(save_path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            return save_path

        self._run_file_op(
            _download,
            progress_msg="正在下载翻译数据…",
            success_msg=f"已保存至：{save_path}",
            error_title="下载失败",
        )

    def _delete_file(self):
        pid, context_gen = self._project_id, self._context_gen
        f = self._selected_file()
        if not f:
            return
        reply = confirm_cloud_removal(
            self,
            f"确定要删除文件「{f.get('name', '')}」吗？",
            action_text="删除文件",
        )
        if reply != QMessageBox.StandardButton.Yes or self._context_gen != context_gen:
            return
        config = self._ctx.config
        fid = f.get("id")

        def _delete():
            api = ParatranzFilesAPI(token=config.token, config=config)
            return api.delete_file(pid, fid)

        self._run_file_op(
            _delete,
            progress_msg="正在删除文件…",
            success_msg="文件已删除",
            error_title="删除文件",
            write_target="文件是否已删除",
            on_success=lambda _: self.load_files(),
        )
