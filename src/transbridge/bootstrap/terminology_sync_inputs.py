# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve project bindings and capture fresh local and remote terminology sync inputs."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectLifecycleService
from transbridge.application.terminology.effective import EffectiveSnapshotStatus
from transbridge.application.terminology.ports import ClockPort, PageRequest
from transbridge.application.terminology_sync.display_text import MAPPING_MESSAGES
from transbridge.application.terminology_sync.executor import TerminologySyncFreshInputPort
from transbridge.application.terminology_sync.identity import sync_line_id
from transbridge.application.terminology_sync.models import (
    TerminologySyncLine,
    TerminologySyncMode,
    TerminologySyncProfile,
    TerminologySyncTarget,
)
from transbridge.application.terminology_sync.planner import TerminologySyncPlanner, TerminologySyncPlannerInput
from transbridge.application.terminology_sync.preflight import MappingStatus, mapping_status
from transbridge.application.terminology_sync.service import TerminologySyncContextPort, TerminologySyncPreflight
from transbridge.application.terminology_sync.use_case import (
    CreateTerminologySyncPlanRequest,
    TerminologySyncPlanningInputPort,
    TerminologySyncPlanStaleError,
)
from transbridge.config import ParatranzConfig
from transbridge.persistence.terminology import SqliteEffectiveTerminologySnapshotPort

if TYPE_CHECKING:
    from transbridge.paratranz.terms_service import ParaTranzTermsService
    from transbridge.persistence.terminology.repository import SqliteTerminologyRepository


def iter_sync_item_links(state, line_id):
    request = PageRequest(limit=1000)
    while True:
        page = state.list_item_links(line_id, request)
        yield from page.items
        if page.next_cursor is None:
            return
        request = PageRequest(limit=1000, cursor=page.next_cursor)


class ProductionSyncContext(TerminologySyncContextPort):
    def __init__(
        self,
        repository_for: Callable[[str], SqliteTerminologyRepository],
        lifecycle: ProjectLifecycleService | None,
        *,
        config: ParatranzConfig,
        clock: ClockPort | None,
    ) -> None:
        self._repository_for = repository_for
        self._lifecycle = lifecycle
        self._clock = clock
        self._config = config

    def preflight(self, context: RequestContext, mode) -> TerminologySyncPreflight:
        return self._inspect(context, mode)[0]

    def _inspect(self, context: RequestContext, mode):
        from transbridge.application.projects import project_paratranz_binding

        mode = TerminologySyncMode(mode)
        active = None if self._lifecycle is None else self._lifecycle.active
        target = None
        line_state = None
        local = None
        if active is None or context.project_id != active.project_ref.identity.value:
            status = MappingStatus.NO_PROJECT
        elif active.formal_variant_ref is None or context.variant_id != active.formal_variant_ref.identity.value:
            status = MappingStatus.NO_VARIANT
        elif (binding := project_paratranz_binding(active.project)) is None:
            status = MappingStatus.NO_TARGET
        else:
            target = TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id)
            repository = self._repository_for(context.project_id)
            local = SqliteEffectiveTerminologySnapshotPort(repository).snapshot(context.project_id, context.variant_id)
            if local.status is EffectiveSnapshotStatus.NO_PROJECT_VERSION:
                status = MappingStatus.NO_VERSION
            elif local.status is not EffectiveSnapshotStatus.READY:
                status = MappingStatus.STORAGE_UNAVAILABLE
            elif (status := self._account_status(target)) is MappingStatus.READY:
                line_state = repository.sync_state.resolve_line(context.project_id, context.variant_id, target)
                status = mapping_status(line_state, mode)
        check = TerminologySyncPreflight(
            mode=mode,
            available=status is MappingStatus.READY,
            project_id=context.project_id,
            variant_id=context.variant_id,
            local_version_id=None if local is None else local.version_id,
            local_content_digest=None if local is None else local.content_digest,
            target=target,
            profile_id=None if line_state is None or line_state.line is None else line_state.line.line_id,
            mapping_status=status.value,
            diagnostics=() if status is MappingStatus.READY else (MAPPING_MESSAGES[status],),
        )
        return check, line_state

    def _account_status(self, target: TerminologySyncTarget) -> MappingStatus:
        # Both the worker's bound client and the current account must match.
        for config in (self._config, ParatranzConfig.create_or_load()):
            if not config.credential_configured:
                return MappingStatus.NO_CREDENTIALS
            if (
                not target.verified
                or TerminologySyncTarget(config.base_url, config.user_id, target.remote_project_id) != target
            ):
                return MappingStatus.ACCOUNT_CHANGED
        return MappingStatus.READY

    def planning_request(self, context: RequestContext, mode) -> CreateTerminologySyncPlanRequest:
        preflight = self.preflight(context, mode)
        if (
            not preflight.available
            or preflight.project_id is None
            or preflight.variant_id is None
            or preflight.target is None
        ):
            raise RuntimeError("; ".join(preflight.diagnostics))
        active = self._lifecycle.active if self._lifecycle is not None else None
        return CreateTerminologySyncPlanRequest(
            preflight.project_id,
            preflight.variant_id,
            preflight.target,
            preflight.mode,
            None if active is None else active.persisted_project_revision,
        )

    def activate_mapping(
        self,
        context: RequestContext,
        mode,
        *,
        expected: TerminologySyncPreflight,
        replace_existing: bool = False,
    ) -> TerminologySyncPreflight:
        mode = TerminologySyncMode(mode)
        if context.project_id is None or context.variant_id is None:
            raise ValueError("terminology sync mapping requires Project and Variant context")
        checked, state = self._inspect(context, mode)
        target = checked.target
        if checked != expected or target is None or state is None:
            raise TerminologySyncPlanStaleError("reviewed terminology association changed before activation")
        if not checked.can_activate or replace_existing != checked.requires_replacement:
            raise PermissionError("missing approval for terminology association")
        repository = self._repository_for(context.project_id)
        if state.line is None or state.line.variant_id != context.variant_id:
            now = self._clock.now() if self._clock is not None else None
            if now is None:
                from datetime import UTC, datetime

                now = datetime.now(UTC)
            mapping_revision = 0 if state.profile is None else state.profile.mapping_revision + 1
            profile_revision = 0 if state.line is None else state.line.profile_revision + 1
            line_id = sync_line_id(
                project_id=context.project_id,
                variant_id=context.variant_id,
                target_identity=target.target_id,
                profile_revision=profile_revision,
            )
            line = TerminologySyncLine(
                line_id,
                context.project_id,
                context.variant_id,
                target,
                profile_revision,
                now.isoformat(),
            )
            profile = TerminologySyncProfile(line_id, 0, mode=mode, mapping_revision=mapping_revision)
            if state.line is None:
                repository.sync_state.activate_line(line, profile)
            else:
                repository.sync_state.replace_active_variant_mapping(
                    line,
                    profile,
                    expected_mapping_revision=state.profile.mapping_revision,
                    retired_at=now.isoformat(),
                )
        elif state.profile is not None and state.profile.mode is not mode:
            from dataclasses import replace

            repository.sync_state.update_profile(
                replace(state.profile, revision=state.profile.revision + 1, mode=mode),
                expected_revision=state.profile.revision,
            )
        return self.preflight(context, mode)


class ProductionSyncInputs(TerminologySyncPlanningInputPort, TerminologySyncFreshInputPort):
    def __init__(
        self,
        repository_for: Callable[[str], SqliteTerminologyRepository],
        lifecycle: ProjectLifecycleService | None,
        *,
        remote: ParaTranzTermsService,
    ) -> None:
        self._repository_for = repository_for
        self._lifecycle = lifecycle
        self._remote = remote
        self._requests: dict[str, CreateTerminologySyncPlanRequest] = {}

    def load(self, request: CreateTerminologySyncPlanRequest) -> TerminologySyncPlannerInput:
        inputs = self._load(request)
        plan_hash = TerminologySyncPlanner().plan(inputs).plan_hash
        self._requests[plan_hash] = request
        return inputs

    def load_for_plan(self, plan_hash: str) -> TerminologySyncPlannerInput:
        try:
            request = self._requests[plan_hash]
        except KeyError as exc:
            raise KeyError("unknown terminology sync plan inputs") from exc
        return self._load(request)

    def _load(self, request: CreateTerminologySyncPlanRequest) -> TerminologySyncPlannerInput:
        lifecycle = self._lifecycle
        active = None if lifecycle is None else lifecycle.active
        if (
            active is None
            or active.project_ref.identity.value != request.local_project_id
            or active.formal_variant_ref is None
            or active.formal_variant_ref.identity.value != request.local_variant_id
            or active.persisted_project_revision != request.binding_revision
        ):
            raise TerminologySyncPlanStaleError("Project binding revision changed after terminology sync planning")
        from transbridge.application.projects import project_paratranz_binding

        binding = project_paratranz_binding(active.project)
        if binding is None:
            raise TerminologySyncPlanStaleError("ParaTranz binding was removed after terminology sync planning")
        config = ParatranzConfig.create_or_load()
        current_target = TerminologySyncTarget(config.base_url, config.user_id, binding.project_id)
        bound_target = TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id)
        if not config.credential_configured or current_target != request.target or bound_target != request.target:
            raise TerminologySyncPlanStaleError(
                "ParaTranz target/account/endpoint changed after terminology sync planning"
            )
        repository = self._repository_for(request.local_project_id)
        state = repository.sync_state
        line_state = state.resolve_line(request.local_project_id, request.local_variant_id, request.target)
        if mapping_status(line_state, request.mode) is not MappingStatus.READY:
            raise TerminologySyncPlanStaleError("terminology sync mapping is no longer available")
        local = SqliteEffectiveTerminologySnapshotPort(repository).snapshot(
            request.local_project_id,
            request.local_variant_id,
        )
        remote = self._remote.snapshot_terms(request.target.remote_project_id)
        return TerminologySyncPlannerInput(
            line=line_state.line,
            profile=line_state.profile,
            local_snapshot=local,
            remote_snapshot=remote,
            baseline=line_state.baseline,
            item_links=tuple(iter_sync_item_links(state, line_state.line.line_id)),
            binding_revision=request.binding_revision,
            variant_mapping_conflict=line_state.diagnostic == "variant_mapping_conflict",
        )
