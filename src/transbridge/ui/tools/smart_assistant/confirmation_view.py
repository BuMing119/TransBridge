# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from __future__ import annotations

from collections.abc import Callable
import threading
from weakref import WeakSet

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QMessageBox

from .confirmation_preview_binding import ConfirmationPreviewBinding
from .plan_card import PlanCard
from .plan_execution_binding import PlanExecutionBinding
from .session_execution_access import ensure_execution
from .theme_support import SmartAssistantTheme
from .tool_card import BatchToolCard, ToolCard


class _MainThreadBridge(QObject):
    requested = pyqtSignal(object)

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.requested.connect(
            lambda callback: callback(),
            Qt.ConnectionType.QueuedConnection,
        )


class ConfirmationView:
    """Creates confirmation widgets and emits each user intent once."""

    def __init__(
        self,
        *,
        parent,
        add_widget: Callable[[object], None],
        plan_confirmed: Callable[[list], None],
        plan_cancelled: Callable[[], None],
        tool_executed: Callable[[dict], None],
        tool_ignored: Callable[[dict], None],
        batch_executed: Callable[[list], None],
        batch_ignored: Callable[[list], None],
        engine: Callable[[], object | None],
        theme: SmartAssistantTheme | None = None,
        preview_context: Callable[[], object] | None = None,
    ) -> None:
        self._parent = parent
        self._add_widget = add_widget
        self._plan_confirmed = plan_confirmed
        self._plan_cancelled = plan_cancelled
        self._tool_executed = tool_executed
        self._tool_ignored = tool_ignored
        self._batch_executed = batch_executed
        self._batch_ignored = batch_ignored
        self._engine = engine
        self._theme = theme or SmartAssistantTheme()
        self._closed = False
        self._generation = 0
        self._pending_cards: WeakSet = WeakSet()
        self._active_cards: WeakSet = WeakSet()
        self._bridge = _MainThreadBridge(parent)
        self._pending_events: set[threading.Event] = set()
        self._pending_lock = threading.Lock()
        self._preview_loader = ConfirmationPreviewBinding(self, preview_context)

    @property
    def preview_generation(self):
        return self._generation

    def accepts_preview(self, generation):
        return not self._closed and self._generation == generation

    def active_cards(self):
        return tuple(self._active_cards)

    def add_tool_card(self, step: dict) -> ToolCard | None:
        if self._closed:
            return None
        card = ToolCard(step, theme=self._theme)
        self._connect_intent(card, card.executed, self._tool_executed)
        self._connect_intent(card, card.ignored, self._tool_ignored, accepted=False)
        self._add_widget(card)
        self._preview_loader.load(card, [step])
        return card

    def add_plan_card(self, steps: list) -> PlanCard | None:
        if self._closed:
            return None
        card = PlanCard(steps, theme=self._theme)
        self._connect_intent(card, card.confirmed, self._plan_confirmed)
        self._connect_intent(card, card.cancelled, self._plan_cancelled, accepted=False)
        self._add_widget(card)
        self._preview_loader.load(card, steps)
        return card

    def add_batch_tool_card(self, steps: list) -> BatchToolCard | None:
        if self._closed:
            return None
        card = BatchToolCard(steps, theme=self._theme)
        self._connect_intent(card, card.all_executed, self._batch_executed)
        self._connect_intent(card, card.all_ignored, self._batch_ignored, accepted=False)
        self._add_widget(card)
        self._preview_loader.load(card, steps)
        return card

    def _connect_intent(self, card, signal, callback: Callable, *, accepted=True) -> None:
        generation = self._generation
        scope = getattr(self, "intent_scope", None)
        validate = scope(accepted=accepted) if scope is not None else lambda: True
        self._pending_cards.add(card)

        def deliver(*args) -> None:
            if self._closed or generation != self._generation or card not in self._pending_cards or sip.isdeleted(card):
                return
            if accepted and not self._preview_loader.ready(card):
                card.restore_pending()
                card._exec_btn.setEnabled(False)
                return
            if accepted and not ensure_execution(self._parent, "执行操作", lambda: deliver(*args)):
                if (
                    not self._closed
                    and generation == self._generation
                    and card in self._pending_cards
                    and not sip.isdeleted(card)
                ):
                    card.restore_pending()
                return
            defer = getattr(validate, "defer", None)
            if defer is not None and defer(lambda: deliver(*args)):
                return  # Preserve the user's intent until the previous lease has been released.
            self._pending_cards.discard(card)
            if validate():
                if accepted:
                    card.mark_executing()
                    self._active_cards.add(card)
                # Execute the original proposal, preserving its call identity even
                # when Qt converts the emitted dict/list to a new Python object.
                payload = (card._step,) if isinstance(card, ToolCard) else (card._steps,)
                callback(*(payload if args else ()))
            elif not sip.isdeleted(card):
                card.expire()

        signal.connect(deliver)

    def edit_review_for(self, step, *, required=True):
        return self._preview_loader.review_for(step, required=required)

    def complete_tool(self, step: dict, result) -> None:
        """Deliver only to the original accepted invocation, never a matching name."""
        if self._closed:
            return
        for card in tuple(self._active_cards):
            if sip.isdeleted(card) or isinstance(card, PlanCard):
                continue
            steps = [card._step] if isinstance(card, ToolCard) else card._steps
            index = next((index for index, original in enumerate(steps) if original is step), None)
            if index is None:
                continue
            message = result.message or ("操作已完成" if result.success else "执行未成功，未提供具体原因")
            data = result.data if isinstance(result.data, dict) else {}
            status = ""
            if data.get("status") == "cancelled":
                status = "cancelled"
            elif result.error_code == "RESULT_UNAVAILABLE":
                status = "unknown"
            elif result.success and data.get("task_id"):
                status = "started"
            if isinstance(card, ToolCard):
                card.set_result(result.success, message, status=status)
                self._active_cards.discard(card)
            else:
                card.set_step_result(index, result.success, message, status=status)
                if len(card._results) == len(steps):
                    self._active_cards.discard(card)

    def plan_feedback(self, steps: list) -> Callable:
        """Capture one accepted plan and the generation which owns its updates."""
        generation = self._generation
        card = next((card for card in self._active_cards if isinstance(card, PlanCard) and card._steps is steps), None)

        def deliver(event: str, *args) -> None:
            if self._closed or generation != self._generation or card not in self._active_cards or sip.isdeleted(card):
                return
            getattr(card, event)(*args)
            if event in {"on_all_finished", "set_failure"}:
                self._active_cards.discard(card)

        return deliver

    def invalidate_pending(self) -> None:
        """Expire confirmation capabilities before replacing their owning request."""
        with self._pending_lock:
            self._generation += 1
            pending = tuple(self._pending_events)
            self._pending_events.clear()
        for card in tuple(self._pending_cards):
            if not sip.isdeleted(card):
                card.expire()
        self._pending_cards.clear()
        for card in tuple(self._active_cards):
            if not sip.isdeleted(card):
                card.interrupt()
        self._active_cards.clear()
        for event in pending:
            event.set()

    def apply_theme(self, theme: SmartAssistantTheme) -> None:
        self._theme = theme

    def dispatch(self, callback: Callable[[], None]) -> None:
        """Queue a non-blocking presentation callback on the GUI thread."""
        if not self._closed:
            self._bridge.requested.emit(callback)

    def request_engine_decision(
        self,
        node_id: str,
        prompt: str,
        choices: list,
        *,
        engine=None,
        is_current: Callable[[], bool] | None = None,
    ) -> None:
        if self._closed or not choices:
            return
        source_engine = engine if engine is not None else self._engine()
        generation = self._generation

        def active() -> bool:
            return (
                not self._closed
                and generation == self._generation
                and source_engine is not None
                and self._engine() is source_engine
                and (is_current is None or is_current())
            )

        self._on_gui(lambda: self._show_dialog(node_id, prompt, choices, source_engine, active), active)

    def choose_artifact_output(self, suggested_name):
        from transbridge.smart_assistant.tools._export_artifact import SelectedArtifactOutput
        from transbridge.ui.paratranz.artifact_destination import choose_artifact_destination

        generation = self._generation

        def active():
            return not self._closed and generation == self._generation

        def choose():
            path = choose_artifact_destination(self._parent, suggested_name, confirm_overwrite=False)
            if not path or not active():
                return None
            selected = SelectedArtifactOutput.capture(path)
            if selected.stamp is not None and not self.ask_permission(
                "覆盖已有导出包", f"确认替换此文件？\n{selected.path}"
            ):
                return None
            return selected if active() else None

        return self._on_gui(choose, active)

    def _on_gui(self, callback, active):
        if not active():
            return
        app = QCoreApplication.instance()
        if app is None or QThread.currentThread() == app.thread():
            return callback()
        done = threading.Event()
        result = []
        errors = []
        with self._pending_lock:
            if not active():
                return
            self._pending_events.add(done)

        def on_main_thread() -> None:
            try:
                if active():
                    result.append(callback())
            except Exception as error:
                errors.append(error)
            finally:
                with self._pending_lock:
                    self._pending_events.discard(done)
                done.set()

        self._bridge.requested.emit(on_main_thread)
        done.wait()
        if errors:
            raise errors[0]
        return result[0] if active() and result else None

    def ask_permission(self, title: str, message: str) -> bool:
        if self._closed:
            return False
        generation = self._generation
        reply = QMessageBox.question(
            self._parent,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return not self._closed and generation == self._generation and reply == QMessageBox.StandardButton.Yes

    def close(self) -> None:
        with self._pending_lock:
            if self._closed:
                return
            self._closed = True
        self.invalidate_pending()
        self._preview_loader.close()

    def _show_dialog(self, node_id: str, prompt: str, choices: list, engine, active: Callable[[], bool]) -> None:
        if not active():
            return
        reply = QMessageBox.question(
            self._parent,
            "操作确认",
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        choice = choices[0] if reply == QMessageBox.StandardButton.Yes else (choices[1] if len(choices) > 1 else "跳过")
        if active():
            engine.provide_decision(node_id, choice)


__all__ = ["ConfirmationView", "PlanExecutionBinding"]


class ConfirmationActions:
    """Maps confirmation-card intents onto the authoritative controller."""

    def __init__(
        self,
        *,
        controller: Callable[[], object],
        conversation,
        hide_thinking: Callable[[], None],
        system_message: Callable[[str], None],
    ) -> None:
        self._controller = controller
        self._conversation = conversation
        self._hide_thinking = hide_thinking
        self._system_message = system_message

    def execute_tool(self, step: dict) -> None:
        self._hide_thinking()
        controller = self._controller()
        pending = controller.handle_user_confirmed([step], "react")
        if not pending and getattr(getattr(controller, "state", None), "value", "") == "executing":
            controller.handle_execution_complete([])

    def ignore_tool(self, step: dict) -> None:
        tool_name = step.get("tool", "?")
        self._system_message(f"已忽略: {tool_name}")
        self._controller().handle_user_cancelled()

    def execute_batch(self, steps: list) -> None:
        controller = self._controller()
        pending = controller.handle_user_confirmed(steps, "react")
        self._hide_thinking()
        if not pending and getattr(getattr(controller, "state", None), "value", "") == "executing":
            controller.handle_execution_complete([])

    def ignore_batch(self, steps: list) -> None:
        tool_names = [step.get("tool", "?") for step in steps]
        self._system_message("已跳过: " + ", ".join(tool_names))
        self._controller().handle_user_cancelled()


__all__.append("ConfirmationActions")
