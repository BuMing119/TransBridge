# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Retain the original sources and projections, never the overwrite permission."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from transbridge.application.contracts import JobRef
from transbridge.application.io.json_export import JsonExportDraft, JsonExportPreflight
from transbridge.application.io.native_write import NativeWriteBatch
from transbridge.application.io.operation_write import HydratedWritePreflight
from transbridge.application.io.publish import ConflictPolicy

from .errors import OperationCompositionError
from .plan_view import EditableControl, EditableFieldState
from .runtime_adapter import OperationTaskRequest


def _identity(context):
    slots = getattr(context, "slots", {})
    return (
        getattr(context, "active_version_identity", None),
        getattr(context, "project_revision", None),
        getattr(context, "variant_revision", None),
        tuple(
            (
                key,
                id(slot.collection),
                getattr(slot.collection, "collection_revision", None),
                getattr(getattr(slot, "source_snapshot", None), "sha256", None),
            )
            for key, slot in slots.items()
            if hasattr(slot, "collection")
        ),
    )


@dataclass(frozen=True)
class WriteScope:
    context: object
    current: Callable[[], bool]
    previous: JobRef | None = None
    paths: tuple[str, ...] = ()
    saved: bool = False

    def export_current(self) -> bool:
        """Only saved translations can be identified by the project catalog."""
        return self.saved and not getattr(self.context, "dirty", False) and self.current()

    @classmethod
    def capture(cls, context, context_factory):
        initial = _identity(context)
        request = context_factory(context)

        def current():
            active = context_factory(context)
            return _identity(context) == initial and (
                active.owner_id,
                active.project_id,
                active.variant_id,
                active.session_id,
                active.permissions,
            ) == (request.owner_id, request.project_id, request.variant_id, request.session_id, request.permissions)

        return cls(context, current, saved=not getattr(context, "dirty", False))


def target_fingerprints(checked):
    if isinstance(checked, JsonExportPreflight):
        return tuple(zip(checked.target_paths, checked.fingerprints, strict=True))
    members = checked if isinstance(checked, tuple) else (checked,)
    return tuple(pair for item in members for pair in getattr(item, "artifact_fingerprints", ()))


def _with_overwrite(draft, overwrite):
    def reset(item):
        return replace(item, conflict_policy=ConflictPolicy.EXPLICIT_OVERWRITE if overwrite else ConflictPolicy.FAIL)

    request = draft.request
    if isinstance(request, JsonExportDraft):
        request = replace(request, sources=tuple(map(reset, request.sources)))
    else:
        request = replace(request, drafts=tuple(map(reset, request.drafts)))
    return replace(
        draft,
        request=request,
        editable_fields=(
            EditableFieldState(
                "overwrite_confirmed", "确认覆盖", str(overwrite).lower(), control=EditableControl.BOOLEAN
            ),
        ),
        overwrite_risk=False,
        overwrite_confirmed=overwrite,
        conflict_summary="已确认覆盖" if overwrite else "同名文件需要确认",
    )


def edit_retry(draft, fields):
    return _with_overwrite(draft, dict(fields).get("overwrite_confirmed") == "true")


def _subset(draft, checked, refs):
    if isinstance(checked, JsonExportPreflight):
        selected = tuple(source for source in checked.draft.sources if source.target_path in refs)
        request = replace(checked.draft, sources=selected)
        paths = tuple(
            path
            for source, path in zip(checked.draft.sources, checked.target_paths, strict=True)
            if source.target_path in refs
        )
    else:
        members = tuple(
            item for item in checked if isinstance(item, HydratedWritePreflight) and item.draft.target_path in refs
        )
        selected = tuple(item.draft for item in members)
        request = NativeWriteBatch(selected, output_directory=draft.request.output_directory)
        paths = tuple(path for path, _ in target_fingerprints(members))
    if tuple(item.target_path for item in selected) != refs or not paths:
        raise OperationCompositionError("无法核对原输入，请重新选择失败文件和导出位置。")
    return _with_overwrite(
        replace(
            draft,
            request=request,
            write_scope=replace(draft.write_scope, paths=paths),
            target="；".join(refs),
            target_revision="pending",
            output_ready=all(path.strip() for path in refs),
            scope_summary=f"仅重试 {len(refs)} 个文件",
            estimated_impact=(("files", len(refs)),),
            locked_count=0,
            hidden_count=0,
            is_batch=True,
        ),
        False,
    )


def submit_batch(adapter, owner, draft, preflight, task: OperationTaskRequest, checked):
    scope = draft.write_scope
    task = replace(task, independent_members=True, export_current=scope.export_current if scope else None)
    if scope is None or not draft.is_batch:
        return adapter.submit(task, owner)
    if scope.previous is not None and tuple(path for path, _ in target_fingerprints(checked)) != scope.paths:
        raise OperationCompositionError("输出位置已变化，请重新选择导出位置。")
    request = replace(
        task, failed_subset_factory=lambda refs: _subset(draft, checked, refs), input_current=scope.current
    )
    if scope.previous is None:
        return adapter.submit(request, owner)
    return adapter.retry_failed(
        scope.previous,
        owner,
        re_preflight=lambda _task, _refs: preflight,
        prepared_request=request,
    )
