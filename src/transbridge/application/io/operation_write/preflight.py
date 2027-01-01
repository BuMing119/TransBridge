# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import hashlib

from ..catalog import FormatCatalog, default_format_catalog
from ..contracts import CapabilityLevel, FormatId, SourceDescriptor, WriteRequest
from ..export_log import observe_checks
from ..plugin_bsa_output import conflicting_loose_outputs
from ..plugin_destination import PLUGIN_DESTINATION_MODE, validate_plugin_destination
from ..plugin_localized_sources import localized_physical_inputs
from ..publish import BackupPolicy, ConflictPolicy, FileFingerprint, OsPublishFilesystem, PublishFilesystemPort
from ..publish.target_directory import output_parent_available
from ..stage_policy import DEFAULT_STAGE_POLICY, StageOperation, StagePolicyPort
from ..write_formats import SST_FORMATS, source_output_compatible, write_artifact_paths
from .plan import (
    FrozenWriteEntryProjection,
    HydratedWriteDraft,
    HydratedWritePreflight,
    WriteEntryProjectionSource,
    WritePreflightCheck,
)
from .write_input import translation_entries, write_digest

_UNSET_PROJECTION = object()


class HydratedWritePreflightService:
    def __init__(
        self,
        catalog: FormatCatalog | None = None,
        filesystem: PublishFilesystemPort | None = None,
        *,
        stage_policy: StagePolicyPort | None = None,
        entry_projection: WriteEntryProjectionSource | None = None,
    ) -> None:
        self._catalog = catalog or default_format_catalog()
        self._filesystem = filesystem or OsPublishFilesystem()
        self._stage_policy = stage_policy or DEFAULT_STAGE_POLICY
        self._entry_projection = entry_projection

    def freeze_projection(self, draft: HydratedWriteDraft) -> FrozenWriteEntryProjection | None:
        if draft.entry_projection is not None:
            return draft.entry_projection
        if self._entry_projection is None or draft.context.project_id is None or draft.context.variant_id is None:
            return None
        return self._entry_projection.freeze(draft.context.project_id, draft.context.variant_id)

    @observe_checks
    def preflight(
        self,
        draft: HydratedWriteDraft,
        *,
        frozen_projection: FrozenWriteEntryProjection | None | object = _UNSET_PROJECTION,
    ) -> HydratedWritePreflight:
        if not draft.target_path.strip():
            return HydratedWritePreflight(
                draft,
                write_digest(draft),
                FileFingerprint.missing(),
                (
                    WritePreflightCheck("OUTPUT_WRITABLE", False, "请选择输出位置。"),
                    WritePreflightCheck("ATOMIC_REPLACE_AVAILABLE", False, "尚未选择输出位置。"),
                ),
            )
        target = self._filesystem.canonicalize(draft.target_path)
        adapter = self._catalog.adapter(draft.format_id)
        checks: list[WritePreflightCheck] = []
        entries = translation_entries(draft.entries)
        projection_identity = None
        projection_metadata: tuple[tuple[str, str], ...] = ()
        projection_diagnostics: tuple[object, ...] = ()
        frozen = self.freeze_projection(draft) if frozen_projection is _UNSET_PROJECTION else frozen_projection
        if frozen is not None:
            entries, projection_diagnostics = frozen.project_entries(entries)
            projection_identity = frozen.identity
            projection_metadata = frozen.metadata
        checks.append(
            WritePreflightCheck(
                "TERMINOLOGY_PROFILE_PROJECTION",
                not projection_diagnostics,
                (
                    "译名方案包含无法自动确认的位置；这些位置保留项目译文。"
                    if projection_diagnostics
                    else "本次写出使用的译名方案已固定。"
                ),
                warning=bool(projection_diagnostics),
            )
        )
        checks.append(
            WritePreflightCheck(
                "FORMAT_WRITE_CAPABILITY",
                adapter is not None
                and adapter.capabilities().write is not CapabilityLevel.UNAVAILABLE
                and adapter.capabilities().round_trip is not CapabilityLevel.UNAVAILABLE,
                "格式适配器必须同时支持写入与回读验证。",
            )
        )
        paths = write_artifact_paths(draft.source_snapshot, target, draft.options, format_id=draft.format_id)
        loose_conflicts = (
            conflicting_loose_outputs(draft.source_snapshot, target, draft.options)
            if draft.format_id is FormatId.PLUGIN_SSE
            else ()
        )
        if draft.format_id in {*SST_FORMATS, FormatId.BINARY_EET} and adapter is not None:
            validation = adapter.validate_write(
                WriteRequest(
                    target=SourceDescriptor(target),
                    format_id=draft.format_id,
                    entries=entries,
                    variant_revision=draft.variant_revision,
                    context=draft.context,
                    source_snapshot=draft.source_snapshot,
                    options=tuple({**dict(draft.options), "source_authority": "hydration-v2"}.items()),
                    stage_policy=self._stage_policy,
                )
            )
            checks.extend(WritePreflightCheck(item.code, False, item.message) for item in validation.diagnostics)
        if loose_conflicts:
            checks.append(
                WritePreflightCheck(
                    "BSA_LOOSE_OUTPUT_CONFLICT",
                    False,
                    "目标位置已有同名散装 STRINGS，会优先于 BSA 读取；请选择其他另存目录："
                    + "；".join(loose_conflicts),
                )
            )
        archives = {
            self._filesystem.canonicalize(path)
            for path, captured in localized_physical_inputs(draft.source_snapshot)
            if captured is None
        }
        if archives:
            checks.append(
                WritePreflightCheck(
                    "SOURCE_ARCHIVE_PROTECTED",
                    all(self._filesystem.canonicalize(path) not in archives for path in paths),
                    "输出不能覆盖来源依赖的 BSA 归档，请选择新的插件输出路径。",
                )
            )
        parent_ready = all(output_parent_available(self._filesystem.canonicalize(path)) for path in paths)
        checks.append(WritePreflightCheck("OUTPUT_WRITABLE", parent_ready, "输出目录无法创建或不可写。"))
        checks.append(
            WritePreflightCheck(
                "ATOMIC_REPLACE_AVAILABLE",
                parent_ready and all(self._filesystem.atomic_replace_supported(path) for path in paths),
                "输出位置不支持同卷原子替换。",
            )
        )
        fingerprints = tuple(
            (self._filesystem.canonicalize(path), self._filesystem.fingerprint(path)) for path in paths
        )
        mode = dict(draft.options).get(PLUGIN_DESTINATION_MODE)
        if draft.format_id is FormatId.PLUGIN_SSE and mode is not None:
            diagnostic = validate_plugin_destination(
                draft.source_snapshot, mode, draft.target_path, fingerprints, self._filesystem
            )
            if diagnostic is not None:
                checks.append(WritePreflightCheck(diagnostic.code, False, diagnostic.message))
        initial = fingerprints[0][1]
        any_existing = any(value.exists for _path, value in fingerprints)
        overwrite_ready = not any_existing or draft.conflict_policy is ConflictPolicy.EXPLICIT_OVERWRITE
        checks.append(
            WritePreflightCheck(
                "OVERWRITE_CONFIRMED",
                overwrite_ready,
                "目标已存在；必须显式选择覆盖策略。",
            )
        )
        backup_ready = not any_existing or draft.backup_policy is not BackupPolicy.NONE
        checks.append(
            WritePreflightCheck(
                "BACKUP_POLICY",
                backup_ready,
                "覆盖已有目标但未启用备份。",
                warning=not backup_ready,
            )
        )
        blocked = tuple(
            entry.identity.serialize()
            for entry in entries
            if self._stage_policy.evaluate(
                entry.stage,
                entry.translation,
                StageOperation.PUBLISH,
                original=entry.original,
            ).blocks_publish
        )
        checks.append(
            WritePreflightCheck(
                "LOCKED_HIDDEN_POLICY",
                not blocked,
                "存在被阶段策略禁止发布的锁定/隐藏条目。",
            )
        )
        snapshot_content = draft.source_snapshot.content
        snapshot_valid = source_output_compatible(draft.source_snapshot.format_id, draft.format_id) and (
            snapshot_content is None or hashlib.sha256(snapshot_content).hexdigest() == draft.source_snapshot.sha256
        )
        if draft.format_id is FormatId.PLUGIN_SSE:
            snapshot_valid = snapshot_valid and snapshot_content is not None
        checks.append(
            WritePreflightCheck(
                "SOURCE_SNAPSHOT_BOUND",
                snapshot_valid,
                "来源快照与格式身份不一致。",
            )
        )
        return HydratedWritePreflight(
            draft,
            write_digest(draft, entries=entries, projection_identity=projection_identity),
            initial,
            tuple(checks),
            blocked,
            fingerprints,
            entries,
            projection_identity,
            projection_metadata,
        )
