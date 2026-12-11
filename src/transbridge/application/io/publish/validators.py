# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Format renderer facade and parse-write-reparse fidelity validator."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from typing import Protocol

from transbridge.application.contracts import OperationOutcome, OperationResult
from transbridge.application.io.contracts import (
    FormatId,
    FormatProbe,
    ParseRequest,
    ProbeRequest,
    ProbeStatus,
    SourceDescriptor,
    WriteRequest,
)
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.io.plugin_destination import PLUGIN_DESTINATION_MODE
from transbridge.application.io.ports import FormatAdapter
from transbridge.application.io.source_preservation import source_entry_texts
from transbridge.application.io.sse_plugin_adapter import SsePluginAdapter
from transbridge.application.io.sst_adapter import SstAdapter
from transbridge.application.io.stage_policy import DEFAULT_STAGE_POLICY, StageOperation
from transbridge.application.io.strings_adapter import strings_write_plan
from transbridge.config.text_encoding import STRICT_READ_POLICY

from .filesystem import PublishFilesystemPort
from .models import ValidationReport
from .plugin_fidelity import validate_plugin_fidelity

_STRINGS_FORMATS = {FormatId.STRINGS, FormatId.DLSTRINGS, FormatId.ILSTRINGS}


class ArtifactRenderer(Protocol):
    def render(self, request: WriteRequest, staging_path: str) -> OperationResult[tuple[str, ...]]: ...


class ArtifactValidator(Protocol):
    def validate(self, request: WriteRequest, staging_path: str) -> ValidationReport: ...


class FormatAdapterRenderer:
    def __init__(self, adapter: FormatAdapter) -> None:
        self._adapter = adapter

    def render(self, request: WriteRequest, staging_path: str) -> OperationResult[tuple[str, ...]]:
        if isinstance(self._adapter, SstAdapter):
            return self._adapter.write(request, staging_path=staging_path)
        staged_request = replace(
            request,
            target=SourceDescriptor(
                staging_path, display_name=request.target.display_name or Path(request.target.uri).name
            ),
        )
        copy_plugin = dict(request.options).get(PLUGIN_DESTINATION_MODE) == "directory"
        if copy_plugin and isinstance(self._adapter, SsePluginAdapter):
            return self._adapter.write(staged_request, copy_source=True)
        return self._adapter.write(staged_request)


class FormatRoundTripValidator:
    """Validate structure, reparse, and critical entry content through one adapter."""

    def __init__(self, adapter: FormatAdapter, filesystem: PublishFilesystemPort) -> None:
        self._adapter = adapter
        self._filesystem = filesystem

    def validate(self, request: WriteRequest, staging_path: str) -> ValidationReport:
        try:
            content = self._filesystem.read_bytes(staging_path)
            probe = self._adapter.probe(
                ProbeRequest(
                    SourceDescriptor(staging_path, display_name=request.target.display_name),
                    content,
                    request.format_id,
                )
            )
        except (OSError, TypeError, ValueError) as exc:
            return _invalid(request, "STRUCTURE_VALIDATION_FAILED", type(exc).__name__)
        structure_valid = _probe_accepts(probe, request)
        if not structure_valid:
            return ValidationReport(
                False,
                request.format_id,
                False,
                False,
                False,
                0,
                code="FORMAT_PROBE_REJECTED",
                message="staged artifact does not match the requested format",
            )

        if request.format_id is FormatId.PLUGIN_SSE:
            return validate_plugin_fidelity(request, staging_path)
        if request.format_id is FormatId.BINARY_EET:
            from .eet_fidelity import validate_eet_fidelity

            return validate_eet_fidelity(request, content, self._adapter)
        if request.format_id in {FormatId.SST_SSU8, FormatId.SST_SSU9}:
            from .sst_fidelity import validate_sst_fidelity

            return validate_sst_fidelity(request, content, self._adapter)

        namespace = _entry_namespace(request.entries)
        parsed = self._adapter.parse(
            ParseRequest(
                SourceDescriptor(staging_path, display_name=request.target.display_name),
                request.context,
                request.format_id,
                namespace,
                options=tuple(
                    {
                        **dict(request.options),
                        "input_encoding": dict(request.options).get("output_encoding", "utf-8"),
                        "text_read_policy": STRICT_READ_POLICY,
                    }.items()
                ),
                cancellation=request.cancellation,
            )
        )
        if parsed.outcome is not OperationOutcome.COMPLETED:
            return ValidationReport(
                False,
                request.format_id,
                True,
                False,
                False,
                0,
                code="REPARSE_FAILED",
                message="staged artifact could not be reparsed completely",
            )
        try:
            if request.format_id in _STRINGS_FORMATS:
                expected = tuple((record.string_id, text) for record, text, _stage in strings_write_plan(request))
                actual = tuple((entry.string_id, entry.original) for entry in parsed.entries)
            else:
                expected = _expected_summary(request)
                actual = _parsed_summary(parsed.entries, frozenset(item[0] for item in expected))
        except (TypeError, ValueError) as exc:
            return _invalid(request, "FIDELITY_SUMMARY_FAILED", type(exc).__name__, structure=True, reparse=True)
        valid = expected == actual
        summary_hash = _summary_hash(actual)
        return ValidationReport(
            valid,
            request.format_id,
            True,
            True,
            valid,
            len(parsed.entries),
            summary_hash,
            "VALID" if valid else "FIDELITY_MISMATCH",
            "artifact round-trip fidelity passed" if valid else "reparsed entries differ from the write request",
        )


def _probe_accepts(probe: FormatProbe, request: WriteRequest) -> bool:
    return probe.status is ProbeStatus.EXACT and probe.candidates == (request.format_id,)


def _entry_namespace(entries: tuple[object, ...]) -> SourceNamespace | None:
    namespaces = {
        entry_key.namespace
        for entry in entries
        if isinstance((entry_key := getattr(entry, "entry_key", None)), EntryKey)
    }
    return next(iter(namespaces)) if len(namespaces) == 1 else None


def _entry_key(entry: object) -> EntryKey:
    entry_key = getattr(entry, "entry_key", None)
    if not isinstance(entry_key, EntryKey):
        raise TypeError("fidelity entries require a canonical EntryKey")
    return entry_key


def _expected_summary(request: WriteRequest) -> tuple[tuple[str, str, str], ...]:
    policy = request.stage_policy or DEFAULT_STAGE_POLICY
    values: list[tuple[str, str, str]] = []
    preserved: dict[str, tuple[str, str]] | None = None
    for entry in request.entries:
        identity = _entry_key(entry)
        decision = policy.evaluate(
            getattr(entry, "stage", None),
            getattr(entry, "translation", ""),
            StageOperation.PUBLISH,
            original=getattr(entry, "original", ""),
        )
        if decision.publish_text is None:
            raise ValueError("blocking stage reached fidelity validation")
        preserved_fields = None
        if decision.preserve_source and request.format_id in {FormatId.XML_EET, FormatId.XML_XT}:
            if preserved is None:
                preserved = source_entry_texts(request)
            if identity.local_key not in preserved:
                raise ValueError("protected entry has no unique source record")
            preserved_fields = preserved[identity.local_key]
        # Bilingual exchange formats persist draft and empty translations.
        values.append((
            identity.serialize(),
            preserved_fields[0] if preserved_fields is not None else str(getattr(entry, "original", "")),
            preserved_fields[1] if preserved_fields is not None else str(getattr(entry, "translation", "")),
        ))
    return tuple(sorted(values))


def _parsed_summary(
    entries: tuple[object, ...],
    expected_keys: frozenset[str],
) -> tuple[tuple[str, str, str], ...]:
    values: list[tuple[str, str, str]] = []
    for entry in entries:
        identity = _entry_key(entry)
        serialized = identity.serialize()
        if serialized in expected_keys:
            values.append((
                serialized,
                str(getattr(entry, "original", "")),
                str(getattr(entry, "translation", "")),
            ))
    return tuple(sorted(values))


def _summary_hash(summary: tuple[tuple, ...]) -> str:
    payload = json.dumps(summary, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _invalid(
    request: WriteRequest,
    code: str,
    detail: str,
    *,
    structure: bool = False,
    reparse: bool = False,
) -> ValidationReport:
    return ValidationReport(
        False,
        request.format_id,
        structure,
        reparse,
        False,
        0,
        code=code,
        message=f"artifact validation failed ({detail})",
    )
