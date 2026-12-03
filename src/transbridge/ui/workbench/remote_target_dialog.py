# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose and verify a ParaTranz project before binding it to a local project."""

from __future__ import annotations

from copy import copy

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.application.projects import normalize_paratranz_endpoint
from transbridge.paratranz.project_binding import BindingSelection
from transbridge.paratranz.project_catalog import (
    ParaTranzCatalogCancellation,
    ParaTranzCatalogKey,
    ParaTranzProjectCatalog,
)
from transbridge.paratranz.service import ParaTranzService
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, WrappingLabel, configure_dialog
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_review_list
from transbridge.ui.workers import ApiWorker, ParaTranzOperation


class ParaTranzTargetDialog(QDialog):
    def __init__(
        self,
        ctx,
        catalog: ParaTranzProjectCatalog,
        config_revision: int,
        parent=None,
        *,
        explanation: str | None = None,
        confirmation_text: str | None = None,
        binding_selection: BindingSelection | None = None,
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self._ctx = ctx
        self._catalog = catalog
        self._config_revision = config_revision
        self.binding_selection = binding_selection
        self.verified_project: ParaTranzProject | None = None
        self._source_config = ctx.config
        self._config = binding_selection.request_config if binding_selection is not None else copy(ctx.config)
        self._endpoint = normalize_paratranz_endpoint(self._config.base_url)
        self._account_id = None
        if ctx.current_user is not None:
            self._account_id = ctx.current_user.get("id")
        if self._account_id is None:
            self._account_id = getattr(self._config, "user_id", None)
        self._waiting_for_account = bool(self._config.token) and self._account_id is None
        self._projects = ()
        self._generation = 0
        self._workers: list[ApiWorker] = []
        self._cancellation: ParaTranzCatalogCancellation | None = None
        self._closing = False
        self.setWindowTitle("选择 ParaTranz 同步目标")
        self.resize(520, 460)

        layout = QVBoxLayout(self)
        if explanation:
            explanation_label = QLabel(explanation)
            explanation_label.setWordWrap(True)
            layout.addWidget(explanation_label)
        self._search = QLineEdit(self)
        self._search.setPlaceholderText("搜索项目名称或 ID…")
        self._search.textChanged.connect(self._render)
        ComponentStyle.apply_static(self._search, ComponentKind.INPUT)
        layout.addWidget(self._search)
        self._list = QListWidget(self)
        style_review_list(self._list)
        self._list.setAccessibleName("可绑定的 ParaTranz 项目")
        self._list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self._list, 1)
        self._status = WrappingLabel("正在加载我的项目…", self)
        layout.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        style_dialog_buttons(buttons, primary=QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(confirmation_text or "绑定到当前工程")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setEnabled(False)
        self._list.itemSelectionChanged.connect(
            lambda: self._ok.setEnabled(self._list.isEnabled() and self.selected_project() is not None)
        )
        if self._waiting_for_account:
            self._status.setText("正在等待 ParaTranz 账号验证。若验证失败，请在设置中重新验证连接。")
            ctx.user_changed.connect(self._account_verified)
            ctx.config_changed.connect(self._connection_changed)
        else:
            self._load()

    def _connection_changed(self, _config) -> None:
        if self._waiting_for_account:
            self._waiting_for_account = False
            self._status.setText("ParaTranz 连接配置已变化，请重新选择同步目标。")

    def _account_verified(self, user) -> None:
        account_id = user.get("id") if isinstance(user, dict) else None
        if not self._waiting_for_account or type(account_id) is not int or account_id <= 0:
            return
        config = self._ctx.config
        if (
            config is not self._source_config
            or normalize_paratranz_endpoint(config.base_url) != self._endpoint
            or config.token != self._config.token
            or getattr(config, "user_id", None) not in (None, account_id)
        ):
            self._connection_changed(config)
            return
        self._waiting_for_account = False
        if self.binding_selection is not None:
            try:
                selection = BindingSelection.capture(self._ctx)
                self.binding_selection.require_same_local_project(selection)
            except ValueError as exc:
                self._status.setText(str(exc))
                return
            self.binding_selection = selection
            self._config = selection.request_config
        else:
            self._config.user_id = account_id
        self._account_id = account_id
        self._status.setText("正在加载我的项目…")
        self._load()

    def selected_project(self) -> dict | None:
        selected = self._list.selectedItems()
        value = selected[0].data(Qt.ItemDataRole.UserRole) if selected else None
        return None if not isinstance(value, dict) else dict(value)

    @property
    def target_context(self) -> tuple[str, int | None, int]:
        return self._endpoint, self._account_id, self._config_revision

    def accept(self) -> None:
        project = self.selected_project()
        if project is None or not self._list.isEnabled():
            return
        if self.binding_selection is None:
            super().accept()
            return
        self._list.setEnabled(False)
        self._search.setEnabled(False)
        self._ok.setEnabled(False)
        self._status.setText("正在验证当前账号的项目成员身份…")
        self._generation += 1
        generation = self._generation
        cancellation = ParaTranzCatalogCancellation()
        self._cancellation = cancellation
        worker = ApiWorker(
            self.binding_selection.member_project,
            self._catalog,
            project["id"],
            cancellation=cancellation,
            route_http_errors=False,
            cancel_read_on_close=cancellation.cancel,
        )
        worker.result.connect(lambda member: self._verified(generation, member))
        worker.error.connect(lambda error: self._verification_failed(generation, f"无法验证项目成员身份：{error}"))
        self._start_worker(worker)

    def _verified(self, generation: int, member: ParaTranzProject | None) -> None:
        if generation != self._generation:
            return
        if member is None:
            self._verification_failed(generation, "当前 ParaTranz 账号不是所选项目的成员。")
            return
        self.verified_project = member

    def _verification_failed(self, generation: int, message: str) -> None:
        if generation == self._generation:
            self._status.setText(message)
            self._list.setEnabled(True)
            self._search.setEnabled(True)
            self._ok.setEnabled(self.selected_project() is not None)

    def reject(self) -> None:
        if self._closing:
            return
        self._waiting_for_account = False
        self.verified_project = None
        self._generation += 1
        if self._cancellation is not None:
            self._cancellation.cancel()
        if any(worker.isRunning() for worker in self._workers):
            # Keep the dialog alive until every QThread has emitted ``finished``.
            # Cancellation is cooperative, so an in-flight HTTP call may need to
            # return before its next cancellation checkpoint.
            self._closing = True
            self._status.setText("正在取消项目加载…")
            self._search.setEnabled(False)
            self._list.setEnabled(False)
            self._ok.setEnabled(False)
            return
        self._finish_reject()

    def _load(self) -> None:
        config = self._config
        if not config.token:
            self._status.setText("尚未配置 ParaTranz Token，请先在设置中完成连接。")
            return
        self._generation += 1
        generation = self._generation
        cancellation = ParaTranzCatalogCancellation()
        self._cancellation = cancellation

        key = (
            self.binding_selection.catalog_key
            if self.binding_selection is not None
            else ParaTranzCatalogKey(config.base_url, self._account_id, self._config_revision)
        )

        def fetch():
            service = ParaTranzService.from_config(config)
            try:
                return self._catalog.list_my_projects(service, key, cancellation=cancellation).projects
            finally:
                service.close()

        def failed(message):
            self._failed(generation, message)

        worker = ApiWorker(ParaTranzOperation(self._source_config, fetch, failed))
        worker.result.connect(lambda projects: self._loaded(generation, projects))
        worker.error.connect(failed)
        self._start_worker(worker)

    def _start_worker(self, worker: ApiWorker) -> None:
        worker.finished.connect(lambda: self._worker_finished(worker))
        self._workers.append(worker)
        worker.start()

    def _worker_finished(self, worker: ApiWorker) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()
        if self._closing and not any(item.isRunning() for item in self._workers):
            self._finish_reject()
        elif self.verified_project is not None and not self._workers:
            super().accept()

    def _finish_reject(self) -> None:
        self._closing = False
        QDialog.reject(self)

    def _loaded(self, generation: int, projects) -> None:
        if generation != self._generation:
            return
        self._projects = tuple(projects)
        self._status.setText(f"共 {len(self._projects)} 个可选项目")
        self._render()

    def _failed(self, generation: int, error: str) -> None:
        if generation == self._generation:
            self._status.setText(f"加载失败：{error}")

    def _render(self) -> None:
        keyword = self._search.text().strip().lower()
        self._list.clear()
        for project in self._projects:
            project_id = int(project.project_id)
            name = project.name
            if keyword and keyword not in name.lower() and keyword not in str(project_id):
                continue
            item = QListWidgetItem(f"{name}  ·  #{project_id}")
            item.setToolTip(item.text())
            item.setData(Qt.ItemDataRole.UserRole, {"id": project_id, "name": name})
            self._list.addItem(item)
