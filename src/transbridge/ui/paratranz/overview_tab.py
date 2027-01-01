# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
OverviewTab: 项目概览标签页，展示基本信息与翻译进度统计。
"""

from contextlib import closing
from copy import copy

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.paratranz.api.paratranz_files_api import ParatranzFilesAPI
from transbridge.paratranz.api.paratranz_project_api import ParatranzProjectAPI
from transbridge.paratranz.service import ParaTranzService
from transbridge.ui.foundation.components import ElidedLabel, SemanticState
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.components.translation_progress_legend import TranslationProgressLegend
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from ..workers import ApiWorker, ParaTranzOperation
from ._delete_confirmation import confirm_cloud_removal
from ._ui_primitives import SegmentedOverviewProgressBar, style_paratranz_button
from .project_dialogs import EditProjectDialog


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


_PRIVACY_LABELS = {"public": "公开", "internal": "内部", "private": "私密"}
_REVIEW_LABELS = {0: "无须校对", 1: "一次校对", 2: "二次校对"}
_JOIN_LABELS = {0: "公开加入", 1: "申请加入", 2: "测试加入", 3: "私密"}


class OverviewTab(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._gen = 0
        self._context_gen = 0
        self._init_ui()
        ctx.project_selected.connect(self.set_project)
        ctx.paratranz_permissions_changed.connect(self._refresh_permissions)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # 顶部 Hero 摘要卡片
        hero_card = QFrame(self)
        hero_card.setProperty("tbParaTranzCard", True)
        hero_layout = QVBoxLayout(hero_card)
        hero_layout.setContentsMargins(16, 14, 16, 14)
        hero_layout.setSpacing(10)

        hero_header = QHBoxLayout()
        hero_header.setSpacing(8)
        self._lbl_name = ElidedLabel("—")
        self._lbl_name.setTextFormat(Qt.TextFormat.PlainText)
        self._lbl_name.setProperty("tbParaTranzHeading", True)
        name_font = QFont(self._lbl_name.font())
        name_font.setPointSizeF(max(12.0, name_font.pointSizeF() + 2.5))
        name_font.setWeight(QFont.Weight.DemiBold)
        self._lbl_name.setFont(name_font)
        hero_header.addWidget(self._lbl_name, 1)

        self._edit_btn = QPushButton("编辑项目信息")
        style_paratranz_button(self._edit_btn)
        self._edit_btn.clicked.connect(self._edit_project)
        self._del_btn = QPushButton("删除项目")
        self._del_btn.setAccessibleName("删除当前 ParaTranz 项目")
        style_paratranz_button(self._del_btn, SemanticState.ERROR)
        self._del_btn.clicked.connect(self._delete_project)
        hero_header.addWidget(self._edit_btn)
        hero_header.addWidget(self._del_btn)
        hero_layout.addLayout(hero_header)

        meta_flow = FilterFlowLayout()
        meta_flow.setSpacing(6)
        self._lbl_game = QLabel("—")
        self._lbl_privacy = QLabel("—")
        self._lbl_review = QLabel("—")
        self._lbl_join = QLabel("—")
        self._lbl_members = QLabel("—")
        for prefix, value_lbl in (
            ("游戏", self._lbl_game),
            ("隐私", self._lbl_privacy),
            ("校对", self._lbl_review),
            ("加入", self._lbl_join),
            ("成员", self._lbl_members),
        ):
            chip = QFrame(hero_card)
            value_lbl.setTextFormat(Qt.TextFormat.PlainText)
            chip.setProperty("tbParaTranzChip", True)
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(8, 2, 8, 2)
            chip_layout.setSpacing(4)
            prefix_lbl = QLabel(f"{prefix}:", chip)
            prefix_lbl.setProperty("tbParaTranzMuted", True)
            chip_layout.addWidget(prefix_lbl)
            chip_layout.addWidget(value_lbl)
            meta_flow.addWidget(chip)
        hero_layout.addLayout(meta_flow)

        self._lbl_desc = QLabel("—")
        self._lbl_desc.setTextFormat(Qt.TextFormat.PlainText)
        self._lbl_desc.setProperty("tbParaTranzMuted", True)
        self._lbl_desc.setWordWrap(True)
        hero_layout.addWidget(self._lbl_desc)
        layout.addWidget(hero_card)

        # 翻译进度卡片
        prog_card = QFrame(self)
        prog_card.setProperty("tbParaTranzCard", True)
        prog_layout = QVBoxLayout(prog_card)
        prog_layout.setContentsMargins(16, 14, 16, 14)
        prog_layout.setSpacing(10)

        prog_header = QHBoxLayout()
        prog_title = QLabel("翻译进度", prog_card)
        prog_title.setProperty("tbParaTranzHeading", True)
        self._prog_summary_lbl = ElidedLabel("请先选择项目", prog_card)
        self._prog_summary_lbl.setProperty("tbParaTranzMuted", True)
        self._prog_summary_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        prog_header.addWidget(prog_title)
        prog_header.addWidget(self._prog_summary_lbl, 1)
        prog_layout.addLayout(prog_header)

        self._prog_bar = SegmentedOverviewProgressBar(prog_card)
        prog_layout.addWidget(self._prog_bar)

        self._prog_legend = TranslationProgressLegend(prog_card)
        self._prog_legend.refresh_palette(self.palette())
        prog_layout.addWidget(self._prog_legend)

        stats_grid = QHBoxLayout()
        stats_grid.setSpacing(8)
        self._stat_labels: dict[str, QLabel] = {}
        self._stat_pct_labels: dict[str, QLabel] = {}
        for key, text in (
            ("total", "总词条"),
            ("translated", "已翻译"),
            ("disputed", "有疑问"),
            ("checked", "已检查"),
            ("reviewed", "已审核"),
        ):
            tile = QFrame(prog_card)
            tile.setProperty("tbParaTranzKpiTile", True)
            col = QVBoxLayout(tile)
            col.setContentsMargins(10, 10, 10, 10)
            col.setSpacing(2)
            col.setAlignment(Qt.AlignmentFlag.AlignHCenter)

            val_lbl = QLabel("—", tile)
            val_lbl.setProperty("tbParaTranzKpiValue", True)
            val_font = QFont(val_lbl.font())
            val_font.setPointSizeF(max(13.0, val_font.pointSizeF() + 3.0))
            val_lbl.setFont(val_font)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            pct_lbl = QLabel("—", tile)
            pct_lbl.setProperty("tbParaTranzMuted", True)
            pct_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            name_lbl = QLabel(text, tile)
            name_lbl.setProperty("tbParaTranzMuted", True)
            name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption_font = QFont(name_lbl.font())
            caption_font.setPointSizeF(max(8.0, caption_font.pointSizeF() - 1.0))
            pct_lbl.setFont(caption_font)
            name_lbl.setFont(caption_font)

            col.addWidget(val_lbl)
            col.addWidget(pct_lbl)
            col.addWidget(name_lbl)
            stats_grid.addWidget(tile, 1)
            self._stat_labels[key] = val_lbl
            self._stat_pct_labels[key] = pct_lbl

        prog_layout.addLayout(stats_grid)
        layout.addWidget(prog_card)

        layout.addStretch()

        self._set_empty()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if hasattr(self, "_prog_legend"):
                self._prog_legend.refresh_palette(self.palette())

    def _set_progress_message(self, message: str) -> None:
        self._prog_bar.setFormat(message)
        self._prog_summary_lbl.set_full_text(message)
        self._prog_summary_lbl.setToolTip(message)

    def _set_empty(self):
        self._show_project_name("")
        for lbl in (
            self._lbl_desc,
            self._lbl_game,
            self._lbl_privacy,
            self._lbl_review,
            self._lbl_join,
            self._lbl_members,
        ):
            lbl.setText("—")
            lbl.setToolTip("")
        self._prog_bar.clear_counts()
        self._set_progress_message("请先选择项目")
        for lbl in self._stat_labels.values():
            lbl.setText("—")
        for lbl in self._stat_pct_labels.values():
            lbl.setText("—")
        self._edit_btn.setVisible(False)
        self._del_btn.setVisible(False)

    def set_project(self, project: dict | None):
        self._gen += 1
        self._context_gen += 1
        if not project:
            self._set_empty()
            return

        p = project
        self._show_project_name(str(p.get("name") or ""))
        self._lbl_desc.setText(p.get("desc") or p.get("description") or "—")
        self._lbl_game.setText(p.get("game") or "—")
        self._lbl_review.setText(_REVIEW_LABELS.get(p.get("reviewMode", 0), "—"))
        self._lbl_join.setText(_JOIN_LABELS.get(p.get("joinMode", 0), "—"))
        visibility, count = ParaTranzProject.overview_fields(p)
        self._show_overview_fields(visibility, count)
        project_id = p.get("id")
        if type(project_id) is int and project_id > 0 and (visibility is None or count is None):
            self._load_missing_details(project_id, visibility, count)

        self._refresh_permissions()

        self._load_progress(p.get("id"))

    def _show_project_name(self, name):
        self._lbl_name.set_full_text(name or "—")
        self._lbl_name.setToolTip(literal_tooltip(name))
        self._lbl_name.setAccessibleDescription(name)

    def _show_overview_fields(self, visibility, count):
        self._lbl_privacy.setText(_PRIVACY_LABELS.get(visibility, "—"))
        self._lbl_members.setText("—" if count is None else str(count))
        self._lbl_privacy.setToolTip("")
        self._lbl_members.setToolTip("")

    def _load_missing_details(self, project_id, visibility, count):
        config = self._ctx.config
        snapshot = config.copy_for_execution() if hasattr(config, "copy_for_execution") else copy(config)
        generation = self._context_gen

        def current():
            return (
                generation == self._context_gen
                and self._ctx.config is config
                and getattr(snapshot, "config_revision", None) == getattr(config, "config_revision", None)
            )

        def fetch():
            with closing(ParaTranzService.from_config(snapshot)) as service:
                return service.get_project(project_id)

        def show(details):
            if current():
                self._show_project_name(details.name)
                self._show_overview_fields(
                    details.visibility or visibility,
                    details.member_count if details.member_count is not None else count,
                )

        def failed(message):
            if current():
                for field, label in ((visibility, self._lbl_privacy), (count, self._lbl_members)):
                    if field is None:
                        label.setToolTip(f"无法读取项目详情：{message}")

        worker = ApiWorker(ParaTranzOperation(config, fetch, failed))
        worker.result.connect(show)
        worker.error.connect(failed)
        worker.finished.connect(lambda: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _load_progress(self, project_id):
        if not project_id:
            return
        config = self._ctx.config
        self._gen += 1
        gen = self._gen

        self._set_progress_message("加载中…")
        self._prog_bar.clear_counts()
        for lbl in self._stat_labels.values():
            lbl.setText("…")
        for lbl in self._stat_pct_labels.values():
            lbl.setText("…")

        def _fetch():
            api = ParatranzFilesAPI(token=config.token, config=config)
            return _extract_list(api.list_files(project_id))

        def _on_files(files: list):
            if self._gen != gen:
                return
            total = sum(f.get("total", 0) for f in files)
            translated = sum(f.get("translated", 0) for f in files)
            disputed = sum(f.get("disputed", 0) for f in files)
            checked = sum(f.get("checked", 0) for f in files)
            reviewed = sum(f.get("reviewed", 0) for f in files)

            if total > 0:
                pct = int(translated / total * 100)
                self._prog_bar.set_counts(total, translated, checked, disputed)
                self._set_progress_message(f"{pct}%  （已翻译 {translated} / 共 {total}）")
            else:
                self._prog_bar.clear_counts()
                self._set_progress_message("暂无数据")

            def _pct(n, t):
                return f"{int(n / t * 100)}%" if t > 0 else "—"

            self._stat_labels["total"].setText(str(total))
            self._stat_pct_labels["total"].setText("100%" if total > 0 else "—")
            for key, count in (
                ("translated", translated),
                ("disputed", disputed),
                ("checked", checked),
                ("reviewed", reviewed),
            ):
                self._stat_labels[key].setText(str(count))
                self._stat_pct_labels[key].setText(_pct(count, total))

        def _on_error(message):
            if self._gen != gen:
                return
            self._prog_bar.clear_counts()
            self._set_progress_message(f"加载失败：{message}")
            for lbl in self._stat_labels.values():
                lbl.setText("—")
            for lbl in self._stat_pct_labels.values():
                lbl.setText("—")

        w = ApiWorker(ParaTranzOperation(config, _fetch, _on_error))
        w.result.connect(_on_files)
        w.error.connect(_on_error)
        w.start()
        self._workers.append(w)

    def _refresh_permissions(self):
        is_admin = self._ctx.is_admin()
        self._edit_btn.setVisible(is_admin)
        self._del_btn.setVisible(is_admin)

    def _edit_project(self):
        context_gen = self._context_gen
        project = self._ctx.current_project
        if not project:
            return

        dlg = EditProjectDialog(project, self)
        if not dlg.exec() or self._context_gen != context_gen:
            return

        data = dlg.get_data()
        config = self._ctx.config
        project_id = project.get("id")

        def _update():
            api = ParatranzProjectAPI(token=config.token, config=config)
            return api.update_project(project_id, data)

        def _on_done(updated: dict):
            if self._context_gen != context_gen:
                return
            # 合并更新字段到上下文中的项目对象（API 可能返回 None）
            merged = {**project, **updated} if isinstance(updated, dict) else {**project, **data}
            self._ctx.current_project = merged
            QMessageBox.information(self, "成功", "项目信息已更新")

        w = ApiWorker(ParaTranzOperation(config, _update, write_target="项目是否已更新"))
        w.result.connect(_on_done)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "更新项目", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)

    def _delete_project(self):
        context_gen = self._context_gen
        project = self._ctx.current_project
        if not project:
            return
        reply = confirm_cloud_removal(
            self,
            f"确定要删除项目「{project.get('name', '')}」吗？此操作不可撤销！",
            action_text="删除项目",
        )
        if reply != QMessageBox.StandardButton.Yes or self._context_gen != context_gen:
            return

        config = self._ctx.config
        project_id = project.get("id")

        def _delete():
            api = ParatranzProjectAPI(token=config.token, config=config)
            return api.delete_project(project_id)

        def _on_done(_):
            if self._context_gen != context_gen:
                self._ctx.project_list_changed.emit()
                return
            self._ctx.current_project = None
            self._ctx.project_list_changed.emit()
            QMessageBox.information(self, "成功", "项目已删除")

        w = ApiWorker(ParaTranzOperation(config, _delete, write_target="项目是否已删除"))
        w.result.connect(_on_done)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "删除项目", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)
