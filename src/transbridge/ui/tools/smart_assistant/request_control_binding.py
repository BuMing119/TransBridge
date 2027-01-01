# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Qt receipt projection for application-owned control operations."""

from dataclasses import dataclass, field
import json
from threading import Event

from PyQt6.QtCore import QTimer

from transbridge.application.assistant_agents.capabilities import AGENT_STARTS
from transbridge.application.assistant_feedback import classify_failure, failure_text
from transbridge.application.assistant_requests.control_operations import run_control_call
from transbridge.application.assistant_requests.routing_results import ROUTING_TOOL, run_routing_call
from transbridge.smart_assistant.turn_logging import for_binding

from .message_bubble import MessageBubble


@dataclass
class PendingControl:
    context: object
    admission: object
    cancelled: Event = field(default_factory=Event)


class RequestControlBinding:
    def __init__(self, binding):
        self.binding = binding
        self.pending = {}

    def cancel(self):
        for operation in self.pending.values():
            operation.cancelled.set()

    def start(self, parsed, *, stop_reason=None):
        binding = self.binding
        context, admission = binding.context, binding.admission
        identity = parsed["tool_call_id"]
        operation = PendingControl(context, admission)
        if identity in self.pending:
            raise ValueError("Control operation is already in progress")
        batch_id = binding.batch.batch_id if parsed["control"] == ROUTING_TOOL else ""
        parent = binding.facade._conversation.reserve_control_call(identity, admission.turn_id, batch_id=batch_id)
        history = binding.facade._conversation.get_transcript() if batch_id else None
        self.pending[identity] = operation
        trace = for_binding(binding)

        def work():
            if parsed["control"] == ROUTING_TOOL:
                receipt = run_routing_call(
                    binding.service,
                    context,
                    admission,
                    batch_id,
                    parsed,
                    parent,
                    cancelled=operation.cancelled.is_set,
                    history=history,
                )
                if receipt.get("is_error"):
                    trace.conversation([receipt], phase="routing_error")
                return receipt
            return run_control_call(
                binding.service,
                context,
                admission,
                parsed,
                parent,
                stop_reason=stop_reason,
                cancelled=operation.cancelled.is_set,
            )

        def received(receipt):
            self.pending.pop(identity, None)
            if binding.context != context:
                return
            if operation.cancelled.is_set() and not binding.facade._conversation.contains_tool_call(identity):
                return  # Reload's authoritative merge delivers this saved receipt.
            binding.facade._conversation.apply_control_receipt(receipt)
            if parsed["control"] == ROUTING_TOOL and not receipt.get("is_error"):
                from transbridge.application.assistant_requests.routing_commit import direct_replies

                batch = json.loads(receipt["content"])
                known = {message["message_id"] for message in binding.facade._conversation.get_transcript()}
                for reply in direct_replies(batch):
                    if reply["message_id"] not in known:
                        binding.facade._conversation.add_assistant(reply["content"], message_id=reply["message_id"])
                        bubble = MessageBubble(reply["content"], "assistant", theme=binding.facade._theme)
                        bubble.setProperty("message_id", reply["message_id"])
                        binding.facade._message_list.add_bubble(bubble)
            if operation.cancelled.is_set() or binding.admission != admission or not binding._active:
                return
            if receipt.get("is_error"):
                fallback = (
                    "未能开始检查，请核对选区。"
                    if parsed["control"] in AGENT_STARTS
                    else "未能完成这项操作，请查看操作记录。"
                )
                binding.fail(failure_text(receipt.get("failure"), fallback=fallback))
                return
            if parsed["control"] in {"report_answer_coverage", ROUTING_TOOL, *AGENT_STARTS}:
                if parsed["control"] == ROUTING_TOOL:
                    batch = json.loads(receipt["content"])
                    for row in batch.get("investigation_messages", ()):
                        if row["status"] == "undelivered":
                            binding.facade.add_system_message(f"“{row['goal']}”没有收到补充内容，结果未包含这段语境。")
                    binding.priority.replace(
                        result["request_id"] for result in batch.get("receipts", ()) if result["status"] == "applied"
                    )
                binding.release()
                binding.wake()
            else:

                def resume():
                    if not binding._closed and binding._active and binding.admission == admission:
                        binding.facade._orchestrator.start_round()

                QTimer.singleShot(0, resume)

        def failed(exc):
            trace.event("control_failed", tool=parsed["control"], tool_call_id=identity, error=type(exc).__name__)
            self.pending.pop(identity, None)
            if binding.context == context and binding.admission == admission and not operation.cancelled.is_set():
                binding.fail(failure_text(classify_failure(exc), fallback="操作结果未能保存，请先核对操作记录。"))

        binding.background.submit(work, received, failed=failed)
