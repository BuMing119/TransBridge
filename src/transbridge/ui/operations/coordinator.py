# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt composition for the shared operation-plan presenter and dialog."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import logging

from PyQt6.QtWidgets import QMessageBox

from transbridge.ui.workers import ApiWorker

from .errors import OperationCompositionError
from .plan_dialog import OperationPlanDialog
from .plan_presenter import OperationPlanError, OperationPlanPresenter
from .plan_view import OperationKind

OperationDraftFactory = Callable[[object, bool, Mapping[str, object]], object]
OperationEditFactory = Callable[[object, tuple[tuple[str, str], ...]], object]
OperationDiscardFactory = Callable[[object], None]
OperationContextDialogFactory = Callable[[object, object, object | None], object]
_logger = logging.getLogger(__name__)
_CHECK_FAILURE = "无法检查文件，请核对来源、输出格式和保存位置。"


def _failure(exc, fallback=_CHECK_FAILURE):
    _logger.exception("未能准备文件操作")
    return str(exc) if isinstance(exc, OperationCompositionError) else fallback


class OperationPlanCoordinator:
    """Stable public intent facade used by menus, cards, and the FOMOD panel."""

    def __init__(
        self,
        presenter: OperationPlanPresenter,
        draft_factories: Mapping[OperationKind, OperationDraftFactory],
        *,
        owner_id: Callable[[object], str],
        edit_factories: Mapping[OperationKind, OperationEditFactory] | None = None,
        discard_factories: Mapping[OperationKind, OperationDiscardFactory] | None = None,
        preflight_worker_factory=ApiWorker,
        dialog_factory=OperationPlanDialog,
        dialog_factories: Mapping[OperationKind, OperationContextDialogFactory] | None = None,
        execution_observer: Callable[[object, str, object], None] | None = None,
        parent=None,
    ) -> None:
        self._presenter = presenter
        self._draft_factories = dict(draft_factories)
        self._owner_id = owner_id
        self._edit_factories = dict(edit_factories or {})
        self._discard_factories = dict(discard_factories or {})
        self._preflight_worker_factory = preflight_worker_factory
        self._dialog_factory = dialog_factory
        self._dialog_factories = dict(dialog_factories or {})
        self._execution_observer = execution_observer
        self._dialog_parent = parent
        self._owned_windows: dict[str, object] = {}
        self._preflight_workers: dict[str, object] = {}

    @property
    def active_window_count(self) -> int:
        return len(self._owned_windows)

    def begin_write(self, context, *, batch: bool = False, prepare_inputs=None, **values):
        return self._begin(OperationKind.WRITE, context, batch=batch, values=values, prepare_inputs=prepare_inputs)

    def begin_retry(self, context, draft):
        return self._begin(OperationKind.WRITE, context, batch=True, values={}, initial_draft=draft)

    def begin_fomod(self, context, *, batch: bool = False, parent=None, **values):
        return self._begin(OperationKind.FOMOD, context, batch=batch, values=values, parent=parent)

    def _begin(self, kind, context, *, batch, values, parent=None, prepare_inputs=None, initial_draft=None):
        parent = self._dialog_parent if parent is None else parent
        factory = self._draft_factories.get(kind)
        if factory is None:
            raise OperationPlanError("DRAFT_FACTORY_UNAVAILABLE", f"no draft factory is registered for {kind.value}")
        owner_id = self._owner_id(context)
        draft_holder = [initial_draft if initial_draft is not None else factory(context, batch, values)]
        plan = self._presenter.open(kind, draft_holder[0], owner_id=owner_id)
        context_dialog_factory = self._dialog_factories.get(kind)
        dialog = (
            self._dialog_factory(plan, parent)
            if context_dialog_factory is None
            else context_dialog_factory(plan, context, parent)
        )
        self._owned_windows[plan.session_id] = dialog
        if kind is OperationKind.WRITE and hasattr(dialog, "scheme_comparison_requested"):
            from .scheme_comparison_controller import install_scheme_comparison

            install_scheme_comparison(dialog, lambda fields: self._edit_factories[kind](draft_holder[0], fields))
        released = False
        execution_running = False
        preparing_inputs = False
        preflight_generation = 0
        pending_generation: int | None = None
        in_flight_draft: object | None = None
        retired_drafts: list[object] = []

        def release() -> None:
            self._owned_windows.pop(plan.session_id, None)

        def show_error(title: str, message: str) -> None:
            renderer = getattr(dialog, "render_preflight_error", None)
            if callable(renderer):
                renderer(message)
            else:
                QMessageBox.warning(dialog, title, message)

        def apply_edits(fields) -> None:
            edit = self._edit_factories.get(kind)
            if edit is None or not fields:
                return
            previous = draft_holder[0]
            draft_holder[0] = edit(previous, tuple(fields))
            if draft_holder[0] is not previous:
                if previous is in_flight_draft:
                    retired_drafts.append(previous)
                else:
                    self._discard_factories.get(kind, lambda _draft: None)(previous)
            edited = self._presenter.edit(plan.session_id, draft_holder[0], owner_id=owner_id)
            dialog.render_plan(edited)

        def check(fields) -> None:
            nonlocal preflight_generation, pending_generation
            if released or execution_running:
                return
            try:
                apply_edits(fields)
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                show_error("文件检查失败", _failure(exc))
                return
            if not bool(getattr(dialog, "requires_async_preflight", False)):
                try:
                    dialog.render_preflight(self._presenter.preflight(plan.session_id, owner_id=owner_id))
                except (OSError, RuntimeError, TypeError, ValueError) as exc:
                    show_error("文件检查失败", _failure(exc))
                return
            preflight_generation += 1
            generation = preflight_generation
            if plan.session_id in self._preflight_workers:
                pending_generation = generation
                running = getattr(dialog, "set_preflight_running", None)
                if callable(running):
                    running(True)
                return
            start_remote_preflight(generation)

        def preflight(_session_id, fields) -> None:
            nonlocal preparing_inputs
            if released or execution_running or preparing_inputs:
                return
            if prepare_inputs is None:
                check(fields)
                return
            if plan.session_id in self._preflight_workers:
                return
            preparing_inputs = True
            running = getattr(dialog, "set_preflight_running", lambda _value: None)
            running(True)

            def unavailable(message):
                nonlocal preparing_inputs
                preparing_inputs = False
                if not released:
                    running(False)
                    if message:
                        show_error("无法准备导出输入", str(message))

            def ready(prepared_context):
                if released:
                    return
                try:
                    if prepared_context is not None:
                        replacement = factory(prepared_context, batch, values)
                        self._discard_factories.get(kind, lambda _draft: None)(draft_holder[0])
                        draft_holder[0] = replacement
                except (OSError, RuntimeError, TypeError, ValueError) as exc:
                    unavailable(_failure(exc))
                    return
                unavailable(None)
                check(fields)

            try:
                prepare_inputs(dict(fields), ready, unavailable, lambda: not released, parent=dialog)
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                unavailable(_failure(exc))

        def start_remote_preflight(generation: int) -> None:
            nonlocal in_flight_draft, pending_generation
            pending_generation = None
            captured_draft = draft_holder[0]
            in_flight_draft = captured_draft
            running = getattr(dialog, "set_preflight_running", None)
            if callable(running):
                running(True)
            worker = self._preflight_worker_factory(
                lambda: self._presenter.preflight(plan.session_id, owner_id=owner_id)
            )
            self._preflight_workers[plan.session_id] = worker

            def on_result(result) -> None:
                if self._owned_windows.get(plan.session_id) is dialog and generation == preflight_generation:
                    dialog.render_preflight(result)

            def on_error(_message) -> None:
                if self._owned_windows.get(plan.session_id) is dialog and generation == preflight_generation:
                    show_error("文件检查失败", _CHECK_FAILURE)

            def on_finished() -> None:
                nonlocal in_flight_draft
                self._preflight_workers.pop(plan.session_id, None)
                in_flight_draft = None
                discard = self._discard_factories.get(kind, lambda _draft: None)
                pending_discards = list(retired_drafts)
                retired_drafts.clear()
                if self._owned_windows.get(plan.session_id) is not dialog:
                    pending_discards.append(captured_draft)
                elif pending_generation is not None:
                    start_remote_preflight(pending_generation)
                elif callable(running):
                    running(False)
                unique_discards: list[object] = []
                for retired in pending_discards:
                    if not any(retired is existing for existing in unique_discards):
                        unique_discards.append(retired)
                for retired in unique_discards:
                    discard(retired)
                delete_later = getattr(worker, "deleteLater", None)
                if callable(delete_later):
                    delete_later()

            worker.result.connect(on_result)
            worker.error.connect(on_error)
            worker.finished.connect(on_finished)
            worker.start()

        def return_to_edit(_session_id, fields) -> None:
            if released or execution_running:
                return
            try:
                apply_edits(fields)
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                show_error("无法返回编辑", _failure(exc))

        def invalidate_confirmation() -> None:
            if not released and not execution_running:
                self._presenter.edit(plan.session_id, draft_holder[0], owner_id=owner_id)

        def confirm(_session_id, token) -> None:
            nonlocal execution_running
            if released or execution_running:
                return
            running = getattr(dialog, "set_execution_running", None)
            retain_session = callable(running) and self._execution_observer is not None
            if retain_session:
                execution_running = True
                running(True)
            try:
                ref = self._presenter.confirm(plan.session_id, token, owner_id=owner_id, retain_session=retain_session)
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                if retain_session:
                    execution_running = False
                    running(False)
                show_error("无法开始操作", _failure(exc, "无法开始操作，请检查文件选项并核对最新任务结果。"))
                return
            if retain_session:
                self._execution_observer(ref, owner_id, dialog)
                return
            dialog.accept()
            release()

        def execution_finished() -> None:
            nonlocal execution_running
            execution_running = False

        def cancel() -> None:
            nonlocal released
            if released:
                return
            released = True
            try:
                self._presenter.cancel(plan.session_id, owner_id=owner_id)
            except OperationPlanError:
                pass
            if draft_holder[0] is in_flight_draft:
                retired_drafts.append(draft_holder[0])
            else:
                self._discard_factories.get(kind, lambda _draft: None)(draft_holder[0])
            release()

        def destroyed(*_args) -> None:
            # Parent teardown may destroy a non-modal plan without emitting
            # rejected; still discard the presenter session without effects.
            cancel()

        dialog.preflight_requested.connect(preflight)
        dialog.return_to_edit_requested.connect(return_to_edit)
        dialog.confirm_requested.connect(confirm)
        input_changed_signal = getattr(dialog, "plan_input_changed", None)
        if input_changed_signal is not None and hasattr(input_changed_signal, "connect"):
            input_changed_signal.connect(invalidate_confirmation)
        dialog.rejected.connect(cancel)
        finished_signal = getattr(dialog, "finished", None)
        if finished_signal is not None and hasattr(finished_signal, "connect"):
            finished_signal.connect(lambda _result: cancel())
        execution_finished_signal = getattr(dialog, "execution_finished", None)
        if execution_finished_signal is not None and hasattr(execution_finished_signal, "connect"):
            execution_finished_signal.connect(execution_finished)
        destroyed_signal = getattr(dialog, "destroyed", None)
        if destroyed_signal is not None and hasattr(destroyed_signal, "connect"):
            destroyed_signal.connect(destroyed)
        dialog.show()
        raise_window = getattr(dialog, "raise_", None)
        if callable(raise_window):
            raise_window()
        activate = getattr(dialog, "activateWindow", None)
        if callable(activate):
            activate()
        return dialog
