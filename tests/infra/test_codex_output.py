# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline transcripts for Codex App Server text turns."""

import pytest

from transbridge.infra.codex_app_server.output import CodexOutput, CodexOutputError


def _event(method: str, **params) -> dict:
    return {"method": method, "params": {"threadId": "thread", "turnId": "turn", **params}}


def _message(text: str, phase: str | None = "final_answer", item_id: str = "answer") -> dict:
    return {"type": "agentMessage", "id": item_id, "phase": phase, "text": text}


def _end(*items, **fields) -> dict:
    turn = {"id": "turn", "status": "completed", "items": list(items), **fields}
    return {"method": "turn/completed", "params": {"threadId": "thread", "turn": turn}}


def test_streams_only_final_answer_then_fills_missing_suffix_exactly_once() -> None:
    chunks = []
    output = CodexOutput("thread", "turn", chunks.append)
    for phase in ("commentary", "partial_answer", None):
        item_id = f"progress-{phase}"
        assert output.accept(_event("item/started", item=_message("", phase, item_id))) is None
        assert output.accept(_event("item/agentMessage/delta", itemId=item_id, delta="wait")) is None
        assert output.accept(_event("item/completed", item=_message("wait", phase, item_id))) is None
    assert output.accept(_event("item/started", item=_message(""))) is None
    for event in (
        _event("item/agentMessage/delta", itemId="other", delta="progress"),
        _event("item/agentMessage/delta", turnId="other", itemId="answer", delta="other turn"),
        _event("item/completed", threadId="other", item={"type": "commandExecution"}),
        _event("item/started", item={"type": "reasoning"}),
        _event("item/reasoning/textDelta", itemId="answer", delta="reasoning"),
        _event("item/plan/delta", itemId="answer", delta="plan"),
        _event("error", turnId="other", willRetry=False),
        _end(id="other", status="failed"),
    ):
        assert output.accept(event) is None
    assert chunks == []
    for delta in ("哈", "哈"):
        assert output.accept(_event("item/agentMessage/delta", itemId="answer", delta=delta)) is None
    assert chunks == ["哈", "哈"]
    answer = _message("哈哈！")
    assert output.accept(_event("item/completed", item=answer)) is None
    assert output.accept(_event("item/completed", item=answer)) is None
    assert output.accept(_end(answer)) == "哈哈！"
    assert chunks == ["哈", "哈", "！"]


@pytest.mark.parametrize("phase", [None, "final_answer"])
def test_deferred_message_uses_only_last_complete_text(phase) -> None:
    chunks = []
    output = CodexOutput("thread", "turn", chunks.append)
    output.accept(_event("item/completed", item=_message("progress", None, "first")))
    output.accept(_event("item/started", item=_message("", None)))
    output.accept(_event("item/agentMessage/delta", itemId="answer", delta="incomplete"))
    output.accept(_event("item/completed", item=_message("  答案\n", phase)))
    assert chunks == []
    assert output.accept(_end()) == "  答案\n"
    assert chunks == ["  答案\n"]


def test_terminal_snapshot_alone_can_supply_the_final_answer() -> None:
    chunks = []
    output = CodexOutput("thread", "turn", chunks.append)
    assert output.accept(_end(_message("working", "commentary", "first"), _message("reply"))) == "reply"
    assert chunks == ["reply"]


@pytest.mark.parametrize(
    "event",
    [
        _event("item/started", item={"type": "commandExecution"}),
        _event("item/completed", item={"type": "mcpToolCall"}),
        _event("item/fileChange/outputDelta", delta="file"),
        _event("hook/started"),
        _event("hook/started", turnId=None),
        _event("thread/closed"),
        _event("model/rerouted"),
        _event("error", error={"message": "secret", "codexErrorInfo": "secret"}, willRetry=False),
        _end(_message("secret"), {"type": "dynamicToolCall"}),
        _end(status="interrupted"),
        _end(status="failed", error={"message": "secret"}),
        _end(status="completed", error={"message": "secret"}),
        _end(_message(" ", None)),
        _end(_message("secret", "partial_answer")),
        _end(_message("secret", "commentary")),
        _end(_message("secret", "unknown")),
        _end({**_message("secret"), "moderation": {"moderated": True}}),
        _end({**_message("secret"), "moderation": {"moderated": False, "display": {"mode": "hide"}}}),
        _end({**_message("secret"), "delivery": "async"}),
        _end({**_message("secret"), "questions": [{"id": "question"}]}),
        _end(_message("secret"), _message("second", "final_answer", "second")),
    ],
)
def test_unsafe_failed_or_ambiguous_turns_never_return_text_or_expose_errors(event) -> None:
    chunks = []
    output = CodexOutput("thread", "turn", chunks.append)
    with pytest.raises(CodexOutputError) as error:
        output.accept(event)
    assert "secret" not in str(error.value)
    assert chunks == []


@pytest.mark.parametrize("event", [_event("error", willRetry=True), _event("item/started", item=_message("", None))])
def test_retry_or_incomplete_item_discards_earlier_candidate(event) -> None:
    output = CodexOutput("thread", "turn", pytest.fail)
    output.accept(_event("item/completed", item=_message("discard", None)))
    assert output.accept(event) is None
    with pytest.raises(CodexOutputError, match="no completed"):
        output.accept(_end())


@pytest.mark.parametrize("event", [_end(), _end(_message("different")), _event("error", willRetry=True)])
def test_delivered_deltas_cannot_be_replayed_or_returned_as_a_partial_result(event) -> None:
    chunks = []
    output = CodexOutput("thread", "turn", chunks.append)
    output.accept(_event("item/started", item=_message("")))
    output.accept(_event("item/agentMessage/delta", itemId="answer", delta="partial"))
    with pytest.raises(CodexOutputError):
        output.accept(event)
    assert chunks == ["partial"]


def test_quota_error_preserves_actionable_category_without_details() -> None:
    output = CodexOutput("thread", "turn", pytest.fail)
    with pytest.raises(CodexOutputError, match="usage limit") as error:
        output.accept(_end(status="failed", error={"message": "secret", "codexErrorInfo": "usageLimitExceeded"}))
    assert "secret" not in str(error.value)


def test_callback_exception_escapes_unchanged() -> None:
    def callback(_chunk: str) -> None:
        raise ValueError("callback failed")

    output = CodexOutput("thread", "turn", callback)
    with pytest.raises(ValueError, match="callback failed"):
        output.accept(_end(_message("reply")))
