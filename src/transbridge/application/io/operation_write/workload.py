# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from transbridge.application.contracts import OperationResult

from ..catalog import FormatCatalog, default_format_catalog
from ..contracts import FormatId, SourceDescriptor, WriteRequest
from ..export_log import run_export
from ..publish import (
    FormatAdapterRenderer,
    FormatRoundTripValidator,
    OsPublishFilesystem,
    PublishCoordinator,
    PublishFilesystemPort,
    PublishTarget,
)
from ..stage_policy import DEFAULT_STAGE_POLICY, StagePolicyPort
from ..write_formats import write_artifact_paths
from .plan import HydratedWritePreflight
from .publication_result import export_scope, failed, operation_result
from .write_input import translation_entries, write_digest


class HydratedWriteWorkload:
    """Render from hydration, validate, then publish under one runtime permit."""

    supports_cancel = True

    def __init__(
        self,
        preflight: HydratedWritePreflight,
        *,
        catalog: FormatCatalog | None = None,
        filesystem: PublishFilesystemPort | None = None,
        stage_policy: StagePolicyPort | None = None,
    ) -> None:
        if not preflight.ready:
            raise ValueError("cannot construct write workload from a blocked preflight")
        self._preflight = preflight
        self._catalog = catalog or default_format_catalog()
        self._filesystem = filesystem or OsPublishFilesystem()
        self._stage_policy = stage_policy or DEFAULT_STAGE_POLICY

    def __call__(self, run_context) -> OperationResult[dict[str, object]]:
        return run_export(run_context, (self._preflight,), self._execute)

    def _execute(self, run_context):
        draft = self._preflight.draft
        entries = self._preflight.projected_entries or translation_entries(draft.entries)
        if (
            write_digest(
                draft,
                entries=entries,
                projection_identity=self._preflight.projection_identity,
            )
            != self._preflight.request_digest
        ):
            return failed("WRITE_REQUEST_CHANGED", "写回输入在预检后发生变化。", run_context.ref.run_id)
        adapter = self._catalog.adapter(draft.format_id)
        if adapter is None:
            return failed("FORMAT_ADAPTER_UNAVAILABLE", "写回格式适配器不可用。", run_context.ref.run_id)
        if self._preflight.artifact_fingerprints and tuple(
            self._filesystem.canonicalize(path)
            for path in write_artifact_paths(
                draft.source_snapshot, draft.target_path, draft.options, format_id=draft.format_id
            )
        ) != tuple(path for path, _fingerprint in self._preflight.artifact_fingerprints):
            return failed("TARGET_PATH_CHANGED", "输出目录在预检后发生变化。", run_context.ref.run_id)
        request_metadata = dict(draft.context.metadata)
        request_metadata.update(self._preflight.projection_metadata)
        request_context = replace(
            draft.context,
            run_id=run_context.ref.run_id,
            metadata=tuple(sorted(request_metadata.items())),
        )
        options = dict(draft.options)
        options["source_authority"] = "hydration-v2"
        if draft.format_id is FormatId.PLUGIN_SSE:
            options.setdefault("language", dict(draft.source_snapshot.metadata).get("localized_language", "english"))
        request = WriteRequest(
            target=SourceDescriptor(draft.target_path, display_name=Path(draft.target_path).name),
            format_id=draft.format_id,
            entries=entries,
            variant_revision=draft.variant_revision,
            context=request_context,
            source_snapshot=draft.source_snapshot,
            options=tuple(options.items()),
            cancellation=run_context.cancellation,
            stage_policy=self._stage_policy,
        )
        if len(self._preflight.artifact_fingerprints) > 1:
            from ..publish.plugin_bundle import PluginBundlePublisher

            result = PluginBundlePublisher(self._filesystem, adapter).publish(
                request,
                self._preflight.artifact_fingerprints,
                conflict_policy=draft.conflict_policy,
                backup_policy=draft.backup_policy,
                commit_guard=run_context.publish_commit_guard(),
            )
            return _with_export_metadata(result, self._preflight)
        target = PublishTarget(
            draft.target_path,
            conflict_policy=draft.conflict_policy,
            backup_policy=draft.backup_policy,
            expected_fingerprint=self._preflight.target_fingerprint,
        )
        coordinator = PublishCoordinator(self._filesystem)
        result = coordinator.publish(
            request,
            target,
            renderer=FormatAdapterRenderer(adapter),
            validator=FormatRoundTripValidator(adapter, self._filesystem),
            commit_guard=run_context.publish_commit_guard(),
        )
        return _with_export_metadata(
            operation_result(result, run_context.ref.run_id),
            self._preflight,
            artifact_sha256=() if result.manifest is None else (result.manifest.artifact_sha256,),
        )


def _with_export_metadata(
    result: OperationResult[dict[str, object]],
    checked: HydratedWritePreflight,
    *,
    artifact_sha256: tuple[str, ...] = (),
) -> OperationResult[dict[str, object]]:
    if result.value is None:
        return result
    metadata = dict(checked.projection_metadata)
    value = dict(result.value)
    if metadata:
        value["terminology_profile"] = metadata
    draft = checked.draft
    if result.is_success and draft.format_id is FormatId.PLUGIN_SSE:
        value["plugin"] = {
            "artifact_sha256": value.pop("artifact_sha256", artifact_sha256),
            **export_scope(draft, metadata, checked.projected_entries or draft.entries),
        }
    return replace(result, value=value)
