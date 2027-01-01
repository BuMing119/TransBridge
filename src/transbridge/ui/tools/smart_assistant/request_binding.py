# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt projection and model-round wiring for the application request service."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from transbridge.application.assistant_agents.capabilities import AGENT_CONTROLS, DELEGATE, READ_AGENT
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.turns import accept_turn
from transbridge.config.model_presets import ModelPresetStore
from transbridge.smart_assistant.native_tools import build_native_tool_definitions
from transbridge.smart_assistant.request_protocol import (
    COVERAGE_TOOL,
    HISTORY_RETRIEVAL_TOOL,
    RETRIEVAL_TOOL,
    ROUTING_TOOL,
    STATE_RETRIEVAL_TOOL,
)

from .main_model_selector import MainModelSelector
from .request_answer_binding import RequestAnswerBinding
from .request_background import RequestBackground
from .request_confirmation_binding import RequestConfirmationBinding
from .request_context_preparation import RequestContextPreparation
from .request_control_binding import RequestControlBinding
from .request_failure import pause_failed_turn
from .request_input_binding import RequestInputBinding
from .request_list_view import RequestListView
from .request_management_binding import RequestManagementBinding
from .request_priority import RequestPriority
from .request_session_loading import RequestSessionLoading
from .request_undo_binding import RequestUndoBinding
from .session_execution_access import ensure_execution, execution_allowed
from .submission_scope import capture_selection


class RequestBinding(QObject):
    delivered = pyqtSignal(object)

    def __init__(self, facade, service, *, model_budget, chat, set_scopes, theme):
        super().__init__(facade)
        self.facade = facade
        self.service = service
        self._model_budget = model_budget
        self.chat = chat
        self.answers = RequestAnswerBinding(self)
        self.confirmations = RequestConfirmationBinding(self)
        self.context_preparation = RequestContextPreparation(self)
        self.management = RequestManagementBinding(self)
        self.session_loading = RequestSessionLoading(self)
        self.view_id = uuid4().hex
        self.context = None
        self._stopped_sessions = {}
        self.admission = None
        self.batch = None
        self.gate = None
        self._closed = False
        self._accepting = 0
        self._prepared_turn = None
        self._active = True
        self._user_stopped = False
        self.priority = RequestPriority()
        self._turn_generation = 0
        self._queue = ThreadPoolExecutor(max_workers=1, thread_name_prefix="assistant-input")
        self.models = MainModelSelector(self, ModelPresetStore())
        self.inputs = RequestInputBinding(self)
        self.background = RequestBackground(self)
        self.control_results = RequestControlBinding(self)
        self.delivered.connect(lambda callback: callback())
        self._unsubscribe = service.subscribe(lambda sid: self.delivered.emit(lambda: self._changed(sid)))
        self.view = RequestListView(facade, theme=theme)
        self.view.message_scopes_changed.connect(set_scopes)
        self.undo = RequestUndoBinding(self)
        self.view.undo_round.connect(self.undo.request)
        self.view.control.connect(self.control)
        self.view.clarify.connect(self.management.clarify)
        self.view.stop_generation.connect(self.management.stop_generation)
        self.view.retry_input.connect(self.management.retry_inputs)
        self.view.timeline.connect(self.management.show_timeline)
        self.view.hide()

    @property
    def closed(self):
        return self._closed

    @property
    def active(self):
        return self._active

    @property
    def is_processing(self) -> bool:
        return self._accepting > 0 or self.admission is not None

    @property
    def stage(self):
        return None if self.admission is None else self.admission.stage

    @property
    def _user_stopped(self):
        return self._stopped_sessions.get(getattr(self.context, "session_id", None), False)

    @_user_stopped.setter
    def _user_stopped(self, value):
        self._stopped_sessions[getattr(self.context, "session_id", None)] = bool(value)

    def load(self, values):
        self.session_loading.load(values)

    def submit(self, text, *, attachments=None, skill_context=None):
        return self.inputs.submit(text, attachments=attachments, skill_context=skill_context)

    def _selection(self):
        return capture_selection(self.facade.context, warn=self.facade.add_system_message)

    def refresh(self):
        if self.context is not None and self.context.session_id and not self._closed:
            if not self.session_loading.refresh_preview():
                self.management.refresh()

    def _changed(self, session_id):
        if self.context is not None and self.context.session_id == session_id:
            self.refresh()
            self.wake(session_id)

    def wake(self, session_id=None):
        if (
            self._closed
            or self._user_stopped
            or not self._active
            or self.context is None
            or self._accepting
            or self.admission is not None
            or self.session_loading.preview
            or not execution_allowed(self.facade)
        ):
            return
        if session_id is not None and session_id != self.context.session_id:
            return
        QTimer.singleShot(0, self._next)

    def _next(self):
        if (
            self._closed
            or self._user_stopped
            or not self._active
            or self.context is None
            or self._accepting
            or self.admission is not None
            or self.session_loading.preview
            or not execution_allowed(self.facade)
        ):
            return
        from .request_turn_selection import select_next

        select_next(self)

    def accept_execution(self, admission):
        self.admission = admission
        self._set_gate()

    def discard_execution(self, admission):
        if self.admission == admission:
            self.admission = self.gate = None

    def _set_gate(self):
        from transbridge.smart_assistant.request_execution import RequestExecutionGate

        self.gate = RequestExecutionGate(self.service, self.context, self.admission)

    def _persist_selection(self, selection):
        accept_turn(self.service, self.context, selection)

    def preparation_failed(self, error):
        from .request_context_status import preparation_failed

        return preparation_failed(self, error)

    def prepare_model_input(
        self,
        history,
        max_tokens,
        *,
        context_window=None,
        defer_assembly=False,
        workspace_snapshot=None,
    ):
        from transbridge.smart_assistant.request_model_input import RequestModelInput
        from transbridge.smart_assistant.request_router import routing_messages

        if self.session_loading.preview or not execution_allowed(self.facade):
            raise RequestError("SESSION_CONTEXT_SCOPE_MISMATCH", "请先切换到此对话对应的工程后继续处理。")
        if self.admission is None:
            raise RequestError("TURN_LEASE_STALE", "no request admitted for this model turn")
        self.service.scheduler.validate(self.admission)
        state = self.service.state(self.context)
        if self.stage == "execution":
            from transbridge.application.assistant_requests.model_scope import scoped_history, scoped_state
            from transbridge.application.assistant_requests.scheduler import ready_item_ids

            current = next(r for r in self.service.requests(state) if r.request_id == self.admission.request_id)
            history = scoped_history(state, history, current.model_binding)
            state = scoped_state(state, current.model_binding)
            if current.terminal:
                self.release()
                self.wake()
                return [], ()
            if (
                current.revision != self.admission.request_revision
                or current.lease_epoch != self.admission.request_lease_epoch
            ):
                raise RequestError("TURN_LEASE_STALE", "request changed while preparing model context")
            if current.pause_reasons or (
                self._prepared_turn != self.admission.turn_id
                and not set(self.admission.ready_item_ids) <= set(ready_item_ids(current))
            ):
                self.release()
                self.wake()
                return [], ()
        agents = getattr(self.service, "agent_runtime", None)
        tools = build_native_tool_definitions(
            self.chat.conversation.get_loaded_tool_namespaces(),
            request_stage=self.stage,
            delegation=DELEGATE in self.admission.allowed_tools and bool(agents and agents.enabled),
            agent_runtime=agents,
            agent_results=READ_AGENT in self.admission.allowed_tools,
            investigation_edit="edit_translation" in self.admission.allowed_tools,
        )
        tools = self.answers.tools(tools)
        if self.stage == "execution" and self._prepared_turn == self.admission.turn_id:
            request_id = self.admission.request_id
            self.service.scheduler.release(self.admission)
            self.admission = None
            selected = self.service.scheduler.select_next_turn(
                self.context.session_id,
                self.view_id,
                tuple(request for request in self.service.requests(state) if request.request_id == request_id),
                allowed_tools=tuple(t.name for t in tools),
            )
            if selected is None:
                raise RequestError("REQUEST_NOT_READY", "request is waiting or its automatic turn limit was reached")
            self.admission = selected.admission
            self._persist_selection(selected)
            self._set_gate()
        self._prepared_turn = self.admission.turn_id
        budget = self._model_budget(max_tokens, context_window=context_window)
        if self.stage == "routing":
            messages = routing_messages(
                self.batch,
                self.service.requests(state),
                state=state,
                history=history,
                model_catalog=(
                    agents.desktop_catalog.public_catalog(self.batch.batch_id, self.batch.model_binding)
                    if getattr(agents, "desktop", False)
                    else None
                ),
                resume_enabled=bool(agents and agents.enabled and getattr(agents, "resume_enabled", False)),
                messaging_enabled=bool(agents and agents.enabled and getattr(agents, "messaging_enabled", False)),
            )
            prepared = RequestModelInput(tuple(messages), tools, budget)
            return prepared if defer_assembly else prepared.assemble()
        request = next(r for r in self.service.requests(state) if r.request_id == self.admission.request_id)
        from transbridge.application.assistant_context.state_projection import decision_context

        constraints = decision_context(request, self.admission, state)
        if DELEGATE in self.admission.allowed_tools and agents and agents.enabled:
            from transbridge.smart_assistant.agents.agent_protocol import (
                investigation_context,
                investigation_tools,
                scope_investigation_tools,
            )

            if not defer_assembly:
                constraints.update(investigation_context(agents, request, state, self.admission, context=self.context))
                tools = scope_investigation_tools(tools, constraints)
            tools = investigation_tools(tools, agents, request, self.admission)
        if workspace_snapshot is not None:
            constraints["workspace_snapshot"] = workspace_snapshot
        prepared = RequestModelInput(
            tuple(history),
            tools,
            budget,
            request=request,
            request_state=constraints,
            requests=self.service.requests(state),
            message_owners={**state.get("result_owners", {}), **state.get("message_owners", {})},
        )
        return prepared if defer_assembly else prepared.assemble()

    def handle_response(self, parsed, turn):
        """Return true for independently handled control; business response uses controller."""
        try:
            control = parsed.get("control")
            conversation = self.chat.conversation
            if control == ROUTING_TOOL:
                self.control_results.start(parsed)
                return True
            if control == COVERAGE_TOOL:
                self.answers.accept(parsed, turn)
                return True
            if control == HISTORY_RETRIEVAL_TOOL:
                from .request_history_binding import retrieve_history

                retrieve_history(self, parsed)
                return True
            if control == STATE_RETRIEVAL_TOOL:
                from .request_state_binding import retrieve_state

                retrieve_state(self, parsed)
                return True
            if control in AGENT_CONTROLS or control == RETRIEVAL_TOOL:
                self.control_results.start(parsed)
                return True
            if not parsed.get("steps"):
                if self.answers.recover(turn):
                    return True
                raise RequestError("ANSWER_INCOMPLETE", "回答未附完成声明，请点击继续重试。")
            self.service.scheduler.validate(self.admission)
            self.service.save_history(self.context, conversation.get_transcript(), request_id=self.admission.request_id)
            if parsed.get("mode") == "plan":
                self.gate.validate_proposal(parsed["steps"])
            else:
                self.gate.prepare_steps(parsed["steps"])
            return False
        except Exception as exc:
            self.chat.conversation.close_pending_tool_calls("操作未完成，请先核对操作记录。")
            self.fail(exc)
            return True

    def after_business_response(self, parsed):
        self.confirmations.capture(parsed)

    def confirmation_validator(self, *, accepted=True):
        return self.confirmations.validator(accepted=accepted)

    def control(self, request_id, command, *, retry=None):
        requires_scope = command not in {"pause", "cancel"}
        if requires_scope:
            if not ensure_execution(
                self.facade, "继续处理任务", lambda: self.control(request_id, command, retry=retry)
            ):
                return
            if self.session_loading.preview:
                return
        if command == "retry_context":
            self.management.retry_context(request_id)
            return
        context = self.context
        if command in {"resume", "restart"}:
            self._user_stopped = False
        self.interrupt()

        def apply():
            if requires_scope and (self.context != context or not execution_allowed(self.facade)):
                raise RequestError("SESSION_CONTEXT_SCOPE_MISMATCH", "工程已切换，请回到此对话对应的工程后重试。")
            if command == "resume" and retry is None:
                from transbridge.application.assistant_context.admission import clear_wait

                clear_wait(self.service, context, request_id)
            request = next(r for r in self.service.requests(self.service.state(context)) if r.request_id == request_id)
            if retry is not None:
                retry.validate(request)
            if command not in {"reconcile", "reassign", "restart"} and not (command == "resume" and request.terminal):
                updated = self.service.command(context, request_id, command, request.revision)
                if command in {"pause", "resume"}:
                    from transbridge.smart_assistant.tools.request_task_control import control_request_tasks
                    from transbridge.smart_assistant.tools.task_manager import TaskManager

                    control_request_tasks(TaskManager(), self.service, context, updated, command)
            return request

        def received(request):
            if requires_scope and not execution_allowed(self.facade):
                return
            if command == "reconcile":
                from .request_outcome_binding import reconcile_outcome

                reconcile_outcome(self, request_id)
            elif command == "reassign":
                self.management.reassign(request_id)
            elif command == "restart" or (command == "resume" and request.terminal):
                self.management.restart(request, confirm=command == "restart")
            elif command != "resume" or not self.confirmations.restore(request_id):
                self.wake()
            if command == "cancel":
                self.undo.stopped(request_id)
            self.refresh()

        self.background.submit(apply, received, context=context)

    def release(self, *, interrupt=True):
        self._turn_generation += 1
        self.answers.reset()
        self.control_results.cancel()
        self.undo.invalidate()
        admission, gate = self.admission, self.gate
        # A confirmation can be clicked before the background writer runs.
        # A commit may own the scheduler lock, so the UI must never wait for it.
        if admission is not None and not self.service.scheduler.release(admission, wait=False):
            self.confirmations.releasing(admission)
        # A fast worker may deliver its result inline during callback registration.
        self.admission = self.batch = self.gate = None
        if admission is not None:
            context, generation, view_id = self.context, self._turn_generation, self.view_id

            def current():
                return (
                    not self._closed
                    and self._active
                    and self.context == context
                    and self.view_id == view_id
                    and self._turn_generation == generation
                    and self.admission is None
                )

            def release_turn():
                self.service.scheduler.release(admission)
                if gate is not None:
                    gate.interrupt_steps()

            def release_failed(error):
                if not current():
                    return
                # Release succeeded even if step receipts could not be saved. Drop
                # queued confirmation authority without dispatching its UI waiters.
                self.chat.invalidate_pending()
                self.fail(error)

            def released(_result):
                if current():
                    self.confirmations.released(admission)
                    if current():
                        self.wake()

            self.background.submit(
                release_turn,
                released,
                context=context,
                failed=release_failed,
                settled=lambda: self.confirmations.discard_release(admission),
            )
        if interrupt:
            self.chat.controller.handle_round_interrupted()
        self.refresh()

    def interrupt(self):
        review = getattr(self, "result_review", None)
        if review is not None:
            review.invalidate()
        self.context_preparation.cancel()
        self.release()
        self.chat.invalidate_pending()
        self.chat.abort_execution()

    def fail(self, message, *, retry=False, reason=None, presenter=None):
        pause_failed_turn(self, message, retry=retry, reason=reason, presenter=presenter)

    def close(self):
        if self._closed:
            return
        self.interrupt()
        self._closed = True
        review = getattr(self, "result_review", None)
        if review is not None:
            review.close()
        # Qt may discard queued completion deliveries after QObject destruction.
        self.confirmations.close()
        if self.context is not None:
            context = self.context
            self._queue.submit(self.service.scheduler.deactivate, context.session_id, self.view_id)
        self._unsubscribe()
        self.context_preparation.close()
        # Application teardown closes the persistence service next. Drain inputs
        # already submitted to this queue before relinquishing that writer.
        self._queue.shutdown(wait=True, cancel_futures=False)

    def set_active(self, active):
        self._active = active
        if not active:
            self.interrupt()
            if self.context is not None:
                context = self.context
                self.background.submit(lambda: self.service.scheduler.deactivate(context.session_id, self.view_id))
        elif (
            self.context is not None
            and not self._closed
            and not self.session_loading.preview
            and execution_allowed(self.facade)
        ):
            context = self.context

            def activate():
                if self.context == context and self._active and execution_allowed(self.facade):
                    self.service.scheduler.activate(context.session_id, self.view_id)

            self.background.submit(activate, context=context, wake=True)
