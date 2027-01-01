# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Explicit JSON exports from immutable sources, separate from native writeback."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)
from transbridge.converter.dsd_metadata import DSD_NATIVE_FIELDS, dsd_has_replacement

from .contracts import FormatId, SourceDescriptor, WriteRequest
from .dsd_projection import restore_json_dsd_locators, restore_plugin_dsd_locators
from .export_log import export_event, observe_checks, run_export
from .native_write import plugin_filename
from .operation_write import HydratedWriteDraft, WritePreflightCheck, operation_result, translation_entries
from .operation_write.batch_status import batch_status
from .operation_write.publication_result import export_scope
from .paratranz import ParatranzJsonAdapter
from .publish import ConflictPolicy, FileFingerprint, OsPublishFilesystem, PublishCoordinator, PublishTarget
from .publish.models import PublishResult, ValidationReport
from .publish.target_directory import output_parent_available
from .publish.validators import FormatAdapterRenderer, FormatRoundTripValidator

JSON_EXPORT_FORMATS = frozenset({FormatId.JSON_DSD, FormatId.JSON_PARATRANZ})
JSON_EXPORT_LABELS = (("json.paratranz", "ParaTranz JSON (.json)"), ("json.dsd", "DSD JSON (.json)"))


@dataclass(frozen=True, slots=True)
class JsonExportDraft:
    sources: tuple[HydratedWriteDraft, ...]
    format_id: FormatId
    output_directory: str = ""
    is_batch: bool = False

    def __post_init__(self):
        if self.format_id not in JSON_EXPORT_FORMATS or not self.sources:
            raise ValueError("JSON export needs sources and an explicit JSON format")


@dataclass(frozen=True, slots=True)
class JsonExportPreflight:
    draft: JsonExportDraft
    checks: tuple[WritePreflightCheck, ...]
    requests: tuple[WriteRequest, ...]
    fingerprints: tuple[FileFingerprint, ...]
    dsd_payloads: tuple[bytes, ...]
    target_paths: tuple[str, ...] = ()
    source_checks: tuple[tuple[WritePreflightCheck, ...], ...] = ()

    @property
    def ready(self):
        return all(check.passed or check.warning for check in self.checks)


@observe_checks
def preflight_json_export(draft: JsonExportDraft, projection_service) -> JsonExportPreflight:
    """Capture projections and destinations once; publish guards recheck at commit."""
    fs = OsPublishFilesystem()
    checks, requests, fingerprints, payloads = [], [], [], []
    targets = set()
    target_paths = []
    frozen = projection_service.freeze_projection(draft.sources[0])
    frozen_sources = []
    source_checks = []
    for index, source in enumerate(draft.sources):
        first_check = len(checks)
        projection = source.entry_projection if source.entry_projection is not None else frozen
        frozen_sources.append(replace(source, entry_projection=projection) if projection is not None else source)
        target = source.target_path
        valid_target = bool(target.strip()) and Path(target).suffix.lower() == ".json"
        canonical = fs.canonicalize(target) if target.strip() else ""
        checks.append(WritePreflightCheck(f"JSON_PATH_{index}", valid_target, "请选择 .json 输出文件。"))
        checks.append(
            WritePreflightCheck(
                f"JSON_COLLISION_{index}", os.path.normcase(canonical) not in targets, "多个来源的 JSON 输出重名。"
            )
        )
        targets.add(os.path.normcase(canonical))
        target_paths.append(canonical)
        fingerprint = fs.fingerprint(target) if valid_target else FileFingerprint.missing()
        fingerprints.append(fingerprint)
        checks.append(
            WritePreflightCheck(
                f"OVERWRITE_CONFIRMED_{index}",
                not fingerprint.exists or source.conflict_policy is ConflictPolicy.EXPLICIT_OVERWRITE,
                f"目标已存在：{target}",
            )
        )
        checks.append(
            WritePreflightCheck(
                f"JSON_DIRECTORY_{index}",
                valid_target and output_parent_available(canonical) and fs.atomic_replace_supported(target),
                "输出目录不可写或不支持原子替换。",
            )
        )
        entries = translation_entries(source.entries)
        if projection is not None:
            entries, diagnostics = projection.project_entries(entries)
            checks.extend(WritePreflightCheck(item.code, False, item.message, warning=True) for item in diagnostics)
        request = WriteRequest(
            SourceDescriptor(target or "unselected.json"),
            draft.format_id,
            entries,
            source.variant_revision,
            source.context,
            source_snapshot=source.source_snapshot,
            options=(("context_source_order", True),) if draft.format_id is FormatId.JSON_PARATRANZ else (),
        )
        requests.append(request)
        payload = b""
        if draft.format_id is FormatId.JSON_PARATRANZ:
            validation = ParatranzJsonAdapter().validate_write(request)
            checks.extend(WritePreflightCheck(item.code, False, item.message) for item in validation.diagnostics)
        else:
            try:
                payload = _dsd_payload(source, entries)
                if (
                    source.source_snapshot.format_id is FormatId.JSON_DSD
                    and source.source_snapshot.content is None
                    and any(entry.stage != -1 and DSD_NATIVE_FIELDS not in dict(entry.metadata) for entry in entries)
                ):
                    checks.append(
                        WritePreflightCheck(
                            "DSD_LEGACY_SOURCE_FIELDS",
                            False,
                            "旧工程未完整保存 DSD 来源信息。若含生效条件或显式空替换，请重新打开原 JSON 后导出。",
                            warning=True,
                        )
                    )
            except (OSError, ValueError, TypeError, KeyError) as exc:
                checks.append(WritePreflightCheck("DSD_LOCATOR_REQUIRED", False, str(exc)))
        payloads.append(payload)
        source_checks.append(tuple(checks[first_check:]))
    return JsonExportPreflight(
        replace(draft, sources=tuple(frozen_sources)),
        tuple(checks),
        tuple(requests),
        tuple(fingerprints),
        tuple(payloads),
        tuple(target_paths),
        tuple(source_checks),
    )


def _dsd_payload(source, entries):
    """DSD needs plugin-qualified locators; never invent them from an EET filename."""
    if source.source_snapshot.format_id not in {FormatId.PLUGIN_SSE, FormatId.JSON_DSD}:
        raise ValueError("该来源没有 DSD 所需的插件归属信息；请从原插件导出 DSD JSON。")
    entries = tuple(entry for entry in entries if entry.stage != -1)
    if source.source_snapshot.format_id is FormatId.PLUGIN_SSE:
        entries = restore_plugin_dsd_locators(entries, source.source_snapshot)
    elif source.source_snapshot.format_id is FormatId.JSON_DSD:
        entries = restore_json_dsd_locators(entries, source.source_snapshot)
    result = []
    for entry in entries:
        if not dsd_has_replacement(entry):
            continue
        if not entry.form_id_with_plugin or not entry.dsd_type:
            raise ValueError("该来源缺少 DSD 所需的插件名、FormID 或字段信息；请从原插件导出 DSD JSON。")
        if entry.dsd_type == "GMST DATA" and not entry.editor_id:
            raise ValueError("GMST DATA 缺少 EditorID，无法导出 DSD JSON。")
        if entry.stage not in {-1, 0, 1, 2, 3, 5, 9}:
            raise ValueError("条目翻译阶段无效，无法导出 DSD JSON。")
        result.append(entry.to_dsd_dict())
    return json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


class _DsdArtifact:
    def __init__(self, payload: bytes):
        self.payload = payload

    def render(self, request, staging_path):
        Path(staging_path).write_bytes(self.payload)
        return OperationResult.completed((staging_path,), run_id=request.context.run_id)

    def validate(self, request, staging_path):
        data = Path(staging_path).read_bytes()
        records = json.loads(data)
        valid = data == self.payload and isinstance(records, list)
        return ValidationReport(
            valid,
            FormatId.JSON_DSD,
            True,
            True,
            valid,
            len(records),
            hashlib.sha256(data).hexdigest(),
            "VALID" if valid else "DSD_FIDELITY_MISMATCH",
            "DSD JSON 完整内容回读验证",
        )


def _dsd_receipt(source: HydratedWriteDraft, request: WriteRequest, result: PublishResult) -> dict[str, object]:
    """Keep the original plugin and committed bytes independent of the JSON filename."""
    manifest = result.manifest
    if result.outcome is not OperationOutcome.COMPLETED or not manifest or manifest.format_id is not FormatId.JSON_DSD:
        return {}
    snapshot = source.source_snapshot
    projection = dict(source.entry_projection.metadata) if source.entry_projection is not None else {}
    return {
        "dsd": {
            "plugin_name": plugin_filename(snapshot) if snapshot.format_id is FormatId.PLUGIN_SSE else "",
            "artifact_sha256": manifest.artifact_sha256,
            **export_scope(source, projection, request.entries),
        }
    }


class JsonExportWorkload:
    supports_cancel = True

    def __init__(self, checked: JsonExportPreflight):
        if not checked.ready:
            raise ValueError("JSON export is blocked")
        self.checked = checked

    def __call__(self, run_context):
        return run_export(run_context, (self.checked,), self._execute)

    def _execute(self, run_context):
        fs = OsPublishFilesystem()
        outcomes, artifacts, diagnostics, backups = [], [], [], []
        succeeded = failed = cancelled = 0
        for index, request in enumerate(self.checked.requests):
            source = self.checked.draft.sources[index]
            current = replace(
                request,
                context=replace(request.context, run_id=run_context.ref.run_id),
                cancellation=run_context.cancellation,
            )
            adapter = ParatranzJsonAdapter()
            dsd = _DsdArtifact(self.checked.dsd_payloads[index])
            if getattr(run_context.cancellation, "is_cancelled", False):
                result = PublishResult(
                    OperationOutcome.CANCELLED, "PUBLISH_CANCELLED", "导出已取消。", source.target_path
                )
            elif self.checked.target_paths and fs.canonicalize(source.target_path) != self.checked.target_paths[index]:
                result = PublishResult(
                    OperationOutcome.FAILED, "TARGET_PATH_CHANGED", "输出位置已变化。", source.target_path
                )
            else:
                result = PublishCoordinator(fs).publish(
                    current,
                    PublishTarget(
                        source.target_path,
                        source.conflict_policy,
                        source.backup_policy,
                        self.checked.fingerprints[index],
                    ),
                    renderer=dsd if request.format_id is FormatId.JSON_DSD else FormatAdapterRenderer(adapter),
                    validator=dsd if request.format_id is FormatId.JSON_DSD else FormatRoundTripValidator(adapter, fs),
                    commit_guard=run_context.publish_commit_guard(),
                )
            converted = operation_result(result, run_context.ref.run_id)
            receipt = _dsd_receipt(source, request, result)
            if not self.checked.draft.is_batch:
                if receipt:
                    value = converted.value
                    member = {**value["outcomes"][0], **receipt}
                    return replace(converted, value={**value, "outcomes": (member,)})
                return converted
            artifacts.extend(converted.artifact_refs)
            diagnostics.extend(converted.diagnostics)
            succeeded += int(result.published)
            failed += int(result.outcome in {OperationOutcome.FAILED, OperationOutcome.PARTIAL})
            cancelled += int(result.outcome is OperationOutcome.CANCELLED)
            if result.backup_path:
                backups.append(result.backup_path)
            status, retryable = batch_status(converted, ((source.target_path, self.checked.fingerprints[index]),))
            export_event("member", target=source.target_path, status=status, code=result.code, retryable=retryable)
            outcomes.append({
                "object_ref": source.target_path,
                "label": Path(source.target_path).name,
                "status": status,
                "code": result.code,
                "retryable": retryable,
                **receipt,
            })
        counts = OperationCounts(succeeded=succeeded, failed=failed, cancelled=cancelled)
        outcome = (
            OperationOutcome.COMPLETED
            if not failed and not cancelled
            else (
                OperationOutcome.PARTIAL
                if succeeded
                else OperationOutcome.FAILED
                if failed
                else OperationOutcome.CANCELLED
            )
        )
        if outcome in {OperationOutcome.FAILED, OperationOutcome.PARTIAL} and not any(
            item.severity is DiagnosticSeverity.ERROR for item in diagnostics
        ):
            diagnostics.append(Diagnostic("JSON_EXPORT_FAILED", "部分 JSON 文件未导出。"))
        if not succeeded:
            diagnostics.append(
                Diagnostic(
                    "WRITE_BATCH_RESULTS",
                    "本次没有导出 JSON 文件。",
                    severity=DiagnosticSeverity.ERROR if failed else DiagnosticSeverity.WARNING,
                    details=(("outcomes", tuple(outcomes)),),
                )
            )
        return OperationResult(
            outcome,
            {"outcomes": tuple(outcomes), "is_batch": True, "backup_paths": tuple(backups)} if succeeded else None,
            tuple(diagnostics),
            counts,
            artifact_refs=tuple(artifacts),
            run_id=run_context.ref.run_id,
        )
