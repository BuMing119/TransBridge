# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One notice per admitted attempt, with retry available only after a durable pause."""

from dataclasses import dataclass
import logging

from transbridge.application.assistant_feedback import (
    WRITE_UNKNOWN,
    Failure,
    classify_failure,
    failure_text,
    outcome_unknown,
)
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.turns import record_turn_failure
from transbridge.application.contracts import RequestContext
from transbridge.application.security import diagnostic_exception_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FailedTurn:
    context: RequestContext
    request_id: str
    turn_id: str
    generation: int
    paused_revision: int | None

    def validate(self, request):
        if outcome_unknown(request):
            raise RequestError("OUTCOME_UNKNOWN", WRITE_UNKNOWN)
        if request.terminal or not request.pause_reasons or request.revision != self.paused_revision:
            raise RequestError("REQUEST_STATE_CHANGED", "原任务状态已改变，请核对后继续。")


def pause_failed_turn(binding, message, *, retry=False, reason=None, presenter=None):
    present = presenter or binding.facade.add_system_message
    if isinstance(message, BaseException):
        logger.warning("Assistant request paused: %s", diagnostic_exception_text(message))
        reason = classify_failure(message)
        message = failure_text(reason, fallback="未能完成这项操作，请查看操作记录。")
    context, admission, batch = binding.context, binding.admission, binding.batch
    binding._user_stopped = True
    binding.release()
    if admission is None:
        present(message)
        return
    generation = binding._turn_generation
    history = binding.chat.conversation.get_transcript()

    def save_failure():
        return record_turn_failure(binding.service, context, admission, batch=batch, history=history, reason=reason)

    def saved(request):
        if outcome_unknown(request):
            present(WRITE_UNKNOWN)
        elif retry and reason == Failure.NETWORK and generation == binding._turn_generation:
            target = FailedTurn(
                context, admission.request_id, admission.turn_id, generation, request.revision if request else None
            )
            action = binding.management.capture_failed_turn(target)
            binding.facade.offer_retry(message, action)
        else:
            present(message)
        binding.refresh()
        if reason == Failure.MODEL and request is not None and generation == binding._turn_generation:
            # Only the affected request was paused. Other accounts may still have queued work.
            binding._user_stopped = False
            binding.wake()

    def save_failed(_exc):
        present(message)
        binding.facade.add_system_message("未能保存暂停状态，请先核对操作记录。")

    binding.background.submit(save_failure, saved, context=context, failed=save_failed)
