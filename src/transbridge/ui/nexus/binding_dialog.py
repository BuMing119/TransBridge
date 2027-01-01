# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Review one explicit change to a project's Nexus associations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from threading import Event
from typing import Protocol

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.catalog import CatalogPort
from transbridge.application.nexus.contracts import NexusAccount, NexusError, Selection
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusProjectBinding,
    NexusTarget,
    NexusTrack,
)
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    WrappingLabel,
    configure_dialog,
)
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.project_feedback import project_diagnostic
from transbridge.ui.project_management_dialogs.project_dialog import ProjectDialog

from .binding_choice import BindingChoice
from .display_names import profile_labels, source_labels
from .presentation import action, badge, heading, note, set_badge
from .saved_bindings import SavedBindings

_DATA = Qt.ItemDataRole.UserRole


class _BindingCatalog(CatalogPort, Protocol):
    @property
    def account(self) -> NexusAccount: ...


@dataclass(frozen=True, slots=True)
class _Change:
    preview: str
    binding: NexusProjectBinding | None = None
    target: NexusTarget | None = None
    adaptation: NexusAdaptation | None = None
    warning: str = ""


def _limit_rows(view: QListWidget) -> None:
    # Keep the file picker compact so that the review fits below it.
    view.ensurePolished()
    row_height = max(view.sizeHintForRow(0), view.fontMetrics().height() + 6)
    view.setMaximumHeight(min(view.count(), 5) * row_height + 12)


def _ensure_saved(result) -> None:
    if result.is_success:
        return
    fallback = "未能保存关联，请检查文件并保存工程后重试。"
    if not result.diagnostics:
        raise NexusError(fallback)
    diagnostic = result.diagnostics[0]
    messages = {
        "NEXUS_PROJECT_STALE": "工程已更改，请重新打开关联窗口。",
        "NEXUS_SOURCE_SAVE_REQUIRED": "请先保存工程中的文件变更。",
        "NEXUS_TARGET_UNVERIFIED": "请用有发布权限的账号重新选择汉化页面。",
    }
    raise NexusError(messages.get(diagnostic.code, project_diagnostic(diagnostic, fallback)))


def _verify(selection: Selection, account_id: int, change: _Change, catalog: _BindingCatalog) -> None:
    if catalog.account.account_id != account_id:
        raise NexusError("账号已切换，请重新选择。")
    current = catalog.refresh(selection)
    if (
        selection.page.page_id != current.page.page_id
        or selection.page.mod_id != current.page.mod_id
        or selection.page.game_domain != current.page.game_domain
        or selection.file != current.file
    ):
        raise NexusError("页面或文件已变化，请重新选择。")
    if change.target and not current.page.can_publish:
        raise NexusError("当前账号不能在这个页面发布，请重新选择。")
    if change.adaptation and current.version != selection.version:
        raise NexusError("原版文件已变化，请重新选择版本。")


class BindingDialog(ProjectDialog):
    """Keep edits local until Save, then verify the exact choice before the project command."""

    def __init__(
        self,
        parent,
        *,
        context,
        selection: Selection | None,
        account: NexusAccount | None,
        jobs,
        catalog: Callable[[], _BindingCatalog],
        on_browse: Callable[[], None],
        on_settings: Callable[[], None] | None = None,
        is_current: Callable[[], bool] = lambda: True,
    ):
        super().__init__(parent, context, "Nexus Mods · 工程关联")
        configure_dialog(self)
        self._selection, self._account = selection if account else None, account
        self._browse = on_browse if account or on_settings is None else on_settings
        self._removal = None
        self._catalog, self._jobs, self._is_current = catalog, jobs, is_current
        self._commands = context.nexus_commands
        self._scope = self._commands.capture() if self._commands else None
        self._binding = context.nexus_binding or NexusProjectBinding()
        self._busy = False
        self._stopped = Event()
        self.finished.connect(lambda: self._stopped.set())
        sources = self._commands.sources() if self._scope else ()
        self._labels = source_labels(sources)
        self._build()
        self.refresh()
        self._load_schemes()

    def _build(self):
        existing = bool(self._binding.targets or self._binding.tracks)
        self.resize(550, 525 if self._selection else 415 if existing else 280)
        self._target.setProperty("tbStartPanelHeading", True)
        self._target.setToolTip(literal_tooltip(str(self.project_id or "")))
        self._layout.setContentsMargins(18, 16, 18, 16)
        self._layout.setSpacing(12)
        self._layout.removeWidget(self._status)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._body = QWidget()
        layout = QVBoxLayout(self._body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._scroll.setWidget(self._body)
        self._layout.addWidget(self._scroll, 1)
        self._selection_card = BindingChoice(
            self._selection, self._account, tracked=self._selected_track() is not None, browse=self._choose_page
        )
        self._selection_card.changed.connect(self.refresh)
        layout.addWidget(self._selection_card)
        self._build_files(layout)
        self._existing = SavedBindings(
            binding=self._binding, account=self._account, selection=self._selection, labels=self._labels
        )
        self._existing.enable_lookup(self._jobs, self._catalog, lambda: not self.disposed and not self._blocked())
        self._existing.names_changed.connect(self.refresh)
        self._existing.remove_requested.connect(self._remove)
        self._review = WrappingLabel()
        self._review.setAccessibleName("本次变更")
        layout.addWidget(self._review)
        layout.addWidget(self._existing)
        self._confirmation = None
        layout.addStretch()

        self._layout.addWidget(self._status)
        self._status.setProperty("tbSecondary", True)
        row = QHBoxLayout()
        row.addStretch()
        self._cancel = action("取消", self._back)
        self._save = action("保存", self._submit, primary=True)
        row.addWidget(self._cancel)
        row.addWidget(self._save)
        self._layout.addLayout(row)
        self.context.nexus_binding_changed.connect(self.refresh)

    def _choose_page(self):
        self.reject()
        self._browse()

    def _build_files(self, layout):
        self._scheme_error = False
        self._scheme_label = note("译名方案")
        self._schemes = ElidedComboBox()
        self._schemes.setAccessibleName("译名方案")
        self._schemes.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._schemes.addItem("默认方案")
        ComponentStyle.apply_static(self._schemes, ComponentKind.INPUT)
        layout.addWidget(self._scheme_label)
        layout.addWidget(self._schemes)
        self._source_label = heading("")
        sources = QHBoxLayout()
        sources.addWidget(self._source_label, 1)
        self._scope_note = badge()
        sources.addWidget(self._scope_note)
        layout.addLayout(sources)
        self._sources = QListWidget()
        self._sources.setAccessibleName("工程文件，可多选")
        style_review_list(self._sources)
        track = self._selected_track()
        for key, name in self._labels.items():
            item = QListWidgetItem(name, self._sources)
            item.setData(_DATA, key)
            item.setToolTip(literal_tooltip(f"{name}\n{key}"))
            item.setCheckState(Qt.CheckState.Checked if track and key in track.source_ids else Qt.CheckState.Unchecked)
        layout.addWidget(self._sources)
        _limit_rows(self._sources)
        self._schemes.currentIndexChanged.connect(self.refresh)
        self._sources.itemChanged.connect(self.refresh)

    def _load_schemes(self):
        factory = self.context.terminology_profile_service_factory
        if not factory or not self.project_id:
            return
        if not any(t.scheme_id for t in self._binding.targets) and not (
            self._selection and self._selection.page.can_publish
        ):
            return
        project_id = self.project_id

        def loaded(names):
            if not self.disposed and not self._blocked():
                self._existing.set_schemes(names)
                for key, name in names.items():
                    self._schemes.addItem(name, key)
                self.refresh()

        def failed(message):
            if not self.disposed:
                self._scheme_error = True
                self._scheme_label.setText("未能读取译名方案，将使用默认方案。")
                self._schemes.setToolTip(literal_tooltip(message))
                self.refresh()

        self._jobs.submit("读取工程译名方案", lambda *_: profile_labels(factory, project_id), loaded, failed)

    def _selected_track(self) -> NexusTrack | None:
        if not self._selection or not self._selection.file:
            return None
        page = self._selection.page
        return next(
            (
                t
                for t in self._binding.tracks
                if t.file_id == self._selection.file.file_id and t.page_id == page.page_id and t.mod_id == page.mod_id
            ),
            None,
        )

    def _blocked(self) -> str:
        if reason := self.unavailable_reason():
            return reason
        if not self._scope:
            return "请先打开并保存工程。"
        if (
            self._scope != self._commands.capture()
            or self._scope.project_id != self.project_id
            or self._scope.project_revision != self.context.project_revision
        ):
            return "工程已更改，请重新打开关联窗口。"
        if not self._is_current():
            return "账号已变更，请重新选择。"
        return ""

    def _mode(self):
        return "remove" if self._removal else self._selection_card.mode

    def _back(self):
        if self._removal and not self._busy:
            self._remove(None)
        else:
            self.reject()

    def _remove(self, value):
        if self._confirmation:
            self._confirmation.hide()
            self._confirmation.deleteLater()
            self._confirmation = None
        self._removal = value
        if value is not None:
            self._confirmation = self._existing.removal_card(value)
            self._body.layout().insertWidget(0, self._confirmation)
            self._confirmation.show()
        self.refresh()
        self._scroll.verticalScrollBar().setValue(0)
        self._cancel.setFocus()

    def refresh(self):
        if self.disposed or self._busy:
            return
        mode = self._mode()
        removal = mode == "remove"
        existing = bool(self._binding.tracks or self._binding.targets)
        self._selection_card.setVisible(not removal and (not existing or bool(self._selection)))
        self._existing.setVisible(not removal and existing)
        show_files = mode in ("track", "target") and bool(self._labels)
        self._sources.setVisible(show_files)
        self._source_label.setVisible(show_files)
        self._source_label.setText("哪些文件来自这个原版？" if mode == "track" else "关联哪些工程文件？")
        self._scope_note.setVisible(show_files and mode == "target")
        if show_files and mode == "target":
            count = len(self._checked_sources())
            set_badge(self._scope_note, f"已选 {count} 个" if count else "整个工程", "info")
        self._schemes.setVisible(mode == "target" and self._schemes.count() > 1)
        self._scheme_label.setVisible(mode == "target" and (self._schemes.count() > 1 or self._scheme_error))
        self._save.setText(
            {
                "track": "保存跟踪" if self._selected_track() else "开始跟踪",
                "target": "保存汉化页面",
                "adapt": "确认适配",
                "remove": "停止跟踪" if isinstance(self._removal, NexusTrack) else "解除关联",
                "browse": "选择页面" if self._account else "连接账号",
            }[mode]
        )
        ComponentStyle.apply_state(self._save, SemanticState.ERROR if removal else SemanticState.PRIMARY)
        self._cancel.setText({"browse": "关闭", "remove": "返回"}.get(mode, "取消"))
        reason = self._blocked()
        self._body.setEnabled(not reason)
        change = _Change("")
        if not reason and mode != "browse":
            try:
                change = self._change()
            except ValueError as exc:
                reason = str(exc)
        self._review.setText(change.preview)
        self._review.setVisible(bool(change.preview))
        self._save.setEnabled(not reason)
        self.set_status(reason or change.warning)

    def _checked_sources(self):
        return tuple(
            self._sources.item(i).data(_DATA)
            for i in range(self._sources.count())
            if self._sources.item(i).checkState() == Qt.CheckState.Checked
        )

    def _change(self) -> _Change:
        mode = self._mode()
        if mode == "remove":
            value = self._removal
            binding = NexusProjectBinding(
                tuple(t for t in self._binding.tracks if t != value),
                tuple(t for t in self._binding.targets if t != value),
            )
            return _Change("", binding if binding.tracks or binding.targets else None)

        page, file, version = self._selection.page, self._selection.file, self._selection.version
        if file and file.mod_id != page.mod_id:
            raise ValueError("文件与页面不匹配，请重新选择。")
        sources = self._checked_sources()
        if mode == "target":
            if not page.can_publish:
                raise ValueError("请用有发布权限的账号重新选择汉化页面。")
            target = NexusTarget(
                page.page_id,
                page.mod_id,
                file.file_id if file else None,
                self._account.account_id,
                sources,
                self._schemes.currentData(),
                page.game_domain,
            )
            old = next(
                (
                    t
                    for t in self._binding.targets
                    if t.scheme_id == target.scheme_id and set(t.source_ids) == set(sources)
                ),
                None,
            )
            preview = f"发布账号 · {self._account.name}"
            warning = ""
            if old and old != target:
                preview += f"\n原先关联 · {self._existing.name(old)}"
                if old.account_id != target.account_id:
                    warning = "保存后会替换其他账号的关联。"
                else:
                    warning = "保存后会更换汉化页面。" if old.page_id != target.page_id else "保存后会更换汉化文件。"
            targets = (
                self._binding.targets + (target,)
                if not old
                else tuple(target if t == old else t for t in self._binding.targets)
            )
            return _Change(preview, replace(self._binding, targets=targets), target, warning=warning)

        if not file:
            raise ValueError("请先选择原版文件。")
        track = self._selected_track()
        if mode == "adapt":
            if not track:
                raise ValueError("请先选择要跟踪的原版文件。")
            if not version or version.file_id != file.file_id or version not in self._selection.versions:
                raise ValueError("请重新选择要确认适配的原版文件版本。")
            adaptation = NexusAdaptation(
                page.page_id,
                page.mod_id,
                file.file_id,
                version.version_id,
                version.version,
                track.source_ids,
                page.game_domain,
            )
            names = "、".join(self._labels.get(s, "文件已移除") for s in track.source_ids)
            return _Change(f"确认这些文件已适配 {version.version}？\n{names}", adaptation=adaptation)
        if not sources:
            raise ValueError("请勾选至少一个工程文件。" if self._labels else "请先向工程添加文件。")
        if track and set(sources) == set(track.source_ids):
            raise ValueError("已在跟踪这些文件。" if version else "已在跟踪。请先选择汉化所对应的原版文件版本。")
        updated = NexusTrack(page.page_id, page.mod_id, file.file_id, sources, page.game_domain)
        tracks = tuple(t for t in self._binding.tracks if t != track) + (updated,)
        warning = "更换工程文件后需要重新确认适配版本。" if track and track.evidence else ""
        return _Change("", replace(self._binding, tracks=tracks), warning=warning)

    def _submit(self):
        self.refresh()
        if not self._save.isEnabled() or self._busy:
            return
        if self._mode() == "browse":
            self._choose_page()
            return
        change = self._change()
        account_id = self._account.account_id if self._account else None
        selection = None if self._removal else self._selection
        catalog, commands, scope = self._catalog, self._commands, self._scope
        stopped, is_current = self._stopped, self._is_current
        self._busy = True
        self._cancel.setText("取消")
        self._save.setEnabled(False)
        self._body.setEnabled(False)
        self.set_status("正在检查页面并保存…" if selection else "正在解除关联…")

        def check_choice(cancelled):
            if cancelled() or stopped.is_set():
                raise TaskCancelled()
            if not is_current():
                raise NexusError("选择已失效，请重新核对。")

        def apply_change(cancelled, progress):
            check_choice(cancelled)
            if selection:
                _verify(selection, account_id, change, catalog())
                check_choice(cancelled)
            if change.adaptation:
                result = commands.confirm_adaptation(change.adaptation, scope)
            else:
                result = commands.save(
                    change.binding,
                    scope,
                    account_id=account_id,
                    verified_targets=(change.target,) if change.target else (),
                )
            _ensure_saved(result)

        self._jobs.submit("保存 Nexus 工程关联", apply_change, self._completed, self._failed)

    def _completed(self, _result):
        if not self.disposed:
            self.accept()

    def _failed(self, message):
        if not self.disposed:
            self._busy = False
            self.refresh()
            self.set_status(self._blocked() or message)
