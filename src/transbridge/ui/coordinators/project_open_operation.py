# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own background activation and the single Qt project-view installation."""

from __future__ import annotations

from dataclasses import dataclass, replace
import logging

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QMessageBox

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult
from transbridge.application.projects import DirtyDecision
from transbridge.application.projects.save_result import translations_were_saved
from transbridge.ui.project_feedback import INCOMPLETE_SAVE_NOTICE, project_failure, project_warnings
from transbridge.ui.project_view_binding import ProjectViewState, prepare_project_view
from transbridge.ui.projection_consistency import PreparedProjectionConsistency
from transbridge.ui.source_hydration import prepare_project_slots
from transbridge.ui.workers import ApiWorker

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OpenedProjectView:
    result: object
    snapshot: object = None
    state: object = None
    failure_hint: str = "无法打开工程，请检查工程文件。"


@dataclass(frozen=True, slots=True)
class PreparedWorkbenchView:
    slots: tuple
    state: ProjectViewState


def _prepare_workbench_view(hydrations, candidate):
    slots = prepare_project_slots(hydrations, candidate)
    state = prepare_project_view(candidate)
    evidence = PreparedProjectionConsistency(candidate, (slot for _, slot in slots))
    return PreparedWorkbenchView(slots, replace(state, consistency=evidence))


def _prepare_paged_workbench_view(reader, candidate):
    from transbridge.ui.project_rows import build_paged_slots

    slots = build_paged_slots(reader)
    state = prepare_project_view(candidate)
    return PreparedWorkbenchView(slots, replace(state, initial_source_key=next(iter(dict(slots)), None)))


class ProjectOpenOperation(QObject):
    def __init__(self, host, restore_sources, reopen) -> None:
        super().__init__(host if isinstance(host, QObject) else None)
        self.host = host
        self.restore_sources = restore_sources
        self.reopen = reopen
        self.recovery_dialog = None
        self.worker = None
        self.token = None
        self.outcome = None
        self.error = None
        self._authority_committed = False
        self._save_warning = None

    def start(
        self,
        prepare,
        *,
        dirty_decision,
        success_verb,
        show_error_dialog=True,
        on_success=None,
        on_failure=None,
        request_context=None,
        source_token=None,
        view_token=None,
        refresh_identity=None,
        allow_reload=True,
        prior_notes=(),
        interactive=True,
        before_activate=None,
    ) -> bool:
        host = self.host
        if host.project_open_worker is not None or (
            view_token is None and getattr(host.context, "project_opening", False)
        ):
            host.show_message("已有项目正在后台打开，请稍候。")
            return False
        if host.save_worker is not None or getattr(host, "foreground_worker", None) is not None:
            host.show_message("另一项后台操作仍在进行，请稍候再打开其他项目。")
            return False
        if getattr(host, "close_pending", False):
            return False
        self.success_verb = success_verb
        self._interactive = interactive
        self.show_error_dialog = show_error_dialog
        self.on_success = on_success
        self.on_failure = on_failure
        self.outcome = self.error = None
        self._authority_committed = source_token is not None or refresh_identity is not None
        self._allow_reload = allow_reload
        self._prior_notes = prior_notes
        self._source_token = source_token
        self._target = refresh_identity
        self._execution_context = host.runtime_context if request_context is None else request_context
        self._refresh_projection = None
        self._save_warning = None
        self.token = None
        begin = getattr(host.context, "begin_project_open", None)
        projection = None
        expected = ...
        if begin is not None:
            projection = host.app_runtime.use_cases.resolve("project_projection")
            expected = (
                None
                if host.context.active_project_id is None
                else (
                    host.context.active_project_id,
                    host.context.project_revision,
                    host.context.active_variant_id,
                    host.context.variant_revision,
                )
            )
            self.token = begin() if view_token is None else view_token
        if self._authority_committed:
            self._refresh_projection = projection
            self._target = refresh_identity or host.context.active_version_identity
        self._set_enabled(False)
        self._progress(0, 0, "正在恢复更新后的来源视图…" if source_token else "正在校验并加载本地工程…")
        execution_context = self._execution_context
        source_key = host.context.active_key if self._authority_committed else None

        def run():
            if dirty_decision is DirtyDecision.SAVE:
                # Hydration must read the saved source registry, including any
                # plugins just added to this same project. Guard the user's
                # save choice against navigation or edits before the worker runs.
                saved = host.project_commands.save(execution_context, expected_active_signature=expected)
                if not saved.is_success and not translations_were_saved(saved):
                    return OpenedProjectView(saved, failure_hint="当前工程未能保存，尚未切换。请先重试保存。")
                if translations_were_saved(saved):
                    self._save_warning = INCOMPLETE_SAVE_NOTICE
            prepared = prepare()
            if not prepared.is_success or prepared.value is None:
                return OpenedProjectView(prepared)
            if self._refresh_projection is not None:
                recovery = getattr(prepared.value, "recovery", None)
                if recovery is not None:
                    return OpenedProjectView(OperationResult.completed({"recovery": recovery}))
                return _prepare_replaced_source_view(
                    prepared.value, projection, self._target, source_token, source_key, execution_context
                )
            worker.progress.emit(0, 0, "正在加载项目版本并准备工作台…")
            options = {"dirty_decision": dirty_decision}
            if self.token is not None:
                records = getattr(prepared.value, "records", None)
                reader = getattr(records, "paged_read", None)

                def prepare_view(candidate):
                    view = (
                        _prepare_workbench_view(prepared.value.hydrations, candidate)
                        if reader is None
                        else _prepare_paged_workbench_view(reader, candidate)
                    )
                    # The lifecycle can still release the candidate and leases here.
                    if before_activate is not None:
                        before_activate()
                    return view

                options.update(prepare_view=prepare_view, expected_active_signature=expected)
            opened = host.current_project_opener.activate(prepared.value, execution_context, **options)
            if not opened.is_success or opened.value is None or opened.value.get("recovery") is not None:
                return OpenedProjectView(opened)
            self._authority_committed = True
            self._target = opened.value.get("project_id"), opened.value.get("variant_id")
            snapshot = None if projection is None else projection.snapshot()
            state = None
            if self.token is not None:
                payload = opened.value["view_payload"]
                state = payload.state.committed(snapshot)
                if state.consistency is not None:
                    state.consistency.acknowledge(snapshot, (slot for _, slot in payload.slots))
            return OpenedProjectView(opened, snapshot, state)

        try:
            worker = ApiWorker(run, route_http_errors=False)
            self.worker = host.project_open_worker = worker
            worker.progress.connect(self._progress)
            worker.result.connect(self._received)
            worker.error.connect(self._failed)
            worker.finished.connect(self._finished)
            host.workers.append(worker)
            worker.start()
        except Exception as exc:
            logger.exception("Could not start the project-open worker")
            self.error = str(exc)
            self._finished()
            # Committed refreshes and non-interactive callers own their completion, even on startup errors.
            return self._authority_committed or not self._interactive
        return True

    def refresh(self, identity, *, request_context, **options):
        """Only read the committed catalogue. Never call save or switch again."""
        if not identity or self.host.context.active_version_identity != identity:
            return False
        opener = self.host.current_project_opener
        return self.start(
            lambda: opener.prepare_identity(*identity, request_context, paged=True),
            dirty_decision=None,
            request_context=request_context,
            refresh_identity=identity,
            **options,
        )

    def _reload(self, notes):
        host, context = self.host, self.host.context
        if (
            not self._allow_reload
            or not self._authority_committed
            or getattr(host, "close_pending", False)
            or not getattr(host.current_project_opener, "supports_paged_workbench", False)
            or self._target != context.active_version_identity
            or context.project_opening
            or host.save_worker is not None
            or getattr(host, "foreground_worker", None) is not None
        ):
            return False
        logger.info("Reloading the committed project view once after installation failed")
        # start() delivers its own failure if worker startup fails.
        self.refresh(
            self._target,
            request_context=self._execution_context,
            source_token=self._source_token,
            allow_reload=False,
            success_verb=self.success_verb,
            show_error_dialog=self.show_error_dialog,
            on_success=self.on_success,
            on_failure=self.on_failure,
            prior_notes=notes,
            interactive=self._interactive,
        )
        return True

    def _set_enabled(self, enabled):
        setter = getattr(self.host.workbench, "setEnabled", None)
        if setter is not None and not (enabled and getattr(self.host, "close_pending", False)):
            setter(enabled)

    def _progress(self, _current, _total, message):
        if getattr(self.host, "close_pending", False) or self._superseded():
            return
        self.host.workbench.show_step2_progress(0, message)
        show = getattr(self.host, "show_project_open_progress", None)
        if show is not None:
            show(message)

    def _received(self, value):
        self.outcome = value

    def _failed(self, error):
        self.error = error

    def _superseded(self):
        generation = getattr(self.host.context, "project_open_generation", self.token)
        return self.token is not None and generation != self.token

    def _discard_superseded(self):
        host, view = self.host, self.host.context
        logger.info("Ignoring a superseded project-open result for generation %s", self.token)
        if host.project_open_worker is self.worker:
            host.project_open_worker = None
        self.worker = self.token = self.outcome = None
        if host.project_open_worker is not None or view.project_opening or getattr(host, "close_pending", False):
            return
        if not view.project_view_failed and (view.slots or not view.project_sources):
            return
        view.project_view_failed = True
        self._set_enabled(False)
        if (
            self._allow_reload
            and getattr(host.current_project_opener, "supports_paged_workbench", False)
            and view.active_version_identity
            and not view.dirty
            and self.refresh(
                view.active_version_identity,
                request_context=host.runtime_context,
                allow_reload=False,
                success_verb=None,
                show_error_dialog=False,
                interactive=self._interactive,
            )
        ):
            return
        host.workbench.hide_step2_progress()
        host.show_message("无法显示当前工程。请核对未保存的修改后重新打开工程。")

    def _finished(self):
        worker = self.worker
        if self._superseded() or self.host.project_open_worker is not worker:
            notify = None if self._interactive else self.on_failure
            self._discard_superseded()
            if notify is not None:
                notify("PROJECT_CHANGED", "工程切换已被其他操作取代。")
            return
        opened = None
        failure = None
        warnings = ()
        try:
            if self.error is not None:
                logger.error("Project open worker failed: %s", self.error)
                failure = ("PROJECT_OPEN_FAILED", "未能打开工程。请检查工程文件后重试。")
            elif self.outcome is None:
                failure = ("PROJECT_OPEN_FAILED", "项目加载未返回结果，请重试。")
            else:
                bundle = self.outcome
                result = bundle.result
                if not result.is_success or result.value is None:
                    code = result.diagnostics[0].code if result.diagnostics else "PROJECT_OPEN_FAILED"
                    failure = (code, project_failure(result, bundle.failure_hint))
                else:
                    opened = result.value
                    warnings = project_warnings(result, "请核对工程中的来源文件和译文。")
                    if opened.get("recovery") is None:
                        if (
                            self._refresh_projection is not None
                            and self._refresh_projection.snapshot() is not bundle.snapshot
                        ):
                            failure = ("PROJECT_VIEW_STALE", "恢复期间工程有新修改，请重试刷新工作台。")
                        elif self.token is not None:
                            options = {"recover_source_update": True} if self._refresh_projection is not None else {}
                            installed = self.host.context.install_project_open(
                                self.token, bundle.snapshot, opened["view_payload"].slots, state=bundle.state, **options
                            )
                            if not installed:
                                message = (
                                    "恢复期间工程有新修改，请重试刷新工作台。"
                                    if self._refresh_projection is not None
                                    else "工程已发生变化，请重新打开以加载最新内容。"
                                )
                                failure = ("PROJECT_VIEW_STALE", message)
                        else:
                            error = self.restore_sources(opened["sources"], opened.get("hydrations"))
                            if error is not None:
                                failure = ("PROJECT_HYDRATION_FAILED", error)
        except Exception:
            logger.exception("Could not install the prepared project view")
            failure = ("PROJECT_VIEW_INSTALL_FAILED", "无法显示工程内容，请重新打开工程。")
        finally:
            if failure is not None and self._authority_committed:
                self.host.context.project_view_failed = True
            recovery = None if opened is None else opened.get("recovery")
            if recovery is not None and self._authority_committed:
                self.host.context.project_view_failed = True
            if self.token is not None:
                try:
                    self.host.context.finish_project_open(self.token)
                    if (
                        failure is None
                        and recovery is None
                        and getattr(self.host.context, "project_view_failed", False)
                    ):
                        failure = ("PROJECT_VIEW_STALE", "工程内容在工作台恢复期间发生变化，请重新打开工程。")
                except Exception:
                    logger.exception("Could not finish the project view transaction")
                    self.host.context.project_view_failed = True
                    failure = ("PROJECT_VIEW_INSTALL_FAILED", "无法显示工程内容，请重新打开工程。")
            self.token = None
            self.outcome = None
            if self.host.project_open_worker is worker:
                self.host.project_open_worker = None
            self.worker = None
            self.host.workbench.hide_step2_progress()
            hide = getattr(self.host, "hide_project_open_progress", None)
            if hide is not None:
                hide()
            self._set_enabled(not getattr(self.host.context, "project_view_failed", False))
        notes = self._prior_notes + (() if self._save_warning is None else (self._save_warning,)) + warnings
        if failure is not None:
            logger.warning("Project view failed (%s): %s", *failure)
            if self._reload(notes):
                return
            if self._authority_committed:
                status = "来源已更新" if self._source_token is not None else "工程已切换"
                advice = "请重新打开工程。" if self._interactive else ""
                failure = (failure[0], f"{status}，但无法显示最新内容。{advice}")
            elif not self._interactive:
                from .workbench_project_ops import navigation_failure

                failure = (failure[0], navigation_failure(failure[0], "无法确认工程切换结果。"))
            self._show_failure(*failure)
        elif getattr(self.host, "close_pending", False):
            self._show_failure("BINDING_EXPIRED", "窗口正在关闭，无法确认工程切换结果。")
        elif opened is not None:
            if recovery is not None:
                if self._interactive:
                    self.show_recovery(recovery, on_failure=self.on_failure)
                else:
                    self._show_failure("PROJECT_SOURCE_RECOVERY_AVAILABLE", "工程需要恢复，尚未作为可编辑工程打开。")
            else:
                if self.success_verb:
                    self.host.show_message("\n".join((f"项目「{opened['name']}」{self.success_verb}", *notes)))
                if self.on_success is not None:
                    self.on_success(opened)

    def _show_failure(self, code, message):
        if not self._interactive:
            if self.on_failure is not None:
                self.on_failure(code, message)
            return
        if getattr(self.host, "close_pending", False):
            return
        if self.show_error_dialog:
            QMessageBox.warning(self.host, "无法打开项目", message)
        elif self.on_failure is None:
            self.host.show_message(message)
        if self.on_failure is not None:
            self.on_failure(code, message)

    def show_recovery(self, recovery, *, on_failure=None):
        from transbridge.ui.project_recovery import ProjectRecoveryDialog

        notice = f"项目「{recovery.name}」已打开只读恢复视图。"
        if on_failure is not None:
            on_failure("PROJECT_SOURCE_RECOVERY_AVAILABLE", notice)
        else:
            self.host.show_message(notice)
        dialog = ProjectRecoveryDialog(recovery, self.host)
        source_updates = getattr(self.host, "source_update_coordinator", None)
        if source_updates is not None and not getattr(self.host.context, "project_view_failed", False):
            dialog.source_update_requested.connect(lambda: source_updates.start_recovery(recovery))
        else:
            dialog.update_source_button.setEnabled(False)
        self.recovery_dialog = dialog
        dialog.accepted.connect(lambda: QTimer.singleShot(0, lambda: self.reopen(recovery.project_path)))
        dialog.finished.connect(lambda _result: setattr(self, "recovery_dialog", None))
        dialog.open()


def _prepare_replaced_source_view(prepared, projection, identity, committed, source_key, context):
    """Combine the saved source catalogue with the latest working-copy projection."""
    reader = prepared.records.paged_read
    snapshot = projection.snapshot()
    values = {} if snapshot is None else snapshot.values
    token = reader.token
    if (
        identity != (token.project_id.value, token.variant_id.value)
        or (
            committed is not None
            and (
                token.project_id != committed.project_id
                or token.variant_id != committed.variant_id
                or token.project_revision < committed.project_revision
                or token.variant_revision < committed.variant_revision
            )
        )
        or (values.get("project_id"), values.get("variant_id")) != (token.project_id.value, token.variant_id.value)
        or (values.get("persisted_project_revision"), values.get("persisted_variant_revision"))
        != (token.project_revision, token.variant_revision)
        or values.get("project_revision") != token.project_revision
    ):
        error = DomainError(ErrorCategory.CONFLICT, "PROJECT_VIEW_STALE", "工程版本已变化，请重试刷新工作台。")
        return OpenedProjectView(OperationResult.failed(error, run_id=context.run_id))
    view = _prepare_paged_workbench_view(reader, snapshot)
    if source_key in dict(view.slots):
        view = replace(view, state=replace(view.state, initial_source_key=source_key))
    result = OperationResult.completed(
        {"name": prepared.name, "view_payload": view, "project_id": identity[0], "variant_id": identity[1]},
        run_id=context.run_id,
    )
    return OpenedProjectView(result, snapshot, view.state)
