# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Build and submit a GUI working-copy edit against its observed variant revision."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from transbridge.application.contracts import (
    DomainError,
    ErrorCategory,
    OperationResult,
    RequestContext,
)
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows
from transbridge.persistence.v2.ids import VariantRef
from transbridge.persistence.v2.translation_epochs import changed_translation_keys
from transbridge.persistence.v2.variant import VariantChangeSet

from .durable_variant import DurableVariantCommitService
from .lifecycle import ProjectLifecycleService


def commit_variant_edit(
    lifecycle: ProjectLifecycleService,
    durable_variant_commits: DurableVariantCommitService | None,
    context: RequestContext,
    *,
    update_entries,
    label_library=None,
    expected_project_revision: int | None = None,
    expected_variant_revision: int | None = None,
    expected_variant_ref: VariantRef | None = None,
    commit_mutation: Callable[[Callable[[], None]], None] | None = None,
    persist: bool = False,
    operation_id=None,
    application_outcomes=(),
    dispatch_commit: Callable[[Callable[[], OperationResult]], OperationResult] | None = None,
) -> OperationResult[dict[str, Any]]:
    active = lifecycle.active
    if active is None or active.variant is None or active.formal_variant_ref is None:
        return OperationResult.failed(
            DomainError(
                ErrorCategory.PREREQUISITE,
                "ACTIVE_VARIANT_REQUIRED",
                "A V2 Variant must be active before applying a GUI command.",
            ),
            run_id=context.run_id,
        )
    snapshot = active.variant.snapshot()
    project_revision = active.project.envelope.revision
    if expected_variant_ref is not None and expected_variant_ref != snapshot.ref:
        return OperationResult.failed(
            DomainError(
                ErrorCategory.CONFLICT,
                "ACTIVE_VARIANT_IDENTITY_CHANGED",
                "The active Variant changed before the command could commit.",
            ),
            run_id=context.run_id,
        )
    if expected_project_revision is not None and expected_project_revision != project_revision:
        return OperationResult.failed(
            DomainError(
                ErrorCategory.CONFLICT,
                "ACTIVE_PROJECT_REVISION_CHANGED",
                "The active Project changed before the command could commit.",
            ),
            run_id=context.run_id,
        )
    if expected_variant_revision is not None and expected_variant_revision != snapshot.revision:
        return OperationResult.failed(
            DomainError(
                ErrorCategory.CONFLICT,
                "ACTIVE_VARIANT_REVISION_CHANGED",
                "The active Variant changed before the command could commit.",
            ),
            run_id=context.run_id,
        )
    try:
        if dispatch_commit is not None and (persist or operation_id is None):
            raise ValueError("Dispatched edits require a tracked working-copy operation")
        if persist and durable_variant_commits is None:
            raise DomainError(
                ErrorCategory.PREREQUISITE,
                "DURABLE_VARIANT_SAVE_UNAVAILABLE",
                "自动保存服务尚未配置，本次未修改译文；请检查工程保存配置。",
            )
        entries = update_entries(snapshot.entries)
        next_label_library = snapshot.label_library
        if label_library is not None and dict(label_library) != snapshot.label_library_data():
            next_label_library = label_library
        if (
            entries == snapshot.entries
            and next_label_library == snapshot.label_library
            and not (persist and active.dirty)
            and operation_id is None
        ):
            if commit_mutation is not None:
                return lifecycle.commit_active_content(
                    active.project,
                    snapshot,
                    context,
                    expected_project_revision=project_revision,
                    expected_variant_revision=snapshot.revision,
                    commit_mutation=commit_mutation,
                )
            return OperationResult.completed(
                {
                    "project_id": active.project.envelope.identity,
                    "project_revision": project_revision,
                    "variant_id": snapshot.ref.identity.value,
                    "revision": snapshot.revision,
                },
                run_id=context.run_id,
            )
        sparse_entries = (
            entries.changed_from(snapshot.entries)
            if isinstance(entries, DeferredVariantRows) and isinstance(snapshot.entries, DeferredVariantRows)
            else ()
        )
        change_set = VariantChangeSet(
            snapshot.ref,
            snapshot.revision if expected_variant_revision is None else expected_variant_revision,
            snapshot.source_fingerprints,
            entries,
            next_label_library,
            context.run_id or "",
            operation_id,
            tuple(application_outcomes),
            sparse_entries=sparse_entries,
            # A sparse comparison can read from disk. Finish it before dispatch
            # to the window and before the lifecycle lock is acquired.
            alignment_changes=(
                changed_translation_keys(snapshot.entries, entries, sparse=sparse_entries)
                if dispatch_commit is not None and isinstance(entries, DeferredVariantRows)
                else None
            ),
        )
        if persist:
            return durable_variant_commits.commit(
                change_set,
                context,
                expected_project_revision=(
                    project_revision if expected_project_revision is None else expected_project_revision
                ),
                commit_mutation=commit_mutation,
            )

        def commit():
            return lifecycle.commit_active_variant(
                change_set,
                context,
                expected_project_revision=(
                    project_revision if expected_project_revision is None else expected_project_revision
                ),
                **({"commit_mutation": commit_mutation} if commit_mutation is not None else {}),
            )

        return commit() if dispatch_commit is None else dispatch_commit(commit)
    except Exception as exc:  # noqa: BLE001
        return OperationResult.from_exception(exc, run_id=context.run_id)
