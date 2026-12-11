# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Production composition for the project terminology workbench."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING

from transbridge.application.contracts import RequestContext
from transbridge.application.io import default_format_catalog
from transbridge.application.projects import ProjectLifecycleService
from transbridge.application.terminology.browse_queries import TerminologyBrowseQueries
from transbridge.application.terminology.effective import SnapshotEffectiveTerminologyPort
from transbridge.application.terminology.input_capture import BuildInputCaptureService, TerminologyBuildInputPort
from transbridge.application.terminology.runtime import TerminologyTaskEntrypoint, TerminologyWorkloadRegistry
from transbridge.application.terminology.workloads import TerminologyWorkloadType
from transbridge.application.terminology_profiles import (
    ProfiledEffectiveTerminologySnapshotPort,
    TerminologyProfileService,
    is_profiled_version_id,
)
from transbridge.application.terminology_profiles.browse_queries import ProfiledTerminologyBrowseSnapshotPort
from transbridge.application.terminology_sync.draft_import import InboundDraftImportService
from transbridge.application.terminology_sync.draft_import_models import DraftImportChoice, DraftImportSelection
from transbridge.application.terminology_sync.executor import TerminologyBackupExecutor
from transbridge.application.terminology_sync.inbound_service import DurableTerminologyInboundService
from transbridge.application.terminology_sync.models import (
    TerminologySyncTarget,
    TerminologySyncTargetBinding,
)
from transbridge.application.terminology_sync.service import (
    TerminologySyncApplicationService,
)
from transbridge.application.terminology_sync.task_adapter import TerminologySyncTaskEntrypoint
from transbridge.application.terminology_sync.use_case import (
    TerminologySyncPlanningUseCase,
)
from transbridge.config import ParatranzConfig
from transbridge.persistence.terminology import SqliteEffectiveTerminologySnapshotPort

if TYPE_CHECKING:
    from transbridge.application.terminology.effective import EffectiveTerminologySnapshot
    from transbridge.application.terminology_profiles.models import PublishedTerminologyProfile
    from transbridge.application.translation.terminology_run_snapshot import TerminologyRunSnapshotRef
    from transbridge.paratranz.terms_service import ParaTranzTermsService

from .alignment_cache import AlignmentCacheRegistry
from .terminology_extraction import ProductionTerminologyBuildInputs
from .terminology_sources import ProjectSourceLeases
from .terminology_storage import (
    FormatCapabilities,
    LifecycleCapture,
    ProductionState,
    ProductionTerminologyCommitPort,
    ProjectTerminologyRepositories,
    RepositoryBaselines,
)
from .terminology_sync_inputs import ProductionSyncContext, ProductionSyncInputs, iter_sync_item_links
from .terminology_workloads import (
    BuildRunner,
    ChangelogRunner,
    HistoryCompareRunner,
    ProductionTerminologyCommands,
    PublishRunner,
    ReportRunner,
)


@dataclass(frozen=True, slots=True)
class ProductionTerminologyComposition:
    repositories: ProjectTerminologyRepositories
    build_inputs: TerminologyBuildInputPort
    workloads: TerminologyWorkloadRegistry
    tasks: TerminologyTaskEntrypoint
    commands: ProductionTerminologyCommands
    commit_port: ProductionTerminologyCommitPort
    lifecycle: ProjectLifecycleService | None = None
    ids: object | None = None
    clock: object | None = None
    _sync_services: dict[tuple[str, str, str, str | None], TerminologySyncApplicationService] = field(
        default_factory=dict, compare=False, repr=False
    )
    _profile_services: dict[str, TerminologyProfileService] = field(default_factory=dict, compare=False, repr=False)
    _sync_resources: list[ParaTranzTermsService] = field(default_factory=list, compare=False, repr=False)
    _sync_lock: RLock = field(default_factory=RLock, compare=False, repr=False)
    _alignment_caches: AlignmentCacheRegistry = field(default_factory=AlignmentCacheRegistry, compare=False, repr=False)

    def services_for(self, context: RequestContext):
        from transbridge.ui.tools.terminology.presenter import TerminologyUiServices

        queries = None if context.project_id is None else self.repositories.for_project(context.project_id)
        sync = None
        browsing = None
        if context.project_id is not None and context.variant_id is not None:
            sync = self.sync_service_for(context)
            browsing = TerminologyBrowseQueries(
                queries,
                ProfiledTerminologyBrowseSnapshotPort(
                    SqliteEffectiveTerminologySnapshotPort(queries), self.profile_service_for(context.project_id)
                ),
            )
        return TerminologyUiServices(self.build_inputs, queries, self.commands, self.tasks.runtime, sync, browsing)

    def sync_service_for(self, context: RequestContext) -> TerminologySyncApplicationService:
        if context.project_id is None or context.variant_id is None:
            raise ValueError("terminology sync requires Project and Variant context")
        key = (context.owner_id, context.project_id, context.variant_id, context.session_id)
        with self._sync_lock:
            existing = self._sync_services.get(key)
            if existing is not None:
                return existing
            # Keep generic runtime composition headless. The ParaTranz adapter
            # reaches the HTTP/infra package and is only needed after a user
            # explicitly opens a scoped synchronization workflow.
            from transbridge.paratranz.terms_service import ParaTranzTermsService

            config = ParatranzConfig.create_or_load()
            remote = ParaTranzTermsService.from_config(config)
            contexts = ProductionSyncContext(
                self.repositories.for_project, self.lifecycle, config=config, clock=self.clock
            )
            inputs = ProductionSyncInputs(self.repositories.for_project, self.lifecycle, remote=remote)
            planning = TerminologySyncPlanningUseCase(inputs)
            repository = self.repositories.for_project(context.project_id)
            inbound_store = repository.inbound_reviews
            inbound = _production_inbound_service(repository, self.lifecycle, self.clock, self.ids)
            executor = TerminologyBackupExecutor(
                remote,
                repository.sync_state,
                inputs,
                bindings=_ProductionSyncBindingResolver(self.lifecycle),
                inbound_store=inbound_store,
            )
            task_entrypoint = TerminologySyncTaskEntrypoint(self.tasks.runtime, executor)
            service = TerminologySyncApplicationService(
                contexts=contexts,
                planning=planning,
                tasks=task_entrypoint,
                runtime=self.tasks.runtime,
                inbound=inbound,
                bidirectional_tasks=task_entrypoint,
            )
            self._sync_resources.append(remote)
            self._sync_services[key] = service
            return service

    def profile_service_for(self, project_id: str) -> TerminologyProfileService:
        """Return the one profile application service bound to a Project repository."""

        if not project_id.strip():
            raise ValueError("terminology profile service requires a Project identity")
        with self._sync_lock:
            existing = self._profile_services.get(project_id)
            if existing is not None:
                return existing
            repository = self.repositories.for_project(project_id)
            now = getattr(getattr(self, "clock", None), "now", None)
            new_id = getattr(getattr(self, "ids", None), "new_id", None)
            service = TerminologyProfileService(
                repository.localization_profiles,
                now=now if callable(now) else None,
                new_id=new_id if callable(new_id) else None,
            )
            self._profile_services[project_id] = service
            return service

    def base_terminology_snapshot(self, project_id: str, variant_id: str):
        """Read the unprofiled snapshot used to prove export completeness."""

        repository = self.repositories.for_project(project_id)
        return SqliteEffectiveTerminologySnapshotPort(repository).snapshot(project_id, variant_id)

    def dictionary_terminology(
        self, project_id: str, variant_id: str
    ) -> tuple[PublishedTerminologyProfile, EffectiveTerminologySnapshot] | None:
        """Use the persisted association of the body being read or written."""
        selection = self.repositories.formal_profile_selection(project_id, variant_id)
        if selection is None:
            return None
        profile = self.profile_service_for(project_id).published_revision(selection.profile_id, selection.revision)
        if profile is None or profile.project_id != project_id:
            raise ValueError("工程关联的已发布正文译名方案不可用。")
        return profile, self.base_terminology_snapshot(project_id, variant_id)

    def alignment_cache_for(self, project_id: str, variant_id: str):
        return self._alignment_caches.for_variant(self.repositories, self.lifecycle, project_id, variant_id)

    def close(self) -> None:
        self._alignment_caches.close()
        with self._sync_lock:
            resources = tuple(self._sync_resources)
            self._sync_resources.clear()
            self._sync_services.clear()
            self._profile_services.clear()
        for resource in reversed(resources):
            resource.close()
        self.repositories.close()

    @contextmanager
    def deletion_scope(self, project_id: str):
        with self.repositories.deletion_scope(project_id):
            self._alignment_caches.close_project(project_id)
            yield
        with self._sync_lock:
            self._profile_services.pop(project_id, None)
            for key in tuple(self._sync_services):
                if key[1] == project_id:
                    del self._sync_services[key]

    def effective_adapter(self, project_id: str, variant_id: str):
        """Create an adapter enabled by the existence of a published version."""

        from transbridge.ai_translator.project_terminology_adapter import (
            ProjectTerminologyAdapter,
            PublishedEffectiveTerminologyGate,
        )

        repository = self.repositories.for_project(project_id)
        snapshots = ProfiledEffectiveTerminologySnapshotPort(
            SqliteEffectiveTerminologySnapshotPort(repository),
            self.profile_service_for(project_id),
        )
        return ProjectTerminologyAdapter(
            SnapshotEffectiveTerminologyPort(snapshots),
            PublishedEffectiveTerminologyGate(
                lambda candidate_project, candidate_variant: (
                    repository.effective_version(candidate_project, candidate_variant) is not None
                    or self.profile_service_for(candidate_project).selected_revision(
                        candidate_project, candidate_variant
                    )
                    is not None
                )
            ),
        )

    def freeze_echo_links(self, ref: TerminologyRunSnapshotRef):
        """Freeze only baseline-proven ParaTranz echoes for an exact AI version."""

        from transbridge.ai_translator.terminology_echo_proof import freeze_sync_echo_links, unmapped_profile_echo_links
        from transbridge.application.projects import project_paratranz_binding

        if is_profiled_version_id(ref.version_id):
            return unmapped_profile_echo_links(ref)

        lifecycle = self.lifecycle
        active = None if lifecycle is None else lifecycle.active
        if active is None or active.project_ref.identity.value != ref.local_project_id:
            return None
        binding = project_paratranz_binding(active.project)
        if binding is None:
            return None
        target = TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id)
        repository = self.repositories.for_project(ref.local_project_id)
        state = repository.sync_state
        line_state = state.resolve_line(ref.local_project_id, ref.local_variant_id, target)
        line = line_state.line
        if line is None:
            return None

        def load_decisions():
            return (
                SqliteEffectiveTerminologySnapshotPort(repository)
                .snapshot(ref.local_project_id, ref.local_variant_id, ref.version_id)
                .decisions
            )

        return freeze_sync_echo_links(
            ref, target.target_id, line_state.baseline, load_decisions, iter_sync_item_links(state, line.line_id)
        )


class _ProductionDraftState:
    def __init__(self, line_reader, repository) -> None:
        self._line_reader = line_reader
        self._repository = repository

    def current_line(self, project_id: str, variant_id: str):
        return self._line_reader.read_line(None, project_id, variant_id)

    def effective_decisions(self, line):
        version = self._repository.effective_version(line.project_id, line.variant_id)
        return () if version is None else version.decisions


def _production_inbound_service(repository, lifecycle, clock, ids):
    from .terminology_draft_access import LifecycleDraftLineReader
    from .terminology_review import RequestManualActor

    line_reader = LifecycleDraftLineReader(lifecycle, repository)
    transactions = repository.draft_transactions(line_reader)
    importer = InboundDraftImportService(
        repository.inbound_reviews,
        transactions,
        _ProductionDraftState(line_reader, repository),
        RequestManualActor(),
        clock,
        ids,
    )
    durable = DurableTerminologyInboundService(repository.inbound_reviews, importer)
    return _ProductionInboundApplication(repository.inbound_reviews, transactions, line_reader, durable)


class _ProductionInboundApplication:
    def __init__(self, store, transactions, line_reader, durable) -> None:
        self._store = store
        self._transactions = transactions
        self._line_reader = line_reader
        self._durable = durable

    def list_inbound(self, context: RequestContext):
        return self._durable.list_inbound(context)

    def get_inbound(self, context: RequestContext, change_set_id: str):
        return self._durable.get_inbound(context, change_set_id)

    def prepare_selection(
        self,
        context: RequestContext,
        change_set_id: str,
        choices: tuple[DraftImportChoice, ...],
    ) -> DraftImportSelection:
        change_set = self._durable.get_inbound(context, change_set_id)
        review = self._store.get_review_state(change_set_id)
        line = self._line_reader.read_line(None, change_set.project_id, change_set.variant_id)
        draft = self._transactions.active_draft(change_set.project_id, change_set.variant_id)
        from transbridge.application.terminology.drafts import DraftWriteExpectation

        expectation = None if draft is None else DraftWriteExpectation.from_draft(draft, line)
        return DraftImportSelection(
            change_set_id,
            change_set.content_digest,
            review.revision,
            line,
            choices,
            expectation,
        )

    def preview_import(self, selection):
        return self._durable.preview_import(selection)

    def commit_import(self, proposal, context):
        return self._durable.commit_import(proposal, context)


class _ProductionSyncBindingResolver:
    def __init__(self, lifecycle) -> None:
        self._lifecycle = lifecycle

    def resolve_target_binding(self, project_id: str) -> TerminologySyncTargetBinding | None:
        from transbridge.application.projects import project_paratranz_binding

        active = None if self._lifecycle is None else self._lifecycle.active
        if active is None or active.project_ref.identity.value != project_id:
            return None
        binding = project_paratranz_binding(active.project)
        if binding is None:
            return None
        return TerminologySyncTargetBinding(
            project_id,
            TerminologySyncTarget(binding.endpoint, binding.account_user_id, binding.project_id),
            active.persisted_project_revision,
        )


def build_production_terminology(
    *,
    root: str | Path,
    lifecycle: ProjectLifecycleService,
    task_runtime,
    ids,
    clock,
    max_unstreamed_source_count: int = 50,
    max_unstreamed_source_bytes: int = 64 * 1024 * 1024,
    max_unstreamed_total_bytes: int = 256 * 1024 * 1024,
) -> ProductionTerminologyComposition:
    repositories = ProjectTerminologyRepositories(root)
    leases = ProjectSourceLeases(root, lifecycle)
    capabilities = FormatCapabilities(default_format_catalog())
    state = ProductionState()
    build_inputs = BuildInputCaptureService(
        LifecycleCapture(lifecycle),
        leases,
        capabilities,
        RepositoryBaselines(repositories),
        max_unstreamed_source_count=max_unstreamed_source_count,
        max_unstreamed_source_bytes=max_unstreamed_source_bytes,
        max_unstreamed_total_bytes=max_unstreamed_total_bytes,
    )
    build_inputs = ProductionTerminologyBuildInputs(build_inputs)
    commit_port = ProductionTerminologyCommitPort(lifecycle, repositories, state, leases)
    registry = TerminologyWorkloadRegistry()
    registry.bind(TerminologyWorkloadType.BUILD, BuildRunner(repositories, state, capabilities.catalog, ids, lifecycle))
    registry.bind(TerminologyWorkloadType.HISTORY_COMPARE, HistoryCompareRunner(repositories, state))
    registry.bind(TerminologyWorkloadType.PUBLISH, PublishRunner(repositories, state))
    registry.bind(TerminologyWorkloadType.REPORT_RENDER, ReportRunner(repositories, state))
    registry.bind(TerminologyWorkloadType.CHANGELOG_RENDER, ChangelogRunner(repositories, state))
    tasks = TerminologyTaskEntrypoint(task_runtime, registry, commit_port)
    commands = ProductionTerminologyCommands(
        tasks,
        repositories,
        repositories.paths,
        state,
        ids,
        clock,
        build_inputs,
        lifecycle,
    )
    return ProductionTerminologyComposition(
        repositories,
        build_inputs,
        registry,
        tasks,
        commands,
        commit_port,
        lifecycle,
        ids=ids,
        clock=clock,
    )


__all__ = [
    "ProductionTerminologyComposition",
    "ProductionTerminologyCommands",
    "ProjectTerminologyRepositories",
    "build_production_terminology",
]
