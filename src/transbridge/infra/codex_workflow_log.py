# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route verified Codex final-answer fragments to the active desktop workflow log."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import json
import logging
from uuid import uuid4

from transbridge.application.local_logs import current_group
from transbridge.application.security import project_business_data
from transbridge.application.translation.ai_request_budget import AiRequestCancelledError

from .llm_call_log import WorkflowChannel, current_workflow_channel
from .llm_log_projection import visible_request
from .llm_structured_outputs import LlmStructuredOutputError

_LOG = logging.getLogger(__name__)


class _AnswerLog:
    """Keep only fragment lengths and a possible split credential, never a second answer."""

    def __init__(self, channel: WorkflowChannel) -> None:
        self.channel = channel
        self.group = current_group()
        self.call_id = uuid4().hex
        self.lengths: list[int] = []
        self.pending: list[str] = []
        self.failed = False

    @contextmanager
    def observing(self):
        try:
            yield
        except Exception as exc:
            # Do not log the exception body or continue a stream with a missing
            # fragment: that could expose the second half of a credential.
            self.failed = True
            self.pending.clear()
            if self.group.enabled:
                self.group.mark_incomplete()
            _LOG.warning("Codex workflow log incomplete (%s)", type(exc).__name__)

    def begin(self, messages, max_tokens, model, effort) -> None:
        # Claim this call before forwarding any chunks. This disables the
        # wrapper's whole-response fallback even if the log sink fails.
        self.channel.attempts.append(self.call_id)
        with self.observing():
            params = visible_request({
                "model": model,
                "messages": messages,
                **({"reasoning_effort": effort} if effort else {}),
                "max_tokens": max_tokens,
            })
            if self.group.enabled:
                self.group.request(self.call_id, params)
                self.group.event("dispatch", provider="codex", call_id=self.call_id)
                request = f"[REQUEST ID] {self.call_id}"
            else:
                # Existing log directories without events.jsonl use inline requests.
                body = json.dumps(project_business_data(params["messages"]), ensure_ascii=False, indent=2)
                request = f"max_tokens={max_tokens}\n{body}"
            self.channel.write(f"[REQUEST TO LLM]\n{request}\n[RESPONSE FROM LLM]\n")

    def append(self, text: str) -> None:
        if self.failed:
            return
        with self.observing():
            self.lengths.append(len(text))
            # A long token/header must not turn a single-character stream into
            # repeated scans of a growing sensitive value. Protect it at finish.
            if self.pending and len(self.pending[0]) > 4096:
                self.pending.append(text)
                return
            ready, tail = self.group.split_live_text((self.pending.pop() if self.pending else "") + text)
            if tail:
                self.pending.append(tail)
            if ready:
                self.channel.write(ready)

    def finish(self, status: str, error: str | None = None) -> None:
        if self.failed:
            return
        with self.observing():
            self.channel.write(self.group.protect_text("".join(self.pending)) + "\n")
            self.group.event("response", call_id=self.call_id, status=status, error=error, chunk_lengths=self.lengths)
        self.pending.clear()


@contextmanager
def codex_workflow_log(
    messages: list[dict],
    max_tokens: int,
    callback: Callable[[str], None] | None,
    *,
    model: str,
    effort: str | None,
) -> Iterator[Callable[[str], None]]:
    """Observe the final-answer stream independently of business callback buffering."""
    channel = current_workflow_channel()
    if channel is None:
        yield callback if callback is not None else lambda _: None
        return
    log = _AnswerLog(channel)
    log.begin(messages, max_tokens, model, effort)

    def forward(text: str) -> None:
        log.append(text)
        if callback is not None:
            callback(text)

    try:
        yield forward
    except BaseException as exc:
        if isinstance(exc, AiRequestCancelledError) or not isinstance(exc, Exception):
            status = "cancelled"
        elif isinstance(exc, LlmStructuredOutputError):
            status = "invalid"
        else:
            status = "interrupted" if log.lengths else "unknown"
        log.finish(status, type(exc).__name__)
        raise
    else:
        log.finish("completed" if log.lengths else "empty")
