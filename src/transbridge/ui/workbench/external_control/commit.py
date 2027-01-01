# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read exact keys off-thread and recheck the window before a short publication."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from transbridge.application.io.identity import EntryKey
from transbridge.application.projections.models import ProjectionSnapshot
from transbridge.application.workbench_api.commit import (
    CommitResult,
    CommitTarget,
    Inspection,
    approved_keys,
    commit_approved,
)
from transbridge.application.workbench_edits import EntryEdit
from transbridge.persistence.project_store.format import ProjectStorageConflict, ProjectStoreError
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.sdk.protocol import MAX_CHANGES, WorkbenchError
from transbridge.ui.context import AppContext
from transbridge.ui.entry_projection import EntryProjectionUpdate
from transbridge.ui.project_rows import ProjectRowsCollection


@dataclass(frozen=True, slots=True)
class _Capture:
    target: CommitTarget
    binding: object
    revision: tuple
    snapshot: ProjectionSnapshot
    read: Callable | None


def _inspect_rows(projection, rows) -> Inspection:
    current = {}
    conflicts = set()
    for row in rows:
        if row is not None:
            snapshot = row.snapshot()
            current[snapshot.entry_key] = snapshot
            if not projection.matches(snapshot, row):
                conflicts.add(snapshot.entry_key)
    return Inspection(current, frozenset(), frozenset(conflicts))


class WorkbenchCommit:
    """Worker entry points. Only the methods dispatched with on_ui touch Qt."""

    def __init__(self, ctx: AppContext, state_reader, *, on_ui: Callable):
        self._ctx = ctx
        self._state = state_reader
        self._on_ui = on_ui

    def inspect(self, keys: Iterable[EntryKey]) -> Inspection:
        keys = tuple(dict.fromkeys(keys))
        if len(keys) > MAX_CHANGES:
            raise WorkbenchError("LIMIT_EXCEEDED", "请分批核对词条。")
        _, observe = self._prepare(keys)
        return self._on_ui(observe)

    def apply(
        self,
        edits: tuple[EntryEdit, ...],
        *,
        operation_id: str,
        check: Callable[[], None],
    ) -> CommitResult:
        edits = tuple(edits)
        keys = approved_keys(edits)
        check()
        target, observe = self._prepare(keys)
        self._on_ui(observe).require_unchanged(edits)
        refreshed = False

        def dispatch(commit):
            def publish():
                nonlocal refreshed
                observe().require_unchanged(edits)
                result = commit()
                # The projection store isolates exceptions raised by one
                # listener. Check this window's actual delivery as well.
                if result.is_success:
                    refreshed = self._ctx.variant_revision == result.value["revision"]
                return result

            return self._on_ui(publish)

        result = commit_approved(target, edits, operation_id=operation_id, check=check, dispatch=dispatch)
        return result if refreshed else replace(result, projection_failed=True)

    def _freeze(self) -> _Capture:
        ctx = self._ctx
        snapshot = ctx.editable_projection()
        if (
            snapshot is None
            or not self._state.editable()
            or ctx.active_version_identity is None
            or ctx.project_revision is None
            or ctx.variant_revision is None
            or ctx.collection is None
            or ctx.project_commands is None
            or ctx.runtime_context is None
        ):
            raise WorkbenchError("WORKBENCH_NOT_EDITABLE", "请等待原工程和翻译版本加载完成后再核对。")
        project, variant = ctx.active_version_identity
        target = CommitTarget(
            ctx.project_commands,
            ctx.runtime_context,
            VariantRef(VariantId(variant), ProjectId(project)),
            ctx.project_revision,
            ctx.variant_revision,
        )
        read = ctx.collection.freeze_entries() if isinstance(ctx.collection, ProjectRowsCollection) else None
        return _Capture(target, self._state.binding(), self._state.revision(), snapshot, read)

    def _prepare(self, keys):
        capture = self._on_ui(self._freeze)
        try:
            projection = EntryProjectionUpdate.from_snapshot(capture.snapshot, keys=keys)
            paged = _inspect_rows(projection, capture.read(keys)) if capture.read is not None else None
        except ProjectStorageConflict as exc:
            raise WorkbenchError("ENTRY_CONFLICT", "工程存储版本已变化，请重新载入后核对词条。") from exc
        except (OSError, ProjectStoreError, ValueError) as exc:
            raise WorkbenchError("WORKBENCH_NOT_EDITABLE", "无法读取原版本，请重新载入后核对词条。") from exc

        def observe():
            if self._state.binding() != capture.binding:
                raise WorkbenchError("BINDING_EXPIRED", "工程、翻译版本或来源已切换，请返回原工程重新核对。")
            if (
                not self._state.editable()
                or self._ctx.editable_projection() is not capture.snapshot
                or self._state.revision() != capture.revision
            ):
                raise WorkbenchError("ENTRY_CONFLICT", "工作副本已变化，请重新核对整批修改。")
            # Paged rows are detached and immutable at a fixed revision. An
            # in-memory collection may also contain uncommitted legacy edits.
            rows = paged or _inspect_rows(projection, (self._ctx.collection.get(key) for key in keys))
            return Inspection(rows.current, frozenset(keys).intersection(self._state.editing()), rows.conflicts)

        return capture.target, observe
