# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Resolve project bindings and capture fresh local and remote terminology sync inputs."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectLifecycleService
from transbridge.application.terminology.ports import ClockPort, PageRequest
from transbridge.application.terminology_sync.executor import TerminologySyncFreshInputPort
from transbridge.application.terminology_sync.identity import sync_line_id
from transbridge.application.terminology_sync.models import (
    TerminologySyncLine,
    TerminologySyncMode,
    TerminologySyncProfile,
    TerminologySyncTarget,
)
from transbridge.application.terminology_sync.planner import TerminologySyncPlanner, TerminologySyncPlannerInput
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
        mode = TerminologySyncMode(mode)
        diagnostics: list[str] = []
        if context.project_id is None:
            diagnostics.append("未打开 Project")
        if context.variant_id is None:
            diagnostics.append("未选择 active Variant")
        active = None if self._lifecycle is None else self._lifecycle.active
        binding = None
        if active is not None and context.project_id == active.project_ref.identity.value:
            from transbridge.application.projects import project_paratranz_binding

            binding = project_paratranz_binding(active.project)
        if binding is None:
            diagnostics.append("当前 Project 未绑定 ParaTranz 目标")
        if self._config.token is None:
            diagnostics.append("ParaTranz 凭据未配置")
        target = None
        line_state = None
        local = None
        if context.project_id is not None and context.variant_id is not None:
            repository = self._repository_for(context.project_id)
            local = SqliteEffectiveTerminologySnapshotPort(repository).snapshot(context.project_id, context.variant_id)
            if local.version_id is None:
                diagnostics.append("当前 Variant 没有已发布术语版本")
            if binding is not None:
                target = TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id)
                configured_target = TerminologySyncTarget(
                    self._config.base_url,
                    self._config.user_id,
                    binding.project_id,
                )
                if configured_target.target_id != target.target_id:
                    diagnostics.append("当前 ParaTranz endpoint/account 与已验证绑定不一致")
                line_state = repository.sync_state.resolve_line(context.project_id, context.variant_id, target)
                if line_state.line is None:
                    diagnostics.append("尚未建立 Project/Variant 与目标的同步映射")
                elif not line_state.writable:
                    diagnostics.append(
                        "目标已映射到另一 Variant，需要确认替换同步映射"
                        if line_state.diagnostic == "variant_mapping_conflict"
                        else line_state.diagnostic or "同步存储不可写"
                    )
                elif line_state.profile is None or line_state.profile.mode is not mode:
                    diagnostics.append(f"当前同步映射未配置为 {mode.value} 模式")
        return TerminologySyncPreflight(
            mode=mode,
            available=not diagnostics,
            project_id=context.project_id,
            variant_id=context.variant_id,
            local_version_id=None if local is None else local.version_id,
            local_content_digest=None if local is None else local.content_digest,
            target=target,
            profile_id=None if line_state is None or line_state.line is None else line_state.line.line_id,
            mapping_status="ready"
            if line_state is not None and line_state.writable and line_state.line is not None
            else "unmapped",
            diagnostics=tuple(diagnostics),
        )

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
        replace_existing: bool = False,
    ) -> TerminologySyncPreflight:
        mode = TerminologySyncMode(mode)
        if context.project_id is None or context.variant_id is None:
            raise ValueError("terminology sync mapping requires Project and Variant context")
        active = None if self._lifecycle is None else self._lifecycle.active
        if active is None or active.project_ref.identity.value != context.project_id:
            raise RuntimeError("the active Project changed before terminology sync mapping activation")
        from transbridge.application.projects import project_paratranz_binding

        binding = project_paratranz_binding(active.project)
        if binding is None:
            raise RuntimeError("bind the current Project to a verified ParaTranz target first")
        target = TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id)
        repository = self._repository_for(context.project_id)
        state = repository.sync_state.resolve_line(context.project_id, context.variant_id, target)
        if state.line is not None and state.line.variant_id != context.variant_id and not replace_existing:
            raise RuntimeError("the ParaTranz target is mapped to another Variant; use explicit replacement review")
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
        if current_target.target_id != request.target.target_id or bound_target.target_id != request.target.target_id:
            raise TerminologySyncPlanStaleError(
                "ParaTranz target/account/endpoint changed after terminology sync planning"
            )
        repository = self._repository_for(request.local_project_id)
        state = repository.sync_state
        line_state = state.resolve_line(request.local_project_id, request.local_variant_id, request.target)
        if line_state.line is None or line_state.profile is None:
            raise RuntimeError("terminology sync mapping is unavailable")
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
