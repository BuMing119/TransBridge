# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preconditions and candidate construction for active Project and Variant edits."""

from __future__ import annotations

from dataclasses import replace

from transbridge.application.contracts import DomainError, ErrorCategory, RequestContext
from transbridge.persistence.v2.models import ProjectDto
from transbridge.persistence.v2.variant import VariantAggregate, VariantChangeSet, VariantSnapshot

from .models import ActiveProject, LifecycleProjectUpdate, TransitionTarget
from .ports import CandidateLoaderPort


def require_edit_target(active: ActiveProject | None, context: RequestContext, message: str) -> ActiveProject:
    if active is None or active.variant is None or active.formal_variant_ref is None:
        raise DomainError(ErrorCategory.PREREQUISITE, "ACTIVE_VARIANT_REQUIRED", message)
    if context.project_id is not None and context.project_id != active.project_ref.identity.value:
        raise DomainError(
            ErrorCategory.PERMISSION, "PROJECT_CONTEXT_MISMATCH", "The request context targets a different Project."
        )
    if context.variant_id is not None and context.variant_id != active.formal_variant_ref.identity.value:
        raise DomainError(
            ErrorCategory.PERMISSION, "VARIANT_CONTEXT_MISMATCH", "The request context targets a different Variant."
        )
    return active


def validate_variant_edit(active: ActiveProject, change_set: VariantChangeSet, expected_project_revision: int) -> None:
    if change_set.ref != active.formal_variant_ref:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_VARIANT_IDENTITY_CHANGED",
            "The active Variant changed before the command could commit.",
        )
    if expected_project_revision != active.project.envelope.revision:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_PROJECT_REVISION_CHANGED",
            "The active Project changed before the Variant command could commit.",
        )
    if change_set.expected_revision != active.variant.revision:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_VARIANT_REVISION_CHANGED",
            "The active Variant changed before the command could commit.",
        )


def validate_content_edit(
    active: ActiveProject,
    project: ProjectDto,
    variant: VariantSnapshot,
    expected_project_revision: int,
    expected_variant_revision: int,
) -> None:
    if active.project.envelope.revision != expected_project_revision:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_PROJECT_REVISION_CHANGED",
            "The active Project changed before the content command could commit.",
        )
    if active.variant.revision != expected_variant_revision:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_VARIANT_REVISION_CHANGED",
            "The active Variant changed before the content command could commit.",
        )
    if project.envelope.identity != active.project.envelope.identity:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_PROJECT_IDENTITY_CHANGED",
            "The candidate Project does not match the active Project.",
        )
    if project.envelope.revision not in {expected_project_revision, expected_project_revision + 1}:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_PROJECT_REVISION_INVALID",
            "The candidate Project revision must stay unchanged or advance once.",
        )
    if variant.ref != active.formal_variant_ref:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_VARIANT_IDENTITY_CHANGED",
            "The candidate Variant does not match the active Variant.",
        )
    if variant.revision not in {expected_variant_revision, expected_variant_revision + 1}:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "ACTIVE_VARIANT_REVISION_INVALID",
            "The candidate Variant revision must stay unchanged or advance once.",
        )


def changes_source_inputs(active: ActiveProject, project: ProjectDto, variant: VariantSnapshot) -> bool:
    """Check whether the edit must reconcile outstanding saves before publication."""
    return (
        project.envelope.revision != active.project.envelope.revision
        or variant.source_fingerprints != active.variant.snapshot().source_fingerprints
    )


def project_update_receipt(active: ActiveProject, project: ProjectDto) -> dict:
    from .nexus_binding import project_nexus_binding
    from .remote_binding import project_paratranz_binding

    binding = project_paratranz_binding(project)
    nexus = project_nexus_binding(project)
    return {
        "project_id": active.project_ref.identity.value,
        "project_revision": project.envelope.revision,
        "paratranz_binding": None if binding is None else binding.to_dict(),
        "nexus_binding": None if nexus is None else nexus.to_dict(),
    }


def validate_project_update(
    active: ActiveProject | None,
    project: ProjectDto,
    context: RequestContext,
    expected_project_revision: int,
    *,
    require_clean: bool,
) -> None:
    if active is None:
        raise DomainError(ErrorCategory.PREREQUISITE, "ACTIVE_PROJECT_REQUIRED", "An active Project is required.")
    if require_clean and active.dirty:
        raise DomainError(ErrorCategory.CONFLICT, "PROJECT_UPDATE_STALE", "请先保存当前工程的修改。")
    if context.project_id is not None and context.project_id != active.project_ref.identity.value:
        raise DomainError(
            ErrorCategory.PERMISSION, "PROJECT_CONTEXT_MISMATCH", "The request context targets a different Project."
        )
    if expected_project_revision != active.project.envelope.revision:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_UPDATE_STALE",
            "The active Project changed before the update was committed.",
        )
    if project.envelope.identity != active.project.envelope.identity:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_UPDATE_IDENTITY_MISMATCH",
            "The updated Project does not match the active Project.",
        )
    if project.envelope.revision != expected_project_revision + 1:
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_UPDATE_REVISION_INVALID",
            "The updated Project must advance its revision exactly once.",
        )


def _apply_metadata_changes(data: dict, before: dict, after: dict) -> None:
    for key in before.keys() - after.keys():
        data.pop(key, None)
    data.update((key, value) for key, value in after.items() if key not in before or before[key] != value)


def prepare_project_update(
    active: ActiveProject, project: ProjectDto, loader: CandidateLoaderPort, context: RequestContext
) -> LifecycleProjectUpdate:
    """Apply just this metadata edit to the saved Project, leaving pending sources for save_active."""
    expected = active.persisted_project_revision
    if active.project.envelope.revision == expected:
        return LifecycleProjectUpdate(project, expected)

    persisted = loader.prepare_candidate(TransitionTarget(active.project_ref), context)
    if (
        persisted is None
        or persisted.project_ref != active.project_ref
        or persisted.project.envelope.revision != expected
    ):
        raise DomainError(
            ErrorCategory.CONFLICT,
            "PROJECT_UPDATE_PERSISTED_STALE",
            "工程已在其他位置更改，请重新打开后重试。",
        )

    before = active.project.envelope.data.copy()
    after = project.envelope.data.copy()
    data = persisted.project.envelope.data.copy()
    # A pending source removal may already have pruned the working Nexus mapping.
    # Persist only the provider being edited until the source change itself is saved.
    bindings = dict(data.pop("remote_bindings", {}))
    _apply_metadata_changes(bindings, before.pop("remote_bindings", {}), after.pop("remote_bindings", {}))
    if bindings:
        data["remote_bindings"] = bindings
    _apply_metadata_changes(data, before, after)
    saved = ProjectDto(replace(persisted.project.envelope, revision=expected + 1, data=data))
    return LifecycleProjectUpdate(saved, expected)


def build_content_candidate(
    active: ActiveProject,
    project: ProjectDto,
    variant: VariantSnapshot,
    *,
    persisted: bool,
    missing_inputs,
    source_additions,
) -> ActiveProject:
    return replace(
        active,
        project=project,
        variant=VariantAggregate(variant, applications=() if persisted else active.variant.pending_applications()),
        persisted_project_revision=project.envelope.revision if persisted else active.persisted_project_revision,
        persisted_variant_revision=variant.revision if persisted else active.persisted_variant_revision,
        missing_inputs=active.missing_inputs if missing_inputs is None else tuple(missing_inputs),
        source_additions=() if persisted else (*active.source_additions, *source_additions),
    )
