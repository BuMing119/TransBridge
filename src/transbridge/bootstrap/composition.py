# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Single construction graph for a TransBridge process."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import contextmanager, nullcontext
import logging
from pathlib import Path
import sys
from typing import Any

from transbridge.application.capabilities import (
    CapabilityId,
    CapabilityRegistry,
    CapabilityReport,
    CapabilityState,
)
from transbridge.application.ports import ClosablePort, closeables
from transbridge.application.projects.dictionary_apply import automatic_dictionary_library
from transbridge.application.projects.source_references import ProjectSourceReferences
from transbridge.application.tasks import (
    BoundedThreadPoolBackend,
    FilesystemCheckpointCatalog,
    RecoveryCatalog,
    RecoveryExpectationRegistry,
    RuntimeTaskProjection,
    TaskCenterActions,
    TaskHistoryNavigationRegistry,
    TaskHistoryRecorder,
    TaskRecoveryIntentRegistry,
    TaskRetryIntentRegistry,
    TaskRuntime,
)
from transbridge.application.terminology.changelog_queries import ChangeLogQueryService
from transbridge.application.terminology.report_queries import TerminologyReportQueryService
from transbridge.application.terminology.runtime import (
    TerminologyTaskEntrypoint,
    TerminologyWorkloadRegistry,
    UnavailableTerminologyCommitPort,
)
from transbridge.application.use_cases import ValidateContextUseCase
from transbridge.config import ConfigRepository, UiPreferenceRepository, default_config_repository
from transbridge.config.dictionary_preferences import DictionaryPreferences
from transbridge.config.nexus import NexusConfig
from transbridge.config.paths import get_data_dir, translation_progress_root
from transbridge.config.task_results import TaskResultPreferenceRepository
from transbridge.config.text_encoding import TextEncodingDefaults
from transbridge.persistence.task_store import TaskStore

from .adapters import DenyByDefaultSecurity, NullSecretStore, SystemClock, UuidGenerator
from .nexus import build_nexus_client
from .persistence import build_persistence_v2_services
from .runtime import AppRuntime, RuntimePorts, UseCaseRegistry

_logger = logging.getLogger(__name__)


def _project_deletion_scope(terminology, projects):
    @contextmanager
    def drain(project_id):
        with (
            projects.deletion_scope(project_id) if projects is not None else nullcontext(),
            terminology.deletion_scope(project_id) if terminology is not None else nullcontext(),
        ):
            yield

    return drain


def build_runtime(
    settings: Mapping[str, Any] | None = None,
    *,
    capabilities: CapabilityRegistry | Iterable[CapabilityReport] | None = None,
    ports: RuntimePorts | None = None,
    use_cases: Mapping[str, Any] | None = None,
    task_runtime: TaskRuntime | None = None,
    resources: Iterable[ClosablePort] = (),
) -> AppRuntime:
    """Build a fully isolated runtime without importing GUI frameworks."""

    runtime_ports = ports or RuntimePorts(
        clock=SystemClock(),
        ids=UuidGenerator(),
        secrets=NullSecretStore(),
        security=DenyByDefaultSecurity(),
    )
    capability_reports = capabilities.snapshot() if isinstance(capabilities, CapabilityRegistry) else capabilities or ()
    runtime_capabilities = CapabilityRegistry(capability_reports)
    runtime_use_cases = UseCaseRegistry(use_cases)
    if "terminology_repository" in runtime_use_cases.names():
        terminology_repository = runtime_use_cases.resolve("terminology_repository")
        if "terminology_artifact_ledger" not in runtime_use_cases.names():
            runtime_use_cases.register("terminology_artifact_ledger", terminology_repository)
        if "terminology_report_queries" not in runtime_use_cases.names():
            runtime_use_cases.register(
                "terminology_report_queries",
                TerminologyReportQueryService(terminology_repository),
            )
        if "terminology_changelog_queries" not in runtime_use_cases.names():
            runtime_use_cases.register(
                "terminology_changelog_queries",
                ChangeLogQueryService(getattr(terminology_repository, "changelogs", terminology_repository)),
            )
    if "validate_context" not in runtime_use_cases.names():
        runtime_use_cases.register("validate_context", ValidateContextUseCase(runtime_ports.secrets))
    tasks = task_runtime or TaskRuntime(
        id_generator=runtime_ports.ids,
        clock=runtime_ports.clock,
        backend=BoundedThreadPoolBackend(max_workers=3),
    )
    runtime_settings = dict(settings or {})
    if any(
        name not in runtime_use_cases.names()
        for name in (
            "ui_preferences",
            "task_result_preferences",
            "text_encoding_defaults",
            "dictionary_preferences",
            "nexus_config",
        )
    ):
        ui_config_path = runtime_settings.get("ui_config_path")
        config_repository = (
            default_config_repository()
            if ui_config_path is None
            else ConfigRepository(
                path=ui_config_path,
                legacy_path=runtime_settings.get("legacy_config_path", ui_config_path),
            )
        )
        if "ui_preferences" not in runtime_use_cases.names():
            runtime_use_cases.register("ui_preferences", UiPreferenceRepository(config_repository))
        if "dictionary_preferences" not in runtime_use_cases.names():
            runtime_use_cases.register("dictionary_preferences", DictionaryPreferences(config_repository))
        if "task_result_preferences" not in runtime_use_cases.names():
            runtime_use_cases.register("task_result_preferences", TaskResultPreferenceRepository(config_repository))
        if "text_encoding_defaults" not in runtime_use_cases.names():
            runtime_use_cases.register("text_encoding_defaults", TextEncodingDefaults(config_repository))
        if "nexus_config" not in runtime_use_cases.names():
            # Personal keys may be used in source builds and explicitly designated test builds only.
            personal_testing = runtime_settings.get("nexus_personal_testing", not getattr(sys, "frozen", False))
            runtime_use_cases.register(
                "nexus_config",
                NexusConfig(
                    config_repository, client_factory=build_nexus_client, personal_testing=personal_testing is True
                ),
            )
    persistence_root = runtime_settings.get("persistence_v2_root")
    if persistence_root is None:
        persistence_root = Path(get_data_dir())
    translation_memory_root = runtime_settings.get("translation_memory_root")
    dictionary_preferences = runtime_use_cases.resolve("dictionary_preferences")
    persistence = build_persistence_v2_services(
        persistence_root,
        id_factory=runtime_ports.ids.new_id,
        timestamp_factory=lambda: runtime_ports.clock.now().isoformat(),
        text_encoding_defaults=runtime_use_cases.resolve("text_encoding_defaults"),
        initial_dictionary=lambda encodings: automatic_dictionary_library(
            None, encodings=encodings, base_dir=translation_memory_root, preferences=dictionary_preferences
        ),
    )
    if "task_store" in runtime_use_cases.names():
        task_store = runtime_use_cases.resolve("task_store")
    else:
        artifacts_root = translation_progress_root() if runtime_settings.get("persistence_v2_root") is None else None
        task_store = TaskStore(Path(persistence_root) / "task-store-v1", artifacts_root=artifacts_root)
        runtime_use_cases.register("task_store", task_store)
    task_data_root = task_store.root
    task_history = (
        runtime_use_cases.resolve("task_history") if "task_history" in runtime_use_cases.names() else task_store
    )
    task_history_recorder = TaskHistoryRecorder(
        tasks,
        task_history,
        on_failure=lambda issue: _logger.warning(
            "Cannot persist task %s: %s (%s)", issue.run_id, issue.message, issue.code
        ),
    )
    task_recovery_expectations = RecoveryExpectationRegistry()
    task_recovery = RecoveryCatalog(
        FilesystemCheckpointCatalog(task_data_root / "checkpoints"),
        task_recovery_expectations,
    )
    task_retry_intents = TaskRetryIntentRegistry()
    task_recovery_intents = TaskRecoveryIntentRegistry()
    from transbridge.application.assistant_requests.recovery import request_recovery_preflight
    from transbridge.application.assistant_requests.task_controls import request_task_control

    request_preflight = request_recovery_preflight(persistence.gui_session_commands.assistant_requests)
    agent_projects = None
    if runtime_settings.get("entrypoint") == "gui" and "assistant_agent_resources" not in runtime_use_cases.names():
        from transbridge.smart_assistant.agents.desktop import desktop_agent_resources

        defaults = desktop_agent_resources()
        if runtime_settings.get("assistant_agents_enabled", True) is not True:
            defaults["enabled"] = False
        runtime_use_cases.register("assistant_agent_resources", defaults)
    if "assistant_agent_resources" in runtime_use_cases.names():
        from .assistant_agents import bind_agent_runtime

        agent_projects = bind_agent_runtime(
            runtime_use_cases, persistence.gui_session_commands.assistant_requests, tasks
        )
    from transbridge.application.assistant_requests.deletion import deletion_preflight

    persistence.session_lifecycle.set_delete_preflight(
        deletion_preflight(persistence.gui_session_commands.assistant_requests, tasks)
    )
    task_history_navigators = TaskHistoryNavigationRegistry()
    existing_use_cases = set(runtime_use_cases.names())
    if "task_retry_intents" in existing_use_cases:
        task_retry_intents = runtime_use_cases.resolve("task_retry_intents")
    if "task_recovery_intents" in existing_use_cases:
        task_recovery_intents = runtime_use_cases.resolve("task_recovery_intents")
    task_retry_intents.set_request_preflight(request_preflight)
    task_recovery_intents.set_request_preflight(request_preflight)
    task_projection = (
        runtime_use_cases.resolve("task_projection")
        if "task_projection" in existing_use_cases
        else RuntimeTaskProjection(tasks)
    )
    task_projection.set_request_control(
        request_task_control(persistence.gui_session_commands.assistant_requests, tasks)
    )
    task_center_actions = TaskCenterActions(
        runtime_use_cases.resolve("task_history") if "task_history" in existing_use_cases else task_history,
        runtime_use_cases.resolve("task_recovery") if "task_recovery" in existing_use_cases else task_recovery,
        task_retry_intents,
        task_recovery_intents,
        (
            runtime_use_cases.resolve("task_history_navigators")
            if "task_history_navigators" in existing_use_cases
            else task_history_navigators
        ),
    )
    if "task_center_actions" in existing_use_cases:
        task_center_actions = runtime_use_cases.resolve("task_center_actions")
    task_center_actions.set_request_preflight(request_preflight)
    persistence_use_cases = {
        "persistence_v2": persistence,
        "project_lifecycle": persistence.project_lifecycle,
        "project_management": persistence.project_management,
        "project_provisioning": persistence.project_provisioning,
        "project_remote_bindings": persistence.project_remote_bindings,
        "project_catalog": persistence.project_catalog,
        "gui_project_commands": persistence.gui_project_commands,
        "current_project_opener": persistence.current_project_opener,
        "project_snapshots": persistence.project_snapshots,
        "project_archive": persistence.project_archive,
        "project_source_updates": persistence.project_source_updates,
        "project_text_encodings": persistence.project_text_encodings,
        "project_source_references": ProjectSourceReferences(persistence.projects, persistence.project_lifecycle),
        "session_lifecycle": persistence.session_lifecycle,
        "gui_session_commands": persistence.gui_session_commands,
        "project_projection": persistence.project_projection,
        "session_projection": persistence.session_projection,
        "source_baselines": persistence.baselines,
        "task_history": task_history,
        "task_recovery": task_recovery,
        "task_recovery_expectations": task_recovery_expectations,
        "task_retry_intents": task_retry_intents,
        "task_recovery_intents": task_recovery_intents,
        "task_history_navigators": task_history_navigators,
        "task_center_actions": task_center_actions,
        "task_projection": task_projection,
    }
    for name, use_case in persistence_use_cases.items():
        if name not in runtime_use_cases.names():
            runtime_use_cases.register(name, use_case)
    terminology_resource = None
    if "terminology_repository" not in runtime_use_cases.names():
        from .terminology import build_production_terminology

        terminology = build_production_terminology(
            root=persistence_root,
            lifecycle=persistence.project_lifecycle,
            task_runtime=tasks,
            ids=runtime_ports.ids,
            clock=runtime_ports.clock,
            max_unstreamed_source_count=int(runtime_settings.get("terminology_max_unstreamed_source_count", 50)),
            max_unstreamed_source_bytes=int(
                runtime_settings.get("terminology_max_unstreamed_source_bytes", 64 * 1024 * 1024)
            ),
            max_unstreamed_total_bytes=int(
                runtime_settings.get("terminology_max_unstreamed_total_bytes", 256 * 1024 * 1024)
            ),
        )
        production_use_cases = {
            "terminology_repository": terminology.repositories,
            "terminology_repository_factory": terminology.repositories,
            "terminology_build_input": terminology.build_inputs,
            "terminology_workloads": terminology.workloads,
            "terminology_tasks": terminology.tasks,
            "terminology_commit_port": terminology.commit_port,
            "terminology_ui_commands": terminology.commands,
            "terminology_ui_services_factory": terminology,
            "effective_terminology_factory": terminology,
            "terminology_profile_service_factory": terminology,
            "terminology_sync_service_factory": terminology,
        }
        for name, use_case in production_use_cases.items():
            runtime_use_cases.register(name, use_case)
        for capability_name in (
            "analysis-report",
            "draft-publish",
            "effective",
            "history-revert-changelog",
        ):
            runtime_capabilities.register(
                CapabilityReport(
                    CapabilityId(f"terminology.{capability_name}"),
                    CapabilityState.AVAILABLE,
                )
            )
        runtime_capabilities.register(
            CapabilityReport(
                CapabilityId("terminology.partial-publish"),
                CapabilityState.UNAVAILABLE,
                reasons=("部分完成的构建不支持发布。",),
                missing_prerequisites=("complete-build-required",),
            )
        )
        runtime_capabilities.register(
            CapabilityReport(
                CapabilityId("terminology.paratranz-sync"),
                CapabilityState.AVAILABLE,
            )
        )
        terminology_resource = terminology
    else:
        # Explicitly supplied repositories are a test/integration seam.  They
        # retain the historical fail-closed fallback unless the caller also
        # provides real runners and a business commit port.
        if "terminology_workloads" not in runtime_use_cases.names():
            runtime_use_cases.register("terminology_workloads", TerminologyWorkloadRegistry())
        if "terminology_tasks" not in runtime_use_cases.names():
            commit_port = (
                runtime_use_cases.resolve("terminology_commit_port")
                if "terminology_commit_port" in runtime_use_cases.names()
                else UnavailableTerminologyCommitPort()
            )
            runtime_use_cases.register(
                "terminology_tasks",
                TerminologyTaskEntrypoint(tasks, runtime_use_cases.resolve("terminology_workloads"), commit_port),
            )
    persistence.project_management.bind_deletion_scope(_project_deletion_scope(terminology_resource, agent_projects))
    if "history_search" not in runtime_use_cases.names():
        from transbridge.translation_memory.library import default_library_dir

        from .history_search import build_production_history_search

        if translation_memory_root is None:
            translation_memory_root = default_library_dir()
        history_search = build_production_history_search(
            persistence=persistence,
            task_runtime=tasks,
            translation_memory_root=translation_memory_root,
        )
        runtime_use_cases.register("history_search", history_search.query)
        runtime_use_cases.register("history_search_refresh", history_search.refresh)
        runtime_use_cases.register("history_search_tasks", history_search.tasks)
    task_history_recorder.start()
    return AppRuntime(
        settings=runtime_settings,
        capabilities=runtime_capabilities,
        ports=runtime_ports,
        use_cases=runtime_use_cases,
        tasks=tasks,
        resources=closeables(resources),
        internal_resources=closeables(
            resource
            for resource in (persistence, task_history_recorder, terminology_resource, agent_projects)
            if resource is not None
        ),
    )
