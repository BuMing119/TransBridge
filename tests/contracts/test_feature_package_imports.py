# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Existing callers and persisted class references must resolve to the original public names."""

from importlib import import_module

import pytest


@pytest.mark.parametrize(
    ("package", "symbols"),
    [
        (
            "application.tasks.actions",
            (
                "TaskCenterAction TaskCenterActionError TaskCenterActionResult TaskCenterActions TaskCenterItem "
                "TaskHistoryNavigationRegistry TaskHistoryNavigator TaskRecoveryIntent TaskRecoveryIntentRegistry"
            ),
        ),
        (
            "application.terminology.incremental",
            (
                "BuildReuseDecision IncrementalBuildOutcome IncrementalBuildPlanner IncrementalCachePort "
                "IncrementalTerminologyBuilder RecomputePlan parse_content_key"
            ),
        ),
        (
            "application.io.operation_write",
            (
                "HydratedWriteDraft WritePreflightCheck FrozenWriteEntryProjection WriteEntryProjectionSource "
                "HydratedWritePreflight HydratedWritePreflightService HydratedWriteWorkload"
            ),
        ),
        (
            "application.io.plugin_transfer",
            "PluginTransferDraft PluginTransferPreflight PluginTransferPreflightService PluginTransferWorkload",
        ),
        (
            "ui.foundation.adapters",
            "DomainBrush DomainBrushes RichTextThemeAdapter ThemeSubscription ThemeView",
        ),
        ("ui.paratranz.string_dialogs", "_CreateStringDialog _BatchStageDialog _SyncTranslationDialog"),
        ("ui.tools.ai_translator.config_view", "AITranslatorView ConfigAutosaveBinding WindowConfigView"),
        ("ui.tools.smart_assistant.tool_card", "ToolCard BatchToolCard"),
        (
            "application.translation.postprocess_report",
            (
                "ReportRenderResult ReportRendererPort ReportRenderOutcome JsonReportRenderer "
                "CsvReportRenderer ExcelReportRenderer default_report_renderers render_report_bundle render_report"
            ),
        ),
        (
            "bootstrap.history_search",
            (
                "ProductionHistorySearch ProjectVariantHistoryProvider DictionaryHistoryProvider "
                "TerminologyHistoryProvider build_production_history_search"
            ),
        ),
        ("ui.paratranz.term_dialogs", "TermFormDialog TermHistoryDialog"),
        (
            "application.history_search.service",
            (
                "ProviderResult HistorySearchProvider HistorySearchIndexPort HistorySearchQueryPort "
                "HistorySearchService HistorySearchRefreshService"
            ),
        ),
        ("application.tasks.backends", ("TaskBackend ThreadBackend BoundedThreadPoolBackend CallbackThreadBackend")),
        (
            "application.tasks.history",
            (
                "TaskHistoryError TaskHistoryRecord TaskHistoryPort InMemoryTaskHistoryPort "
                "FilesystemTaskHistoryPort TaskEventSource TaskHistoryFailure "
                "TaskHistoryRecorder"
            ),
        ),
        (
            "application.translation.candidate_checkpoint",
            (
                "TranslationCheckpoint TranslationCheckpointPort InMemoryTranslationCheckpointPort "
                "FilesystemTranslationCheckpointPort"
            ),
        ),
        (
            "application.translation.postprocess_checkpoint",
            (
                "PostProcessCheckpointEntry PostProcessCheckpoint PostProcessCheckpointPort "
                "InMemoryPostProcessCheckpointPort FilesystemPostProcessCheckpointPort "
                "checkpoint_entry_from_candidate restore_candidates_from_checkpoint"
            ),
        ),
        (
            "application.terminology.runtime",
            (
                "TerminologyBusinessGuardResult TerminologyCommitPort UnavailableTerminologyCommitPort "
                "TerminologyRunLease ProgressHeartbeat TerminologyExecutionContext "
                "TerminologyWorkloadExecution TerminologyWorkloadRunner "
                "TerminologyWorkloadUnavailableError TerminologyWorkloadRegistry "
                "TerminologyCommitOutcome TerminologyCommitGuard TerminologyTaskEntrypoint"
            ),
        ),
        (
            "application.translation.postprocess_stages",
            (
                "PostProcessLlmPhase PostProcessLlmRequest PostProcessLlmResponse "
                "PostProcessLlmError PostProcessLlmPort OpenAiPostProcessHttpPort "
                "LlmClientPostProcessPort CheckerStage LlmPostProcessStage "
                "build_http_postprocess_stages"
            ),
        ),
        ("application.io.xml_adapters", ("EetXmlAdapter XtXmlAdapter")),
        (
            "infra.embedding_client",
            ("EmbeddingClient LocalSentenceTransformerClient OpenAIEmbeddingClient create_embedding_client"),
        ),
        ("parser.strings_file", ("SkyrimStringsFile PluginStringsLookup SkyrimStringsWriter PluginStringsWriter")),
        (
            "persistence.v2.lifecycle_transactions",
            ("ProjectLifecycleTransactionStore SessionLifecycleTransactionStore"),
        ),
        (
            "fomod.stages",
            (
                "PluginTranslationPort XmlTranslationPort PluginTranslationSummary "
                "XmlTranslationSummary DiscoverStage ExtractStage DiffStage "
                "MigrationPlanStage TranslationStage XmlStage FilterStage BuildStage "
                "PublishStage default_stages"
            ),
        ),
        (
            "fileops.archive",
            (
                "CancellationSignal ArchiveInspector ExtractionResult ArchiveCapabilityError "
                "ArchiveExtractionError ArchiveCancelledError LibraryArchiveInspector "
                "ArchiveExtractor inspect_archive extract pack"
            ),
        ),
        ("ui.shell.window_lifecycle", ("AutoSaveManager WindowLifecycle")),
        ("ui.shell.file_desk_controller", ("FileDeskController")),
        ("ui.dialogue.models", ("TopicTreeModel DialogueTableModel RecordFieldsModel")),
        ("ui.project_management_dialogs", ("VariantManagementDialog SnapshotHistoryDialog ProjectPropertiesDialog")),
        ("ui.shell.task_center", ("TaskCenterPanel TaskCenterController")),
        (
            "bootstrap.terminology_workloads",
            ("ProductionTerminologyCommands ReportRunner ChangelogRunner HistoryCompareRunner"),
        ),
        (
            "application.terminology.benchmark_gates",
            (
                "BudgetObservation BudgetCheckResult TerminologyBenchmarkBundleResult "
                "TerminologyBenchmarkBundleArtifact TerminologyBenchmarkBundleLoader "
                "write_benchmark_bundle TerminologyBenchmarkBundleEvaluator"
            ),
        ),
        ("smart_assistant.tools.types", ("ToolResult ExecutionContext HITLType HITLRequest HITLResponse")),
        (
            "config.paratranz_credentials",
            (
                "CredentialStorageError CredentialRef SecretStoreCapability CredentialStore "
                "EnvironmentCredentialProvider UnavailableCredentialStore "
                "WindowsCredentialStore default_credential_store redact_credential_data"
            ),
        ),
        (
            "application.projections.adapters",
            ("project_projection session_projection ProjectProjectionPublisher SessionProjectionPublisher"),
        ),
        ("ui.tools.terminology.object_views", "TermsView VersionsView"),
        ("ui.tools.smart_assistant.session_binding", "SessionBinding ConversationBinding"),
        (
            "infra.llm_reasoning",
            (
                "ReasoningCapability ReasoningCapabilityKey ReasoningCapabilityManager ReasoningCapabilityStatus "
                "ReasoningCapabilityStore ReasoningIntent ReasoningRequestPatch "
                "ReasoningScopedLLMClient with_reasoning_intent"
            ),
        ),
        (
            "infra.llm_reasoning_protocols",
            (
                "AnthropicReasoningProtocolMixin OpenAIReasoningProtocolMixin anthropic_reasoning_patch "
                "detect_anthropic_reasoning_capability detect_openai_reasoning_capability "
                "is_anthropic_reasoning_rejection is_openai_reasoning_rejection openai_reasoning_patch"
            ),
        ),
        ("ui.paratranz.project_dialogs", ("EditProjectDialog NewProjectDialog")),
    ],
)
def test_public_imports_resolve_to_the_implementation(package, symbols):
    public = import_module(f"transbridge.{package}")
    for name in symbols.split():
        exported = getattr(public, name)
        implementation = import_module(exported.__module__)
        assert implementation.__name__.startswith(f"{public.__name__}.")
        assert getattr(implementation, name) is exported
        assert name in public.__all__
