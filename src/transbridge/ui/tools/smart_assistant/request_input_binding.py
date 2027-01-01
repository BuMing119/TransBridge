# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Admission callbacks and unsent text belong to the originating chat view."""

from copy import deepcopy
from dataclasses import dataclass
import logging
from uuid import uuid4

from PyQt6.QtWidgets import QPushButton

from transbridge.application.assistant_feedback import Failure, classify_failure, failure_text
from transbridge.application.assistant_requests.attachments import display_user_content
from transbridge.application.security import diagnostic_exception_text
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState

from .message_bubble import MessageBubble
from .session_execution_access import ensure_execution, execution_allowed
from .submission_scope import scope_from_input

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FailedInput:
    text: str
    error: str
    context: object
    command_id: str
    selection: dict
    attachments: object = None
    skill_context: object = None
    model_capture: object = None
    reselect: bool = False


class RequestInputBinding:
    def __init__(self, binding):
        self.binding = binding
        self.generation = 0
        self.failures = {}
        self._presented = set()
        self._pending = set()
        self.clearing = False

    def invalidate(self):
        self.generation += 1
        self.clearing = False
        self._presented.clear()

    def submit(self, text, *, attachments=None, skill_context=None, _recovery=None, _capture=None):
        binding, facade = self.binding, self.binding.facade
        if self.clearing:
            facade.add_system_message("正在清空会话，完成后可继续发送。")
            return False
        if binding._closed or not text.strip():
            return False
        material = deepcopy(attachments)
        skill = deepcopy(skill_context)
        capture = _recovery.model_capture if _recovery else _capture
        models = getattr(binding, "models", None)
        if capture is None and models is not None:
            capture = models.capture()
            if capture is None:
                facade.add_system_message("请先选择会话和主模型。")
                return False

        def resume():
            if self.submit(text, attachments=material, skill_context=skill, _recovery=_recovery, _capture=capture):
                editor = getattr(facade, "_input", None)
                if editor is not None and editor.toPlainText().strip() == text.strip():
                    editor.clear()

        if not ensure_execution(facade, "发送", resume):
            return False
        context = facade._session_runtime.request_context()
        if _recovery is not None and _recovery.context != context:
            facade.add_system_message("请先切回这条输入原来的会话和项目，再重试提交。")
            return False
        if not context.session_id:
            facade.add_system_message("请先创建或选择一个会话。")
            return False
        binding.context = context
        selection = deepcopy(_recovery.selection) if _recovery else binding._selection()
        if selection is None:
            return False
        binding._user_stopped = False
        binding.interrupt()
        generation = self.generation
        command_id = _recovery.command_id if _recovery else uuid4().hex
        if command_id in self._pending:
            return False
        self._pending.add(command_id)
        material = deepcopy(_recovery.attachments if _recovery else attachments)
        skill = deepcopy(_recovery.skill_context if _recovery else skill_context)
        binding._accepting += 1

        def accept():
            if binding._closed or binding.context != context or not execution_allowed(facade):
                raise ValueError("工程或会话已改变，输入尚未发送；请返回原会话后重试。")
            binding.service.scheduler.activate(context.session_id, binding.view_id)
            kwargs = {"selection": selection, "attachments": material, "command_id": command_id}
            if capture is not None:
                captured_model = capture.result().capture()
                if captured_model is not None:
                    from transbridge.smart_assistant.main_model import resolve_model

                    resolve_model(models.store, captured_model)
                    kwargs["model_binding"] = captured_model
            if skill is not None:
                kwargs["skill_context"] = skill
            return binding.service.accept_input(context, text.strip(), **kwargs)

        future = binding._queue.submit(accept)

        def display():
            binding._accepting -= 1
            self._pending.discard(command_id)
            failures = self.failures.setdefault(context.session_id, [])
            failures[:] = [value for value in failures if value.command_id != command_id]
            current = not binding._closed and binding.context == context and self.generation == generation
            try:
                accepted = future.result()
            except Exception as exc:
                logger.warning("Input admission failed: %s", diagnostic_exception_text(exc))
                if not binding._closed:
                    reason = classify_failure(exc)
                    error = failure_text(reason, fallback="未能保存这条消息，请重试。")
                    reselect = reason == Failure.MODEL or (
                        capture is not None and capture.done() and capture.exception() is not None
                    )
                    failure = FailedInput(
                        text, error, context, command_id, selection, material, skill, capture, reselect
                    )
                    failures.append(failure)
                    if current:
                        if reselect and models:
                            models.refresh()
                        self.present_failures()
                return
            if not current:
                return
            already_restored = any(
                message.get("message_id") == accepted["message_id"] for message in facade._conversation.get_transcript()
            )
            if not already_restored:
                facade._conversation.add_user(accepted.get("content", text.strip()), message_id=accepted["message_id"])
                bubble = MessageBubble(
                    display_user_content(accepted.get("content", text.strip())), "user", theme=facade._theme
                )
                bubble.setProperty("message_id", accepted["message_id"])
                bubble.set_scope(scope_from_input(accepted))
                facade._message_list.add_bubble(bubble)
            binding.wake()

        def ready(_):
            try:
                binding.delivered.emit(display)
            except RuntimeError:
                logger.info("Input admission finished after the chat view was destroyed")

        future.add_done_callback(ready)
        return True

    def _retry_button(self, failure):
        retry = QPushButton("重试提交")
        ComponentStyle.apply_static(retry, ComponentKind.BUTTON)
        ComponentStyle.apply_state(retry, SemanticState.PRIMARY)
        retry.setToolTip("使用原来的主模型、材料、技能和提交范围重试。")
        generation = self.generation

        def resubmit():
            if self.generation != generation or self.binding.closed:
                return
            if self.submit(failure.text, _recovery=failure):
                retry.setEnabled(False)

        retry.clicked.connect(resubmit)
        return retry

    def present_failures(self):
        binding, facade = self.binding, self.binding.facade
        session_id = binding.context.session_id
        for failure in self.failures.get(session_id, ()):
            if id(failure) in self._presented:
                continue
            self._presented.add(id(failure))
            facade.add_system_message(f"{failure.error}原文仍可恢复到输入框。")
            if not failure.reselect:
                facade._message_list.add_widget(self._retry_button(failure))
            button = QPushButton("恢复未发送内容")
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
            button.setToolTip(failure.text)
            generation = self.generation

            def restore(_checked=False, value=failure, owner=session_id, epoch=generation, action=button):
                if binding._closed or binding.context.session_id != owner or self.generation != epoch:
                    return
                current = facade._input.toPlainText()
                facade.set_input(current + ("\n" if current else "") + value.text)
                values = self.failures.get(owner, [])
                if value in values:
                    values.remove(value)
                action.setEnabled(False)

            button.clicked.connect(restore)
            facade._message_list.add_widget(button)
        # Leave records until explicitly restored, so leaving and returning keeps recovery available.
