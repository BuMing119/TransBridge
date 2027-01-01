# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture verified lease metadata, independent of presentation and worker lifetime."""

from transbridge.application.assistant_requests.local_history import TurnTrace


def for_binding(binding):
    history = getattr(getattr(binding, "service", None), "local_history", None)
    if history is None:
        return TurnTrace()
    return history.turn(binding.context, binding.admission, getattr(binding, "batch", None))


def record_reply(worker, turn, parsed, message_id, duplicate_of):
    trace = getattr(worker, "trace", None)
    if trace is None or trace.group is None:
        return
    control = parsed.get("control")
    trace.event(
        "parsed",
        message_id=message_id,
        control=control,
        stop_reason=turn.stop_reason,
        calls=[{"tool_call_id": call.id, "tool": call.name} for call in turn.tool_calls],
    )
    if (
        turn.text
        and not duplicate_of
        and not parsed.get("steps")
        and trace.metadata["stage"] != "routing"
        and control in (None, "report_answer_coverage")
    ):
        trace.conversation([{"role": "assistant", "message_id": message_id, "content": turn.text}], phase="reply")
