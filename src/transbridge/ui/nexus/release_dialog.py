# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Persistent release editor. Browsing, inspection and review never submit a release."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from transbridge.application.nexus.catalog import CatalogPort
from transbridge.application.nexus.contracts import ModPage, NexusError, Selection
from transbridge.application.nexus.fomod import FomodSummary
from transbridge.application.nexus.release_plan import (
    ReleaseArchive,
    ReleaseMetadata,
    ReleasePlan,
    ReleaseScope,
    inspect_archive,
    preflight,
)
from transbridge.application.projects.nexus_binding import NexusTarget

from .advanced import AdvancedOptions
from .presentation import PageTitle, action, note, page_layout, section
from .release_fields import ReleaseFields
from .release_inputs import ReleaseInputs
from .release_review import check_messages
from .release_submission import ReleaseSubmission, matches_scope


def _resolve_target(catalog: CatalogPort, target: NexusTarget) -> Selection:
    """Resolve portable IDs against today's page and files before using them."""
    selection = catalog.refresh(Selection(ModPage(target.page_id, target.mod_id, "")))
    if target.file_id is None:
        return selection
    file = next((item for item in selection.files if item.file_id == target.file_id), None)
    if file is None:
        raise NexusError("关联的文件已找不到，请重新选择汉化页面。")
    return replace(selection, file=file, versions=catalog.versions(file.file_id))


def _compatible(target: NexusTarget | None, origin: ReleaseScope | None) -> bool:
    if not target or not origin or origin.project_id is None:
        return True
    return (not target.scheme_id or target.scheme_id == origin.scheme_id) and (
        not target.source_ids or set(target.source_ids) == set(origin.source_ids)
    )


_MISMATCH = "汉化包与关联页面的源文件或译名方案不一致，请重新选择。"


@dataclass(frozen=True, slots=True)
class _ArchiveRequest:
    path: Path
    expected_sha256: str | None
    fomod: FomodSummary | None

    def inspect(self, cancelled, progress) -> ReleaseArchive:
        return inspect_archive(self.path, expected_sha256=self.expected_sha256, fomod=self.fomod)


class ReleasePage(QWidget):
    def __init__(
        self,
        parent: QWidget | None,
        *,
        jobs,
        catalog: Callable[[], CatalogPort],
        config,
        service,
        scope: Callable[[], ReleaseScope],
        targets: Callable[[], tuple[NexusTarget, ...]],
        on_history: Callable,
        on_browse: Callable,
        on_package: Callable,
        drafts=None,
        journal=None,
        on_result: Callable[[str], None] | None = None,
        on_settings: Callable[[], None] | None = None,
        source_name: Callable[[str], str] = lambda _: "",
        scheme_name: Callable[[str], str] = lambda _: "",
        project_name: Callable[[], str] = lambda: "",
        variant_name: Callable[[], str] = lambda: "",
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._catalog = catalog
        self._config = config
        self._scope = scope
        self._targets = targets
        self._source_name = source_name
        self._scheme_name = scheme_name
        self._project_name = project_name
        self._variant_name = variant_name
        self._selection: Selection | None = None
        self._binding: NexusTarget | None = None
        self._archive: ReleaseArchive | None = None
        self._origin: ReleaseScope | None = None
        self._view = None
        self._edits: dict[tuple, ReleaseMetadata] = {}
        self._archive_request: _ArchiveRequest | None = None
        self._target_request = 0
        self._submission = ReleaseSubmission(
            self,
            jobs=jobs,
            service=service,
            context=self._context,
            display_names=self._display_names,
            on_result=on_result or (lambda _: on_history()),
        )
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(160)
        self._debounce.timeout.connect(self._preflight)

        layout = page_layout(self)
        header = QHBoxLayout()
        header.addWidget(PageTitle("发布汉化", "cloud-upload"), 1)
        self._run_id = ""
        self._history = action(
            "发布记录",
            lambda: on_result(self._run_id) if self._run_id and on_result else on_history(),
            icon="clock-hour-3",
            quiet=True,
        )
        header.addWidget(self._history)
        layout.addLayout(header)
        self._editor = QWidget()
        edit = QVBoxLayout(self._editor)
        edit.setContentsMargins(0, 0, 0, 0)
        edit.setSpacing(16)
        self._inputs = ReleaseInputs(
            self._editor,
            browse=lambda: on_browse(),
            settings=on_settings,
            use_default=self._use_default,
            reload_page=self._reload_target,
            choose=self.choose_archive,
            package=on_package,
            source_name=source_name,
            scheme_name=scheme_name,
        )
        edit.addWidget(self._inputs)
        self._start_edit = action("填写发布信息", self._edit_details, icon="language", quiet=True)
        edit.addWidget(self._start_edit, 0, Qt.AlignmentFlag.AlignLeft)
        self._details, details = section("发布信息", icon="language")
        self._fields = ReleaseFields(self._details)
        details.addWidget(self._fields)
        edit.addWidget(self._details)
        self._tools = action("草稿、模板与多文件发布", None, icon="list-details", quiet=True)
        self._tools.setCheckable(True)
        edit.addWidget(self._tools, 0, Qt.AlignmentFlag.AlignLeft)
        self._advanced = AdvancedOptions(
            self,
            store=drafts,
            journal=journal,
            jobs=jobs,
            current=self._plan,
            address=self._address,
            scheme_name=scheme_name,
            fields=self._fields.metadata,
            apply=self._fields.apply,
            select_archive=lambda path, expected_sha256=None: self.set_archive(
                Path(path), expected_sha256=expected_sha256
            ),
        )
        self._advanced.hide()
        self._tools.toggled.connect(self._advanced.setVisible)
        self._tools.toggled.connect(
            lambda show: self._tools.setText("收起发布工具" if show else "草稿、模板与多文件发布")
        )
        edit.addWidget(self._advanced)
        layout.addWidget(self._editor)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        self._status = note()
        self._status.setAccessibleName("发布进度")
        footer.addWidget(self._status, 1)
        self._review = action("发布预览", self._request, icon="cloud-upload", primary=True)
        footer.addWidget(self._review, 0, Qt.AlignmentFlag.AlignRight)
        self._stop = action("取消发布", self._submission.cancel)
        footer.addWidget(self._stop, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(footer)
        layout.addStretch(1)
        self._submission.record_available.connect(self._show_result)
        self._submission.status_changed.connect(self._submission_changed)
        self._submission.batch_finished.connect(self._advanced.clear_batch)
        self._advanced.batch_requested.connect(lambda plans: self._submission.start(plans, batch=True))
        self._advanced.batch_size_changed.connect(
            lambda count: self._review.setText("仅预览当前文件" if count else "发布预览")
        )
        self._fields.changed.connect(self._edited)
        self.reset()

    def _display_names(self, scope: ReleaseScope) -> dict:
        return {
            "project_name": self._project_name() if scope.project_id else "",
            "variant_name": self._variant_name() if scope.translation_version else "",
            "source_names": tuple(self._source_name(source) for source in scope.source_ids),
            "scheme_name": self._scheme_name(scope.scheme_id) if scope.scheme_id else "",
        }

    def _edit_details(self) -> None:
        self._start_edit.hide()
        self._details.show()
        self._fields.name.setFocus()

    def _context(self):
        return self._config.account, self._scope()

    @staticmethod
    def _identity_key(view):
        account, scope = view
        return account.account_id if account else None, scope.project_id, scope.translation_version

    def _clear_inputs(self) -> None:
        self._submission.reset()
        self._show_result("")
        self._selection = self._archive = self._origin = self._binding = None
        self._target_request += 1
        self._archive_request = None
        self._retry = None
        self._inputs.page(self._view[0])
        self._inputs.archive()
        self._tools.setChecked(False)
        self._fields.set_target(None)
        self._details.hide()

    def reset(self) -> None:
        # Keep unfinished file metadata in this window only. Never transfer target
        # choices, page edits or confirmations to another account, project or version.
        previous = self._view
        request = self._archive_request
        if self._view is not None:
            fields = self._fields.metadata()
            if any((fields.name, fields.version, fields.description, fields.changelog)):
                self._edits[self._identity_key(self._view)] = replace(fields, summary=None, page_description=None)
        self._view = self._context()
        self._clear_inputs()
        self._advanced.reset()
        prefs = self._config.preferences
        draft = self._edits.pop(self._identity_key(self._view), ReleaseMetadata("", ""))
        self._fields.apply(replace(draft, archive_previous=prefs.archive_previous, sync_version=prefs.sync_version))
        self.refresh()
        self._preflight()
        # A local installer can be reviewed before signing in. Check it again
        # under the new account, including when the offline check is still running.
        if (
            request
            and request.fomod
            and previous
            and previous[0] is None
            and self._view[0] is not None
            and replace(previous[1], generation=self._view[1].generation) == self._view[1]
        ):
            self.set_archive(request.path, expected_sha256=request.expected_sha256, fomod=request.fomod)

    def refresh(self) -> None:
        """Only populate local choices. Switching tabs never makes network calls."""
        current = self._context()
        if self._view != current:
            if (
                self._identity_key(current) != self._identity_key(self._view)
                or current[1].generation != self._view[1].generation
            ):
                self.reset()
                return
            # Saving translations invalidates the package evidence, but the
            # migration counts and editable fields still belong to this version.
            self._view = current
            self._clear_inputs()
            self._advanced.clear_batch()
            self._inputs.page(current[0], message="工程已更改，请重新选择汉化页面和汉化包。")
            self._preflight()
        self._inputs.defaults(current[0], self._targets())

    def set_migration(self, project_id, source_ids, preview) -> None:
        self.refresh()
        self._advanced.set_migration(project_id, source_ids, preview)

    def _use_default(self) -> None:
        target = self._inputs.chooser.currentData()
        account = self._config.account
        if not account or target is None or account.account_id != target.account_id:
            self._show_status("该页面关联了其他账号，请切换账号或选择新的汉化页面。")
            return
        if not _compatible(target, self._origin):
            self._show_status(_MISMATCH)
            return
        self._load_target(lambda catalog: _resolve_target(catalog, target), binding=target)

    def select(self, selection: Selection) -> None:
        self.refresh()
        self._load_target(lambda catalog: catalog.refresh(selection))

    def _reload_target(self) -> None:
        if self._retry:
            self._retry()
            return
        selection = self._selection
        if selection:
            self._load_target(lambda catalog: catalog.refresh(selection), keep_edits=True, binding=self._binding)

    def _load_target(self, lookup: Callable, *, keep_edits: bool = False, binding: NexusTarget | None = None) -> None:
        if self._submission.busy:
            self._show_status("正在发布，请稍后再更换汉化页面。")
            return
        self._target_request += 1
        request = self._target_request
        self._retry = None
        self._selection = None
        self._binding = binding
        self._inputs.page(self._view[0], loading=True)
        if not keep_edits:
            self._fields.set_target(None)
        self._preflight()
        catalog = self._catalog

        def finish(selection: Selection | None, message: str = ""):
            if request != self._target_request or self._view != self._context():
                return
            self._selection = selection
            if selection:
                self._fields.set_target(selection, keep_edits=keep_edits)
            else:
                self._retry = lambda: self._load_target(lookup, keep_edits=keep_edits, binding=binding)
                self._inputs.page(self._view[0], message=message, retry=True)
            self._preflight()

        self._jobs.submit("读取汉化页面", lambda *_: lookup(catalog()), finish, lambda text: finish(None, text))

    def choose_archive(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择汉化包", self._config.preferences.output_dir, "汉化包 (*.zip *.7z)"
        )
        if path:
            self.set_archive(Path(path))

    def set_archive(
        self,
        path: Path,
        scope: ReleaseScope | None = None,
        *,
        expected_sha256: str | None = None,
        fomod: FomodSummary | None = None,
    ) -> None:
        self.refresh()
        if self._submission.busy:
            self._show_status("正在发布，请稍后再更换汉化包。")
            return
        self._archive_request = None
        self._archive = self._origin = None
        self._inputs.archive(message=f"正在检查 {path.name}…")
        self._preflight()
        if fomod is not None and scope is not None:
            self._inputs.archive(message="安装包不能作为工程导出文件发布。请从 FOMOD 重新选择成品。")
            return
        if scope is not None and not matches_scope(scope, self._view[1]):
            self._inputs.archive(message="工程、账号或翻译版本已变化，请回到原工程或重新选择汉化包。")
            return

        request = self._archive_request = _ArchiveRequest(path, expected_sha256, fomod)

        def finish(archive: ReleaseArchive | None, message: str = ""):
            if request is not self._archive_request or self._view != self._context():
                return
            self._archive = archive
            if archive:
                self._origin = scope or ReleaseScope(generation=self._view[1].generation)
            else:
                self._archive_request = None
            self._inputs.archive(archive, message=message)
            self._preflight()

        self._jobs.submit("检查汉化包", request.inspect, finish, lambda text: finish(None, text))

    def _address(self):
        account, scope = self._view
        if (
            self._submission.busy
            or not self._selection
            or not account
            or self._view != self._context()
            or not _compatible(self._binding, self._origin)
        ):
            return None
        selection = self._selection
        if not self._fields.updating:
            selection = Selection(selection.page, files=selection.files)
        return account, selection, self._origin or ReleaseScope(generation=scope.generation)

    def _plan(self) -> ReleasePlan | None:
        address = self._address()
        if self._archive and address:
            account, selection, scope = address
            return ReleasePlan(account, selection, self._archive, self._fields.metadata(), scope)
        return None

    def _edited(self) -> None:
        self._show_result("")
        self._review.setEnabled(False)
        if self._details.isHidden() and self._fields.name.text():
            self._details.show()
            self._start_edit.hide()
        self._debounce.start()

    def _preflight(self) -> None:
        self._debounce.stop()
        if self._submission.busy:
            return
        self._show_result("")
        account, _ = self._view
        if self._selection:
            self._inputs.page(account, self._selection, updating=self._fields.updating)
        self._inputs.guide(connected=bool(account), selected=bool(self._selection), inspected=bool(self._archive))
        if self._selection and self._archive:
            self._details.show()
        self._start_edit.setVisible(self._details.isHidden())
        self._tools.setVisible(bool(self._selection) or self._tools.isChecked())
        self._advanced.refresh()
        if not account or not self._selection or not self._archive:
            self._show_status("")
        elif not _compatible(self._binding, self._origin):
            self._show_status(_MISMATCH)
        elif not (plan := self._plan()):
            self._show_status("工程或账号已变化，请重新选择汉化页面和汉化包。")
        elif not plan.metadata.name or not plan.metadata.version:
            missing = "和".join(
                field
                for field, value in (("显示名称", plan.metadata.name), ("版本号", plan.metadata.version))
                if not value
            )
            self._show_status(f"填写{missing}后即可预览。")
        else:
            result = preflight(plan)
            self._show_status(check_messages(result, name_error_inline=True), ready=result.ready)

    def _show_status(self, message: str, *, ready: bool = False) -> None:
        busy = self._submission.busy
        self._editor.setEnabled(not busy)
        self._review.setVisible(bool(self._selection and self._archive) and not busy)
        self._review.setEnabled(ready and not busy)
        self._stop.setVisible(busy)
        self._status.setVisible(bool(message))
        self._status.setText(message)

    def _submission_changed(self, message: str) -> None:
        self._show_result("")
        plan = None if self._submission.busy else self._plan()
        self._show_status(message, ready=bool(plan and preflight(plan).ready))

    def _show_result(self, run_id: str) -> None:
        self._run_id = run_id
        self._history.setText("查看本次记录" if run_id else "发布记录")

    def _request(self) -> None:
        if plan := self._plan():
            self._submission.start((plan,))
        else:
            self._preflight()
