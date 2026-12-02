# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Workbench ParaTranz binding view and asynchronous project picker."""

from __future__ import annotations

from copy import copy

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.ports.paratranz import ParaTranzProject
from transbridge.application.projects import normalize_paratranz_endpoint
from transbridge.paratranz.project_binding import BindingSelection, binding_unavailable_reason
from transbridge.paratranz.project_catalog import (
    ParaTranzCatalogCancellation,
    ParaTranzCatalogKey,
    ParaTranzProjectCatalog,
)
from transbridge.paratranz.service import ParaTranzService
from transbridge.ui.foundation.components import (
    ComponentDensity,
    ComponentKind,
    ComponentStyle,
    ElidedLabel,
    SemanticState,
    WrappingLabel,
    reserve_text_width,
)
from transbridge.ui.foundation.tabler_icons import tabler_pixmap
from transbridge.ui.workers import ApiWorker, ParaTranzOperation

from .remote_target_presenter import RemoteTargetPresenter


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
        explanation_label = QLabel(explanation or "选择“我的项目”中的一个项目。此选择只会在确认后绑定到当前本地工程。")
        explanation_label.setWordWrap(True)
        layout.addWidget(explanation_label)
        self._search = QLineEdit(self)
        self._search.setPlaceholderText("搜索项目名称或 ID…")
        self._search.textChanged.connect(self._render)
        ComponentStyle.apply_static(self._search, ComponentKind.INPUT)
        layout.addWidget(self._search)
        self._list = QListWidget(self)
        self._list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self._list, 1)
        self._status = WrappingLabel("正在加载我的项目…", self)
        layout.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(confirmation_text or "绑定到当前工程")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setEnabled(False)
        self._list.currentItemChanged.connect(lambda *_: self._ok.setEnabled(self.selected_project() is not None))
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
        item = self._list.currentItem()
        value = None if item is None else item.data(Qt.ItemDataRole.UserRole)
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
            item.setData(Qt.ItemDataRole.UserRole, {"id": project_id, "name": name})
            self._list.addItem(item)


class _CompactTargetPillButton(QPushButton):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._preferred_text = ""
        self._status_text = ""
        self._label_widget: QWidget | None = None
        self._status_widget: QWidget | None = None

    def set_preferred_text(self, text: str) -> None:
        self.set_preferred_content(text)

    def set_preferred_content(self, text: str, status: str = "") -> None:
        self._preferred_text = text
        self._status_text = status
        self.updateGeometry()

    def _set_keyboard_focus(self, active: bool) -> None:
        if bool(self.property("tbKeyboardFocus")) == active:
            return
        self.setProperty("tbKeyboardFocus", active)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._set_keyboard_focus(
            event.reason()
            in {
                Qt.FocusReason.TabFocusReason,
                Qt.FocusReason.BacktabFocusReason,
                Qt.FocusReason.ShortcutFocusReason,
            }
        )
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._set_keyboard_focus(False)
        super().focusOutEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().sizeHint()
        label_metrics = self._label_widget.fontMetrics() if self._label_widget is not None else self.fontMetrics()
        status_metrics = self._status_widget.fontMetrics() if self._status_widget is not None else self.fontMetrics()
        text_width = label_metrics.horizontalAdvance(self._preferred_text) if self._preferred_text else 0
        status_width = (status_metrics.horizontalAdvance(self._status_text) + 5) if self._status_text else 0
        width = min(max(88, text_width + status_width + 70), 320)
        return QSize(width, max(hint.height(), 30))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        hint = super().minimumSizeHint()
        return QSize(80, max(hint.height(), 30))


class RemoteTargetView(QWidget):
    binding_changed = pyqtSignal()
    state_changed = pyqtSignal(object)

    def __init__(self, ctx, parent=None, *, compact: bool = False) -> None:
        super().__init__(parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred if compact else QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self._ctx = ctx
        self._compact = compact
        self._presenter = RemoteTargetPresenter()
        self._catalog = ParaTranzProjectCatalog()
        self._config_revision = 0
        self._project_generation = 0
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self._label = ElidedLabel(parent=self)
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._label.setAccessibleName("当前 ParaTranz 同步目标")
        row.addWidget(self._label, 1)
        self._choose = QPushButton("绑定项目…", self)
        ComponentStyle.apply_static(self._choose, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        reserve_text_width(self._choose, ("绑定项目…", "更换…"))
        self._choose.clicked.connect(self.choose_target)
        row.addWidget(self._choose)
        self._more = QToolButton(self)
        self._more.setText("…")
        self._more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._more.setAccessibleName("ParaTranz 绑定操作")
        self._more.setToolTip("ParaTranz 绑定操作")
        self._more.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        ComponentStyle.apply_static(self._more, ComponentKind.BUTTON, ComponentDensity.COMPACT)
        more_policy = self._more.sizePolicy()
        more_policy.setRetainSizeWhenHidden(not compact)
        self._more.setSizePolicy(more_policy)
        menu = QMenu(self._more)
        self._clear = menu.addAction("解除绑定")
        self._clear.triggered.connect(self.clear_target)
        self._more.setMenu(menu)
        row.addWidget(self._more)

        self._pill_btn: _CompactTargetPillButton | None = None
        self._pill_dot: QFrame | None = None
        self._pill_icon: QLabel | None = None
        self._pill_label: ElidedLabel | None = None
        self._pill_status: QLabel | None = None
        self._pill_chevron: QLabel | None = None
        self._pill_menu: QMenu | None = None
        self._pill_info_action = None
        self._pill_choose_action = None
        self._pill_clear_action = None
        self._pill_semantic: SemanticState = SemanticState.DEFAULT
        if compact:
            self._label.hide()
            self._choose.hide()
            self._more.hide()
            self._pill_btn = _CompactTargetPillButton(self)
            self._pill_btn.setProperty("tbRemoteTargetPill", True)
            self._pill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._pill_btn.setMinimumWidth(80)
            self._pill_btn.setMaximumWidth(320)
            self._pill_btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            pill_layout = QHBoxLayout(self._pill_btn)
            pill_layout.setContentsMargins(8, 0, 6, 0)
            pill_layout.setSpacing(5)
            self._pill_dot = QFrame(self._pill_btn)
            self._pill_dot.setFrameShape(QFrame.Shape.NoFrame)
            self._pill_dot.setProperty("tbRemoteTargetDot", True)
            self._pill_dot.setFixedSize(6, 6)
            self._pill_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._pill_icon = QLabel(self._pill_btn)
            self._pill_icon.setFixedSize(14, 14)
            self._pill_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._pill_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._pill_label = ElidedLabel(parent=self._pill_btn)
            self._pill_label.setProperty("tbRemoteTargetLabel", True)
            self._pill_label.setTextFormat(Qt.TextFormat.PlainText)
            self._pill_label.setMinimumWidth(40)
            self._pill_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._pill_status = QLabel(self._pill_btn)
            self._pill_status.setProperty("tbRemoteTargetStatus", True)
            self._pill_status.setTextFormat(Qt.TextFormat.PlainText)
            self._pill_status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._pill_status.hide()
            self._pill_chevron = QLabel(self._pill_btn)
            self._pill_chevron.setFixedSize(12, 12)
            self._pill_chevron.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._pill_chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._pill_btn._label_widget = self._pill_label
            self._pill_btn._status_widget = self._pill_status
            pill_layout.addWidget(self._pill_dot, 0, Qt.AlignmentFlag.AlignVCenter)
            pill_layout.addWidget(self._pill_icon, 0, Qt.AlignmentFlag.AlignVCenter)
            pill_layout.addWidget(self._pill_label, 1, Qt.AlignmentFlag.AlignVCenter)
            pill_layout.addWidget(self._pill_status, 0, Qt.AlignmentFlag.AlignVCenter)
            pill_layout.addWidget(self._pill_chevron, 0, Qt.AlignmentFlag.AlignVCenter)
            pill_menu = QMenu(self._pill_btn)
            pill_menu.setToolTipsVisible(True)
            self._pill_info_action = pill_menu.addAction("")
            self._pill_info_action.setEnabled(False)
            pill_menu.addSeparator()
            self._pill_choose_action = pill_menu.addAction("绑定项目…")
            self._pill_choose_action.triggered.connect(lambda: self.choose_target())
            self._pill_clear_action = pill_menu.addAction("解除绑定")
            self._pill_clear_action.triggered.connect(self.clear_target)
            self._pill_menu = pill_menu
            self._pill_btn.clicked.connect(self._open_pill_menu)
            row.addWidget(self._pill_btn)

        ctx.paratranz_binding_changed.connect(lambda _binding: self.refresh())
        ctx.config_changed.connect(self._on_config_changed)
        ctx.user_changed.connect(lambda _user: self.refresh())
        ctx.project_changed.connect(self._on_project_changed)
        if (signal := getattr(ctx, "project_editability_changed", None)) is not None:
            signal.connect(self._update_actions)
        self.refresh()

    def _open_pill_menu(self) -> None:
        if self._pill_btn is None or self._pill_menu is None:
            return
        self._pill_menu.popup(self._pill_btn.mapToGlobal(self._pill_btn.rect().bottomLeft()))

    def refresh(self) -> None:
        target = self._ctx.resolve_paratranz_target()
        state = self._presenter.present(target)
        self.state = state
        self._label.set_full_text(state.summary or state.title)
        detail = state.title if not state.detail else f"{state.title}\n{state.detail}"
        self._label.setToolTip(detail)
        self._label.setAccessibleDescription(detail)
        ComponentStyle.apply_state(self._label, SemanticState(state.semantic_state))
        self._choose.setText(state.action_text)
        self._more.setVisible(not self._compact and state.can_clear)
        if self._pill_btn is not None and self._pill_label is not None:
            display_label = state.project_label or state.title
            status_text = state.status_label
            self._pill_label.set_full_text(display_label)
            self._pill_label.setProperty("tbTargetBound", target.project_id is not None)
            if self._pill_status is not None:
                self._pill_status.setText(status_text)
                self._pill_status.setVisible(bool(status_text))
            self._pill_btn.set_preferred_content(display_label, status_text)
            self.updateGeometry()
            self._pill_btn.setToolTip(detail)
            self._pill_btn.setAccessibleName(state.summary or state.title)
            self._pill_btn.setAccessibleDescription(detail)
            semantic = SemanticState(state.semantic_state)
            self._pill_semantic = semantic
            ComponentStyle.apply_state(self._pill_btn, semantic)
            if self._pill_dot is not None:
                ComponentStyle.apply_state(self._pill_dot, semantic)
            ComponentStyle.apply_state(self._pill_label, semantic)
            if self._pill_status is not None:
                ComponentStyle.apply_state(self._pill_status, semantic)
            self._sync_pill_icons(semantic)
            if self._pill_info_action is not None:
                if target.project_id is None:
                    self._pill_info_action.setText("ParaTranz · 尚未绑定云端项目")
                elif status_text:
                    self._pill_info_action.setText(
                        f"ParaTranz · {display_label} (#{target.project_id}) · {status_text}"
                    )
                else:
                    self._pill_info_action.setText(f"ParaTranz · {display_label} (#{target.project_id})")
            if self._pill_choose_action is not None:
                self._pill_choose_action.setText(state.action_text)
            if self._pill_clear_action is not None:
                self._pill_clear_action.setVisible(state.can_clear)
        self._update_actions()
        self.state_changed.emit(state)

    def _sync_pill_icons(self, semantic: SemanticState) -> None:
        if self._pill_btn is None or self._pill_icon is None or self._pill_chevron is None:
            return
        base_palette = self._pill_btn.palette()
        icon_color = (
            base_palette.color(QPalette.ColorRole.BrightText)
            if semantic is SemanticState.ERROR
            else base_palette.color(QPalette.ColorRole.Shadow)
        )
        self._pill_icon.setPixmap(
            tabler_pixmap(
                "cloud",
                14,
                icon_color,
                dpr=self._pill_icon.devicePixelRatioF(),
            )
        )
        self._pill_chevron.setPixmap(
            tabler_pixmap(
                "chevron-down",
                12,
                base_palette.color(QPalette.ColorRole.Shadow),
                dpr=self._pill_chevron.devicePixelRatioF(),
            )
        )

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if self._compact and event.type() in {
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.StyleChange,
            QEvent.Type.DevicePixelRatioChange,
        }:
            self._sync_pill_icons(self._pill_semantic)

    def _update_actions(self) -> None:
        reason = binding_unavailable_reason(self._ctx)
        editable = not reason
        self._choose.setEnabled(editable)
        self._choose.setToolTip(reason)
        self._more.setEnabled(editable)
        self._clear.setEnabled(editable and self.state.can_clear)
        if self._pill_choose_action is not None:
            self._pill_choose_action.setEnabled(editable)
            self._pill_choose_action.setToolTip(reason)
        if self._pill_clear_action is not None:
            self._pill_clear_action.setEnabled(editable and self.state.can_clear)

    def choose_target(self, *, file_desk_parent: QWidget | None = None) -> None:
        if binding_unavailable_reason(self._ctx):
            return
        try:
            selection = BindingSelection.capture(self._ctx)
        except ValueError as exc:
            QMessageBox.warning(self, "无法绑定", str(exc))
            return
        project_generation = self._project_generation
        options = {}
        if file_desk_parent is not None:
            file_count = len(self._ctx.project_sources)
            explanation = (
                f"一起打开的 {file_count} 个源文件会共用此 ParaTranz 项目。"
                if file_count > 1
                else "选择当前文件使用的 ParaTranz 项目。"
            )
            options.update(explanation=explanation, confirmation_text="使用此项目")
        dialog = ParaTranzTargetDialog(
            self._ctx,
            self._catalog,
            self._config_revision,
            file_desk_parent or self,
            binding_selection=selection,
            **options,
        )
        if not dialog.exec():
            return
        project = dialog.verified_project
        if project is None:
            return
        if (
            self._ctx.active_project_id != selection.local_project_id
            or self._project_generation != project_generation
            or binding_unavailable_reason(self._ctx)
        ):
            QMessageBox.warning(self, "工程已变化", "本地工程已变化或正在切换，请重新选择 ParaTranz 同步目标。")
            return
        endpoint, frozen_user_id, config_revision = dialog.target_context
        user_id = None if self._ctx.current_user is None else self._ctx.current_user.get("id")
        if user_id is None:
            user_id = getattr(self._ctx.config, "user_id", None)
        if (
            config_revision != self._config_revision
            or endpoint != normalize_paratranz_endpoint(self._ctx.config.base_url)
            or frozen_user_id != user_id
        ):
            QMessageBox.warning(self, "配置已变化", "ParaTranz 账号或服务配置已变化，请重新选择同步目标。")
            return
        try:
            result = dialog.binding_selection.bind(self._ctx, project)
        except (RuntimeError, ValueError) as exc:
            QMessageBox.critical(self, "绑定失败", str(exc))
            return
        if not result.is_success:
            message = result.diagnostics[0].message if result.diagnostics else "未知错误"
            QMessageBox.critical(self, "绑定失败", message)
            return
        self.binding_changed.emit()

    def clear_target(self) -> None:
        if binding_unavailable_reason(self._ctx) or not self.state.can_clear:
            return
        try:
            result = self._ctx.clear_paratranz_binding()
        except RuntimeError as exc:
            QMessageBox.critical(self, "解除失败", str(exc))
            return
        if not result.is_success:
            message = result.diagnostics[0].message if result.diagnostics else "未知错误"
            QMessageBox.critical(self, "解除失败", message)
            return
        self.binding_changed.emit()

    def _on_project_changed(self) -> None:
        self._project_generation += 1
        self._more.menu().close()
        if self._pill_menu is not None:
            self._pill_menu.close()
        self.refresh()

    def _on_config_changed(self, _config) -> None:
        self._config_revision += 1
        self._catalog.clear()
        self.refresh()


__all__ = ["ParaTranzTargetDialog", "RemoteTargetView"]
