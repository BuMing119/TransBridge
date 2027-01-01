# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
UserInfoDialog: 当前用户信息查看与编辑对话框。
"""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from transbridge.paratranz.api.paratranz_user_api import ParatranzUserAPI
from transbridge.ui.foundation.components import SemanticState

from ..workers import ApiWorker, ParaTranzOperation
from ._ui_primitives import (
    style_paratranz_button,
    style_paratranz_card_group,
    style_paratranz_input,
    style_paratranz_table,
    wrap_paratranz_table_surface,
)


class UserInfoDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._workers: list[ApiWorker] = []
        self._user: dict | None = ctx.current_user
        self.setWindowTitle("我的信息")
        self.setMinimumSize(500, 480)
        self._init_ui()
        if self._user and self._user.get("id"):
            self._load_full_user()

    def _init_ui(self):
        layout = QVBoxLayout(self)

        # 基本信息
        info_box = style_paratranz_card_group(QGroupBox("用户信息"))
        form = QFormLayout(info_box)

        self._lbl_username = QLabel("—")
        self._lbl_username.setTextFormat(Qt.TextFormat.PlainText)
        self._lbl_username.setWordWrap(True)
        self._lbl_credit = QLabel("—")
        self._lbl_stats = QLabel("—")
        form.addRow("用户名:", self._lbl_username)
        form.addRow("信用值:", self._lbl_credit)
        form.addRow("翻译/编辑/审核:", self._lbl_stats)
        layout.addWidget(info_box)

        # 可编辑字段
        edit_box = style_paratranz_card_group(QGroupBox("编辑资料"))
        edit_form = QFormLayout(edit_box)
        self._nickname_input = QLineEdit()
        self._bio_input = QLineEdit()
        self._bio_input.setPlaceholderText("最长 140 字符")
        self._avatar_input = QLineEdit()
        self._avatar_input.setPlaceholderText("头像 URL（可选）")
        self._profile_inputs = {
            "nickname": self._nickname_input,
            "bio": self._bio_input,
            "avatar": self._avatar_input,
        }
        self._profile_preedit: set[QLineEdit] = set()
        for editor in self._profile_inputs.values():
            style_paratranz_input(editor)
            editor.installEventFilter(self)
        edit_form.addRow("昵称:", self._nickname_input)
        edit_form.addRow("个人介绍:", self._bio_input)
        edit_form.addRow("头像 URL:", self._avatar_input)
        layout.addWidget(edit_box)

        # 近期动态
        self._activity_label = QLabel("近期动态")
        self._activity_label.setWordWrap(True)
        layout.addWidget(self._activity_label)
        self._activity_table = QTableWidget(0, 3)
        self._activity_table.setHorizontalHeaderLabels(["时间", "项目 ID", "词条 ID"])
        style_paratranz_table(self._activity_table, fixed_widths={0: 140, 1: 110}, stretch_columns=(2,))
        self._activity_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(wrap_paratranz_table_surface(self._activity_table, self), 1)

        # 按钮
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        save_btn = QPushButton("保存资料")
        style_paratranz_button(save_btn, SemanticState.PRIMARY)
        save_btn.clicked.connect(self._save_profile)
        close_btn = QPushButton("关闭")
        style_paratranz_button(close_btn)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(save_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        # 填充当前已知数据
        if self._user:
            self._fill(self._user)

    def _fill(self, user: dict, *, edit_baseline: dict[str, str] | None = None):
        self._lbl_username.setText(user.get("username", "—"))
        credit = user.get("credit", "—")
        credit_text = f"{credit}（账户受限）" if isinstance(credit, (int, float)) and credit < 0 else str(credit)
        self._lbl_credit.setText(credit_text)
        t = user.get("translated", 0)
        e = user.get("edited", 0)
        r = user.get("reviewed", 0)
        self._lbl_stats.setText(f"{t} / {e} / {r}")
        for field, editor in self._profile_inputs.items():
            value = user.get(field, "") or ""
            if (
                editor.text() != value
                and editor not in self._profile_preedit
                and (edit_baseline is None or editor.text() == edit_baseline[field])
            ):
                editor.setText(value)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.InputMethod:
            if event.preeditString():
                self._profile_preedit.add(watched)
            else:
                self._profile_preedit.discard(watched)
        return super().eventFilter(watched, event)

    def _load_full_user(self):
        uid = self._user.get("id")
        if not uid:
            return
        config = self._ctx.config
        edit_baseline = {field: editor.text() for field, editor in self._profile_inputs.items()}

        def _fetch():
            api = ParatranzUserAPI(token=config.token, config=config)
            user = api.get_user(uid)
            activities = api.get_user_activities(uid, page_size=20)
            return user, activities

        def _on_done(result):
            user, activities = result
            if user:
                self._user = user
                self._fill(user, edit_baseline=edit_baseline)
            acts = activities if isinstance(activities, list) else []
            self._activity_table.setRowCount(len(acts))
            for row, act in enumerate(acts):
                cells = [
                    str(act.get("createdAt", ""))[:10],
                    str(act.get("projectId", "—")),
                    str(act.get("stringId", "—")),
                ]
                for col, val in enumerate(cells):
                    self._activity_table.setItem(row, col, QTableWidgetItem(val))

        w = ApiWorker(ParaTranzOperation(config, _fetch))
        w.result.connect(_on_done)
        w.error.connect(lambda error: self._activity_label.setText(f"未能更新资料和近期动态。{error}"))
        w.start()
        self._workers.append(w)

    def _save_profile(self):
        uid = (self._user or {}).get("id")
        if not uid:
            QMessageBox.warning(self, "提示", "无法获取用户 ID，无法保存")
            return
        data = {
            "nickname": self._nickname_input.text().strip() or None,
            "bio": self._bio_input.text().strip() or None,
            "avatar": self._avatar_input.text().strip() or None,
        }
        data = {k: v for k, v in data.items() if v is not None}
        config = self._ctx.config

        def _save():
            api = ParatranzUserAPI(token=config.token, config=config)
            return api.update_user(uid, data)

        def _on_done(user):
            if user:
                self._ctx.current_user = user
            QMessageBox.information(self, "成功", "资料已保存")

        w = ApiWorker(ParaTranzOperation(config, _save, write_target="资料是否已保存"))
        w.result.connect(_on_done)
        w.error.connect(lambda e: QMessageBox.warning(self, "保存资料", e))
        w.start()
        self._workers.append(w)
