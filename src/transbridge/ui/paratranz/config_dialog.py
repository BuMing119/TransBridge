# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Independently usable ParaTranz configuration dialog retained for compatibility."""

from copy import copy

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from transbridge.application.security.redaction import SecretRedactor
from transbridge.paratranz.api.paratranz_project_api import ParatranzProjectAPI
from transbridge.paratranz.api.paratranz_user_api import ParatranzUserAPI
from transbridge.ui.foundation.accessibility import update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.workers import ApiWorker, ParaTranzOperation

from ._ui_primitives import style_paratranz_button, style_paratranz_card_group, style_paratranz_input


class ConfigDialog(QDialog):
    config_saved = pyqtSignal(object)  # ParatranzConfig

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._verify_worker: ApiWorker | None = None
        self._verified = False
        # 设置为独立窗口，使其在任务栏显示，并始终置顶
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setWindowTitle("API 配置")
        self._init_ui()
        self._load_current()
        self.resize(460, self.sizeHint().height())

    def _init_ui(self):
        layout = QVBoxLayout(self)

        box = QGroupBox("ParaTranz API 配置")
        style_paratranz_card_group(box)
        form = QFormLayout(box)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)

        self._token_input = QLineEdit()
        style_paratranz_input(self._token_input)
        self._token_input.setAccessibleName("ParaTranz API Token")
        self._token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._token_input.setPlaceholderText("在 ParaTranz 个人设置页获取")
        form.addRow("API Token:", self._token_input)

        help_link = QLabel(
            '打开 <a href="https://paratranz.cn/users/my">ParaTranz 个人设置页</a>，选择“设置”获取 Token。'
        )
        help_link.setWordWrap(True)
        help_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        help_link.setOpenExternalLinks(True)
        form.addRow(help_link)

        self._timeout_spin = QSpinBox()
        style_paratranz_input(self._timeout_spin)
        self._timeout_spin.setRange(5, 60)
        self._timeout_spin.setValue(15)
        self._timeout_spin.setSuffix(" 秒")
        form.addRow("请求超时:", self._timeout_spin)

        layout.addWidget(box)

        self._status_lbl = QLabel("")
        self._status_lbl.setAccessibleName("连接检查结果")
        self._status_lbl.setTextFormat(Qt.TextFormat.PlainText)
        ComponentStyle.apply_static(self._status_lbl, ComponentKind.NOTIFICATION)
        self._status_lbl.setWordWrap(True)
        layout.addWidget(self._status_lbl)

        self._progress = QProgressBar()
        ComponentStyle.apply_static(self._progress, ComponentKind.PROGRESS)
        self._progress.setAccessibleName("正在验证 ParaTranz 连接")
        self._progress.setRange(0, 0)
        self._progress.setTextVisible(False)
        self._progress.hide()
        layout.addWidget(self._progress)

        layout.addStretch()

        btn_row = QHBoxLayout()
        self._verify_btn = QPushButton("验证并保存")
        style_paratranz_button(self._verify_btn, SemanticState.PRIMARY)
        self._verify_btn.setDefault(True)
        self._verify_btn.clicked.connect(self._verify_and_save)
        self._cancel_btn = QPushButton("取消")
        style_paratranz_button(self._cancel_btn)
        self._cancel_btn.clicked.connect(self.reject)
        btn_row.addStretch()
        btn_row.addWidget(self._verify_btn)
        btn_row.addWidget(self._cancel_btn)
        layout.addLayout(btn_row)

    def _load_current(self):
        cfg = self._ctx.config
        self._token_input.setText(cfg.token or "")
        self._timeout_spin.setValue(cfg.timeout or 15)

    def _verify_and_save(self):
        if not self._verify_btn.isEnabled():
            return
        token = self._token_input.text().strip()
        if not token:
            self._show_status("请输入 API Token。", SemanticState.WARNING)
            return

        previous = self._ctx.config
        config = copy(previous)
        config.update_token(token)
        config.update_timeout(self._timeout_spin.value())
        self._verified = False
        self._set_verifying(True, "正在后台验证…")

        def _verify():
            api = ParatranzProjectAPI(config=config)
            api.list_projects(page=1, page_size=1)

            # 自动获取当前用户 uid
            user_api = ParatranzUserAPI(config=config)
            me = user_api.get_my_user()
            uid = me.get("id") if isinstance(me, dict) else None
            nickname = me.get("nickname") or me.get("username") or "已登录"
            return uid, nickname

        def _on_verified(result):
            if self._ctx.config is not previous:
                self._show_status("连接在验证期间已更改，请重新验证。", SemanticState.WARNING)
                return
            uid, nickname = result
            config.user_id = uid
            config.save_to_file()
            self._ctx.config = config
            self._show_status(f"验证成功，已登录为：{nickname}（ID: {uid}）", SemanticState.SUCCESS)
            self.config_saved.emit(self._ctx.config)
            self._verified = True

        def _on_error(message: str):
            detail = SecretRedactor(known_secrets=(token,)).redact_text(message)
            self._show_status(f"验证失败：{detail}", SemanticState.ERROR)

        worker = ApiWorker(ParaTranzOperation(config, _verify), route_http_errors=False)
        worker.result.connect(_on_verified)
        worker.error.connect(_on_error)
        worker.finished.connect(self._finish_verification)
        worker.start()
        self._verify_worker = worker

    def _set_verifying(self, verifying: bool, message: str = "") -> None:
        self._verify_btn.setEnabled(not verifying)
        self._token_input.setEnabled(not verifying)
        self._timeout_spin.setEnabled(not verifying)
        self._cancel_btn.setEnabled(not verifying)
        self._progress.setVisible(verifying)
        if message:
            self._show_status(message, SemanticState.INFO)

    def _show_status(self, message: str, state: SemanticState) -> None:
        self._status_lbl.setText(message)
        self._status_lbl.setProperty("tbStatusId", state.value)
        ComponentStyle.apply_state(self._status_lbl, state)
        update_accessible_state(self._status_lbl, message)

    def _finish_verification(self) -> None:
        self._set_verifying(False)
        if self._verified:
            self.accept()
