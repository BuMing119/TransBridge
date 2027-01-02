# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Extract a single final text answer from one Codex App Server turn."""

from __future__ import annotations

from collections.abc import Callable

from .errors import CodexError


class CodexOutputError(CodexError):
    """The turn failed or did not produce an unambiguous text answer."""


def _failure(error: object) -> CodexOutputError:
    # Never relay error.message or additionalDetails. They can contain the prompt.
    code = error.get("codexErrorInfo") if isinstance(error, dict) else None
    if code in ("usageLimitExceeded", "sessionBudgetExceeded"):
        return CodexOutputError("Codex usage limit exceeded. Check your ChatGPT plan and available usage.")
    if code in ("rateLimitExceeded", "serverOverloaded"):
        return CodexOutputError("Codex is busy or rate limited. Retry later.")
    if code == "unauthorized":
        return CodexOutputError("Codex authentication failed. Sign in with ChatGPT again.")
    if code == "contextWindowExceeded":
        return CodexOutputError("Codex context window exceeded. Reduce the size of the batch.")
    if code == "modelNotFound":
        return CodexOutputError("Codex model unavailable. Check the selected model.")
    return CodexOutputError("Codex turn failed. Check the Codex connection and model settings.")


class CodexOutput:
    """Stream only declared final deltas and require a successful turn before returning."""

    def __init__(self, thread_id: str, turn_id: str, chunk_callback: Callable[[str], None]) -> None:
        self._thread_id = thread_id
        self._turn_id = turn_id
        self._chunk_callback = chunk_callback
        self._phases: dict[str, str] = {}
        self._final_id: str | None = None
        self._answer: str | None = None
        self._streamed: list[str] = []

    def accept(self, notification: dict) -> str | None:
        method = notification.get("method")
        params = notification.get("params")
        if not isinstance(params, dict) or params.get("threadId") != self._thread_id:
            return None
        if method == "turn/completed":
            turn = params.get("turn")
            if isinstance(turn, dict) and turn.get("id") == self._turn_id:
                return self._finish(turn)
            return None
        if method == "thread/closed":
            raise CodexOutputError("Codex thread closed before turn completion")
        if method in ("hook/started", "hook/completed") and params.get("turnId") is None:
            raise CodexOutputError("Unexpected hook in a Codex text thread")
        if params.get("turnId") != self._turn_id:
            return None
        if method == "error":
            if params.get("willRetry") is not True or self._streamed:
                raise _failure(params.get("error"))
            self._phases.clear()
            self._final_id = self._answer = None
        elif method in ("item/started", "item/completed"):
            self._item(params.get("item"), complete=method == "item/completed")
        elif method == "item/agentMessage/delta":
            if self._final_id and params.get("itemId") == self._final_id and self._answer is None:
                delta = params.get("delta")
                if isinstance(delta, str) and delta:
                    self._streamed.append(delta)
                    self._chunk_callback(delta)
        elif method == "model/rerouted":
            raise CodexOutputError("Codex changed the requested model during the turn")
        elif isinstance(method, str) and method.startswith((
            "hook/",
            "item/autoApprovalReview/",
            "item/commandExecution/",
            "item/fileChange/",
            "item/mcpToolCall/",
            "turn/diff/",
        )):
            raise CodexOutputError("Unexpected tool activity in a Codex text turn")
        return None

    def _item(self, item: object, *, complete: bool) -> None:
        if not isinstance(item, dict):
            raise CodexOutputError("Malformed Codex item")
        kind = item.get("type")
        if kind in ("userMessage", "reasoning", "plan", "contextCompaction"):
            return
        if kind != "agentMessage":
            raise CodexOutputError("Unexpected tool or unsupported item in a Codex text turn")
        moderation = item.get("moderation")
        if isinstance(moderation, dict):
            display = moderation.get("display")
            if moderation.get("moderated") or (isinstance(display, dict) and display.get("mode") in ("hide", "block")):
                raise CodexOutputError("Codex answer was moderated")
        if item.get("questions") or item.get("delivery") == "async":
            raise CodexOutputError("Unexpected interactive message in a Codex text turn")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise CodexOutputError("Missing Codex message ID")
        phase = item.get("phase")
        if phase is not None:
            if not isinstance(phase, str) or self._phases.setdefault(item_id, phase) != phase:
                raise CodexOutputError("Conflicting Codex message phases")
        phase = self._phases.get(item_id)
        if phase == "final_answer":
            if self._final_id is None:
                self._final_id = item_id
                self._answer = None
            elif self._final_id != item_id:
                raise CodexOutputError("Multiple final messages in a Codex text turn")
        if not complete:
            if self._final_id is None:
                self._answer = None
            return
        if self._final_id and item_id != self._final_id:
            return
        # Older models omit phase. Only the last completed message can then be
        # used, and only after the turn succeeds. Never stream these deltas.
        text = item.get("text")
        if self._final_id and self._answer is not None and text != self._answer:
            raise CodexOutputError("Conflicting Codex final messages")
        self._answer = text if phase in (None, "final_answer") and isinstance(text, str) else None

    def _finish(self, turn: dict) -> str:
        if turn.get("status") == "interrupted":
            raise CodexOutputError("Codex turn was interrupted")
        if turn.get("status") != "completed" or turn.get("error") is not None:
            raise _failure(turn.get("error"))
        items = turn.get("items", [])
        if not isinstance(items, list):
            raise CodexOutputError("Malformed Codex turn items")
        for item in items:
            self._item(item, complete=True)
        if not self._answer or not self._answer.strip():
            raise CodexOutputError("Codex returned no completed final text")
        streamed = "".join(self._streamed)
        if not self._answer.startswith(streamed):
            raise CodexOutputError("Codex final message differs from streamed text")
        suffix = self._answer[len(streamed) :]
        if suffix:
            self._streamed.append(suffix)
            self._chunk_callback(suffix)
        return self._answer
