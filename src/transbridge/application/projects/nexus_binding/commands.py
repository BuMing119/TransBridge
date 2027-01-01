# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit Project commands for user-selected Nexus mappings and adaptation evidence."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from transbridge.application.contracts import DomainError, ErrorCategory, OperationResult, RequestContext
from transbridge.persistence.v2.models import ProjectDto

from ..active_edit_rules import project_update_receipt
from ..models import ActiveProject
from .adaptation import binding_sources, project_nexus_binding, with_binding, with_evidence
from .models import NexusAdaptation, NexusProjectBinding, NexusTarget

if TYPE_CHECKING:
    from ..lifecycle import ProjectLifecycleService


@dataclass(frozen=True, slots=True)
class NexusProjectScope:
    project_id: str
    project_revision: int
    generation: int


class NexusBindingCommands:
    def __init__(self, lifecycle: ProjectLifecycleService, context: RequestContext) -> None:
        self._lifecycle = lifecycle
        self._context = context

    def capture(self) -> NexusProjectScope | None:
        generation = self._lifecycle.generation
        active = self._lifecycle.active
        if active is None or generation != self._lifecycle.generation:
            return None
        return NexusProjectScope(active.project_ref.identity.value, active.project.envelope.revision, generation)

    def sources(self) -> tuple[dict, ...]:
        """Return detached, selectable registrations rather than folded translation inputs."""
        active = self._lifecycle.active
        return () if active is None else deepcopy(binding_sources(active.project.envelope.data))

    def save(
        self,
        binding: NexusProjectBinding | None,
        scope: NexusProjectScope,
        *,
        account_id: int | None,
        verified_targets: tuple[NexusTarget, ...] = (),
    ) -> OperationResult[dict[str, Any]]:
        """Only newly selected targets require fresh account and write-permission evidence."""
        try:
            active = self._current(scope)
            previous = project_nexus_binding(active.project) or NexusProjectBinding()
            if binding is not None:
                for track in binding.tracks:
                    if track.evidence and track not in previous.tracks:
                        raise ValueError("请先确认汉化对应的版本，或更新原版文件。")
                for target in binding.targets:
                    if target not in previous.targets and (
                        type(account_id) is not int or target.account_id != account_id or target not in verified_targets
                    ):
                        raise DomainError(
                            ErrorCategory.PERMISSION,
                            "NEXUS_TARGET_UNVERIFIED",
                            "无法确认当前账号能否发布，请检查账号并重新选择汉化页面。",
                        )
            return self._commit(active, binding, scope)
        except (ValueError, DomainError) as exc:
            return OperationResult.from_exception(exc, run_id=self._context.run_id)

    def confirm_adaptation(
        self, adaptation: NexusAdaptation, scope: NexusProjectScope
    ) -> OperationResult[dict[str, Any]]:
        try:
            active = self._current(scope)
            binding = project_nexus_binding(active.project)
            if binding is None:
                raise ValueError("请先关联原版文件。")
            sources = binding_sources(active.project.envelope.data)
            updated = with_evidence(binding, sources, adaptation, basis="confirmed")
            return self._commit(active, updated, scope)
        except (ValueError, DomainError) as exc:
            return OperationResult.from_exception(exc, run_id=self._context.run_id)

    def _current(self, scope: NexusProjectScope) -> ActiveProject:
        active = self._lifecycle.active
        if (
            active is None
            or scope is None
            or scope.project_id != active.project_ref.identity.value
            or scope.project_revision != active.project.envelope.revision
            or scope.generation != self._lifecycle.generation
            or self._context.project_id not in (None, scope.project_id)
        ):
            raise DomainError(ErrorCategory.CONFLICT, "NEXUS_PROJECT_STALE", "工程已切换或更改，请重新打开关联窗口。")
        if active.project_dirty:
            raise DomainError(
                ErrorCategory.PREREQUISITE,
                "NEXUS_SOURCE_SAVE_REQUIRED",
                "源文件有改动，请先保存工程，再修改关联。",
            )
        return active

    def _commit(
        self, active: ActiveProject, binding: NexusProjectBinding | None, scope: NexusProjectScope
    ) -> OperationResult[dict[str, Any]]:
        envelope = active.project.envelope
        data = with_binding(envelope.data, binding)
        if data == envelope.data:
            return OperationResult.completed(
                project_update_receipt(active, active.project), run_id=self._context.run_id
            )
        candidate = ProjectDto(replace(envelope, data=data, revision=envelope.revision + 1))
        return self._lifecycle.commit_project_update(
            candidate,
            scope.project_revision,
            replace(self._context, project_id=scope.project_id),
            expected_generation=scope.generation,
        )
