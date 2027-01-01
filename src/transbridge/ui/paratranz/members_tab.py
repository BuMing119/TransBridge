# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
MembersTab: 成员管理标签页。
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.paratranz.api.paratranz_members_api import ParatranzMembersAPI
from transbridge.ui.foundation.components import SemanticState

from ..workers import ApiWorker, ParaTranzOperation
from ._delete_confirmation import confirm_cloud_removal
from ._ui_primitives import (
    ParaTranzSelectionBar,
    right_align_item,
    style_paratranz_button,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)

_PERM_LABELS = {1: "翻译者", 2: "校对者", 3: "管理员", 4: "所有者"}


def _extract_list(data) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("data", "results", "items"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


class MembersTab(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._project_id: int | None = None
        self._gen = 0
        self._context_gen = 0
        self._init_ui()
        ctx.project_selected.connect(self._on_project_changed)
        ctx.paratranz_permissions_changed.connect(self._refresh_permissions)
        self._refresh_permissions()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        toolbar = QHBoxLayout()
        self._refresh_btn = QPushButton("刷新")
        style_paratranz_button(self._refresh_btn)
        self._refresh_btn.clicked.connect(self.load_members)
        self._add_btn = QPushButton("添加成员")
        style_paratranz_button(self._add_btn, SemanticState.PRIMARY)
        self._add_btn.clicked.connect(self._add_member)
        self._remove_btn = QPushButton("移除成员")
        self._remove_btn.setAccessibleName("移除所选 ParaTranz 成员")
        style_paratranz_button(self._remove_btn, SemanticState.ERROR)
        self._remove_btn.clicked.connect(self._remove_member)
        self._remove_btn.setEnabled(False)
        for btn in (self._refresh_btn, self._add_btn):
            toolbar.addWidget(btn)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(["昵称", "用户名", "权限", "PP 贡献", "翻译数", "编辑数", "备注"])
        style_paratranz_table(
            self._table,
            fixed_widths={0: 150, 1: 140, 2: 88, 3: 90, 4: 80, 5: 80},
            stretch_columns=(6,),
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)

        self._selection_bar = ParaTranzSelectionBar(
            self,
            actions=(self._remove_btn,),
            on_clear=self._table.clearSelection,
            accessible_name="已选成员操作",
        )
        layout.addWidget(self._selection_bar)
        layout.addWidget(wrap_paratranz_table_surface(self._table, self), stretch=1)

    def _on_project_changed(self, project):
        self._gen += 1
        self._context_gen += 1
        self._project_id = project.get("id") if project else None
        self._table.setRowCount(0)
        self._refresh_permissions()
        if self._project_id:
            self.load_members()

    def load_members(self):
        if not self._project_id:
            return
        config = self._ctx.config
        pid = self._project_id
        self._gen += 1
        gen = self._gen

        def _fetch():
            api = ParatranzMembersAPI(token=config.token, config=config)
            return _extract_list(api.list_members(pid))

        def _on_done(members):
            if self._gen != gen:
                return
            # 缓存到 project dict 以供权限判断使用
            self._ctx.update_paratranz_members(pid, members)
            self._fill_table(members)

        w = ApiWorker(ParaTranzOperation(config, _fetch))
        w.result.connect(_on_done)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "加载失败", f"{e}\n可用“刷新”重新加载。") if self._gen == gen else None
        )
        w.start()
        self._workers.append(w)

    def _on_selection_changed(self):
        has_selection = bool(self._table.selectedItems())
        self._remove_btn.setEnabled(has_selection and self._ctx.is_admin())
        self._selection_bar.update_selection(1 if has_selection else 0, label="已选 1 名成员")

    def _refresh_permissions(self):
        allowed = bool(self._project_id) and self._ctx.is_admin()
        self._add_btn.setEnabled(allowed)
        self._on_selection_changed()

    def _fill_table(self, members: list):
        self._table.setRowCount(len(members))
        for row, m in enumerate(members):
            user = m.get("user") or {}
            perm = m.get("permission", 1)
            cells = [
                user.get("nickname", "—") if isinstance(user, dict) else "—",
                user.get("username", "—") if isinstance(user, dict) else "—",
                _PERM_LABELS.get(perm, str(perm)),
                str(m.get("totalPoints", "—")),
                str(m.get("translated", "—")),
                str(m.get("edited", "—")),
                m.get("note", "") or "",
            ]
            for col, val in enumerate(cells):
                item = right_align_item(val) if col in (3, 4, 5) else QTableWidgetItem(val)
                item.setData(Qt.ItemDataRole.UserRole, m)
                self._table.setItem(row, col, item)
        self._on_selection_changed()

    def _selected_member(self) -> dict | None:
        rows = self._table.selectedItems()
        return rows[0].data(Qt.ItemDataRole.UserRole) if rows else None

    def _add_member(self):
        pid, context_gen = self._project_id, self._context_gen
        dlg = QDialog(self)
        dlg.setWindowTitle("添加成员")
        layout = QFormLayout(dlg)
        uid_input = QLineEdit()
        uid_input.setPlaceholderText("用户 ID（整数）")
        style_paratranz_input(uid_input)
        perm_combo = QComboBox()
        for val, name in _PERM_LABELS.items():
            if val < 4:
                perm_combo.addItem(name, val)
        style_paratranz_input(perm_combo)
        layout.addRow("用户 ID *", uid_input)
        layout.addRow("权限", perm_combo)
        btn_row = QHBoxLayout()
        ok_btn = QPushButton("添加")
        style_paratranz_button(ok_btn, SemanticState.PRIMARY)
        cancel_btn = QPushButton("取消")
        style_paratranz_button(cancel_btn)
        btn_row.addStretch()
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addRow(btn_row)
        uid = None

        def _validate():
            nonlocal uid
            try:
                uid = int(uid_input.text().strip())
            except ValueError:
                QMessageBox.warning(dlg, "输入错误", "用户 ID 必须是整数")
                uid_input.setFocus()
                uid_input.selectAll()
                return
            dlg.accept()

        ok_btn.clicked.connect(_validate)
        cancel_btn.clicked.connect(dlg.reject)
        if not dlg.exec() or self._context_gen != context_gen:
            return
        perm = perm_combo.currentData()
        config = self._ctx.config

        def _add():
            api = ParatranzMembersAPI(token=config.token, config=config)
            return api.add_member(pid, uid, perm)

        w = ApiWorker(ParaTranzOperation(config, _add, write_target="成员是否已添加"))
        w.result.connect(lambda _: self.load_members() if self._context_gen == context_gen else None)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "添加成员", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)

    def _remove_member(self):
        pid, context_gen = self._project_id, self._context_gen
        m = self._selected_member()
        if not m:
            return
        user = m.get("user") or {}
        name = user.get("nickname", str(m.get("uid", ""))) if isinstance(user, dict) else ""
        reply = confirm_cloud_removal(
            self,
            f"确定要移除成员「{name}」吗？",
            action_text="移除成员",
            title="确认移除",
        )
        if reply != QMessageBox.StandardButton.Yes or self._context_gen != context_gen:
            return
        config = self._ctx.config
        member_id = m.get("id")

        def _remove():
            api = ParatranzMembersAPI(token=config.token, config=config)
            return api.delete_member(pid, member_id)

        w = ApiWorker(ParaTranzOperation(config, _remove, write_target="成员是否已移除"))
        w.result.connect(lambda _: self.load_members() if self._context_gen == context_gen else None)
        w.error.connect(
            lambda e: QMessageBox.warning(self, "移除成员", e) if self._context_gen == context_gen else None
        )
        w.start()
        self._workers.append(w)
