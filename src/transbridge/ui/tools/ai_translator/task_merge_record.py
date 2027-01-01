# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Finalize a confirmed project change without retaining a way to repeat it."""

from collections.abc import Callable
from dataclasses import dataclass
import logging

from transbridge.application.tasks.storage_contracts import ApplicationState

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PendingMergeRecord:
    save: Callable[[], None]
    message: str


def _failure_message(plan, restore):
    action = "恢复" if restore else "合并"
    pending = len(plan.pending)
    if not pending and not plan.kept_current_keys and plan.applied:
        return f"译文已{action}，但任务记录未能保存。"
    return (
        f"已{action} {len(plan.applied)} 条，{len(plan.unchanged_keys)} 条无需更改，"
        f"{len(plan.kept_current_keys)} 条保留当前译文，{pending} 条待处理。任务记录未能保存。"
    )


def finish_merge_record(plan, candidates, policy, *, writer, service, application, record=None, restore=False):
    """Run each unfinished step in order, retrying the original record at most once."""
    evidence_saved = writer is None
    confirmed = application is None or application.state in {
        ApplicationState.COMMITTED,
        ApplicationState.STAGED_UNSAVED,
    }
    if evidence_saved and confirmed and record is None:
        return None

    def finish():
        nonlocal evidence_saved, confirmed
        if not evidence_saved:
            evidence_saved = writer.acknowledge(candidates, plan, policy)
            if not evidence_saved:
                raise RuntimeError(writer.error)
        if not confirmed:
            outcome = service.finish(application, plan)
            if outcome.state is ApplicationState.ACKNOWLEDGEMENT_PENDING:
                raise RuntimeError("Task acknowledgement still pending")
            confirmed = True
        if record is not None:
            record(plan)

    operation_id = application.request.operation_id if application is not None else writer.task_id
    try:
        finish()
        return None
    except Exception:
        logger.warning("Retrying AI task record, operation %s", operation_id, exc_info=True)
    try:
        finish()
    except Exception:
        logger.exception("Could not save AI task record, operation %s", operation_id)
        return PendingMergeRecord(finish, _failure_message(plan, restore))
    return None
