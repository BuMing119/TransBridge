# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage exactly one reviewed batch, including a locally approved inverse."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import logging

from transbridge.application.contracts import ErrorCategory, OperationResult, RequestContext
from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.projects.gui_facade import GuiProjectCommandFacade
from transbridge.application.workbench_edits import EntryEdit, changed_entry_states, validate_stage
from transbridge.persistence.v2.ids import VariantRef
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Inspection:
    current: Mapping[EntryKey, EntrySnapshot]
    editing: frozenset[EntryKey]
    conflicts: frozenset[EntryKey]

    def require_unchanged(self, edits: tuple[EntryEdit, ...]) -> None:
        for edit in edits:
            key = edit.before.entry_key
            if key in self.editing:
                raise WorkbenchError("ENTRY_EDITING", "请先处理正在编辑的词条，再重新核对整批修改。")
            if key in self.conflicts or self.current.get(key) != edit.before:
                raise WorkbenchError("ENTRY_CONFLICT", "词条已变化或移除，请重新核对整批修改。")


@dataclass(frozen=True, slots=True)
class CommitTarget:
    commands: GuiProjectCommandFacade
    runtime: RequestContext
    variant: VariantRef
    project_revision: int
    variant_revision: int


@dataclass(frozen=True, slots=True)
class CommitResult:
    count: int
    revision: int
    projection_failed: bool


def approved_keys(edits: tuple[EntryEdit, ...]) -> tuple[EntryKey, ...]:
    if not 0 < len(edits) <= MAX_CHANGES:
        raise WorkbenchError("INVALID_APPROVAL", "请重新核对本批批准的词条数。")
    keys = tuple(edit.before.entry_key for edit in edits)
    if len(set(keys)) != len(keys):
        raise WorkbenchError("DUPLICATE_TARGET", "同一词条不能重复批准。")
    for edit in edits:
        if not edit.changed or not isinstance(edit.translation, str):
            raise WorkbenchError("INVALID_APPROVAL", "请只批准有实际差异的译文或阶段。")
        try:
            validate_stage(edit.stage)
        except ValueError as exc:
            raise WorkbenchError("INVALID_STAGE", "批准的译文阶段无效。") from exc
    return keys


def commit_approved(
    target: CommitTarget,
    edits: tuple[EntryEdit, ...],
    *,
    operation_id: str,
    check: Callable[[], None],
    dispatch: Callable[[Callable[[], OperationResult]], OperationResult],
) -> CommitResult:
    """Prepare on the worker, then check authority at the lifecycle's publication point.

    The operation owner has already reserved this ID and recorded the exact
    approved subset. No retry or save is initiated here, even on a lost reply.
    """
    states = changed_entry_states(edits)
    if not operation_id or len(states) != len(edits) or not states:
        raise WorkbenchError("INVALID_APPROVAL", "批准内容不完整，请重新核对。")
    denied = None
    published = False
    receipt = None

    def guard(publish):
        nonlocal denied, published
        try:
            check()
        except WorkbenchError as exc:
            denied = exc
            return
        publish()
        published = True

    def dispatch_checked(commit):
        nonlocal denied

        def capture_receipt():
            nonlocal receipt
            receipt = commit()
            return receipt

        try:
            return dispatch(capture_receipt)
        except WorkbenchError as exc:
            # The facade maps exceptions to OperationResult. Keep a safe,
            # structured refusal for the local reviewer.
            denied = exc
            raise

    try:
        result = target.commands.replace_entry_states(
            states,
            target.runtime,
            expected_variant_ref=target.variant,
            expected_project_revision=target.project_revision,
            expected_variant_revision=target.variant_revision,
            persist=False,
            operation_id=operation_id,
            application_outcomes=tuple((key, "applied", text, stage) for key, (text, stage) in states.items()),
            dispatch_commit=dispatch_checked,
            commit_mutation=guard,
        )
    except Exception as exc:
        if not published:
            raise WorkbenchError("COMMIT_UNKNOWN", "未收到工程回执，请在原工程核对操作记录，勿重新提交。") from exc
        _logger.warning("External edit published but its reply failed (%s)", type(exc).__name__)
    if published:
        if receipt is None or not receipt.is_success or receipt.value is None:
            return CommitResult(len(states), target.variant_revision + 1, projection_failed=True)
        failed = any(d.code == "PROJECTION_EVENT_FAILED" for d in receipt.diagnostics)
        return CommitResult(len(states), receipt.value["revision"], projection_failed=failed)
    if denied is not None:
        raise denied
    if any(d.category is ErrorCategory.CONFLICT for d in result.diagnostics):
        raise WorkbenchError("ENTRY_CONFLICT", "工程版本或词条已变化，请重新核对整批修改。")
    raise WorkbenchError("COMMIT_UNKNOWN", "无法确认本批修改，请在原工程核对操作记录，勿重新提交。")
