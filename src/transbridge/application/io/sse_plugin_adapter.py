# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""SSE plugin probing, localized source acquisition, and verified write dispatch."""

from __future__ import annotations

from dataclasses import replace
import logging

from transbridge.application.contracts import (
    Diagnostic,
    OperationOutcome,
    OperationResult,
)
from transbridge.config.text_encoding import DEFAULT_SOURCE_LANGUAGE, LEGACY_READ_POLICY
from transbridge.parser.plugin.dialogue_order_binary import DialogueOrderCancelled
from transbridge.parser.plugin.plugin_with_context import UnresolvedLocalizedStringsError
from transbridge.parser.plugin_parser import PluginParser

from .contracts import (
    CapabilityLevel,
    FormatCapability,
    FormatId,
    FormatProbe,
    ParseRequest,
    ParseResult,
    ParseStats,
    ProbeConfidence,
    ProbeEvidence,
    ProbeEvidenceKind,
    ProbeRequest,
    ProbeStatus,
    SourceSnapshot,
    WriteRequest,
    cancellation_requested,
)
from .identity import EntryKey, SourceNamespace
from .paratranz_classification import capture_plugin_classification_orders
from .plugin_dialogue_catalog import capture_dialogue_catalog_metadata
from .plugin_dialogue_order import capture_dialogue_order_metadata
from .plugin_localized_sources import LocalizedSnapshotCancelled, capture_localized_sources, validate_localized_snapshot
from .plugin_write import blocking_stage_diagnostics, write_plugin
from .snapshot_adapter import SnapshotFormatAdapter
from .stage_policy import DEFAULT_STAGE_POLICY
from .text_source_options import request_text_read_options, source_text_fallback_diagnostics, source_text_metadata

_logger = logging.getLogger(__name__)


class SsePluginAdapter(SnapshotFormatAdapter):
    format_id = FormatId.PLUGIN_SSE
    adapter_id = "transbridge.io.plugin-sse"

    def probe(self, request: ProbeRequest) -> FormatProbe:
        if request.content[:4] != b"TES4":
            return FormatProbe(ProbeStatus.UNSUPPORTED)
        return FormatProbe(
            ProbeStatus.EXACT,
            (self.format_id,),
            (
                ProbeEvidence(
                    self.format_id,
                    ProbeEvidenceKind.MAGIC,
                    "TES4",
                    ProbeConfidence.EXACT,
                ),
            ),
        )

    def parse(self, request: ParseRequest) -> ParseResult:
        if cancellation_requested(request.cancellation):
            return self._cancelled_parse(request)
        try:
            source_path = request.source.local_path()
            content = source_path.read_bytes()
            if content[:4] != b"TES4":
                raise ValueError("missing TES4 header")
            parser = PluginParser()
            options = dict(request.options)
            read_options = request_text_read_options(options)
            language = str(options.get("language", DEFAULT_SOURCE_LANGUAGE))
            discover_localized = bool(options.get("discover_sibling_strings", True))
            entries = parser.parse_plugin(
                source_path,
                captured_content=content,
                language=language,
                discover_sibling_strings=discover_localized,
                **read_options.as_options(),
            )
            if parser.get_plugin() is None:
                raise ValueError("plugin parser did not produce a source plugin")
        except UnresolvedLocalizedStringsError as exc:
            return self._failed_parse(request, Diagnostic("PLUGIN_LOCALIZED_INPUT_REQUIRED", str(exc)))
        except (OSError, ValueError) as exc:
            return self._failed_parse(
                request,
                Diagnostic("PLUGIN_PARSE_FAILED", f"SSE plugin is invalid ({type(exc).__name__}: {exc})."),
            )
        snapshot = SourceSnapshot.from_bytes(request.source, self.format_id, content)
        try:
            localized_sources = (
                capture_localized_sources(
                    source_path,
                    language,
                    request,
                    lookup=parser.get_strings_lookup(),
                    plugin_content=content,
                )
                if discover_localized
                else ()
            )
        except LocalizedSnapshotCancelled:
            return self._cancelled_parse(request)
        except (OSError, ValueError) as exc:
            _logger.exception("Unable to capture localized resources for %s", request.source.uri)
            return self._failed_parse(
                request,
                Diagnostic(
                    "PLUGIN_LOCALIZED_SNAPSHOT_FAILED",
                    f"Localized strings snapshot capture failed ({type(exc).__name__}: {exc}).",
                ),
            )
        try:
            dialogue_metadata = capture_dialogue_order_metadata(
                parser.get_plugin(), snapshot.sha256, cancellation=request.cancellation
            )
            catalog_metadata = capture_dialogue_catalog_metadata(
                parser.get_plugin(), snapshot.sha256, cancellation=request.cancellation
            )
        except DialogueOrderCancelled:
            return self._cancelled_parse(request)
        snapshot = replace(
            snapshot,
            encoding=None if read_options.text_read_policy == LEGACY_READ_POLICY else read_options.input_encoding,
            metadata=(
                *snapshot.metadata,
                ("localized_lookup_detected", parser.get_strings_lookup() is not None),
                ("localized_language", language),
                ("localized_sources", localized_sources),
                ("stage_policy_version", DEFAULT_STAGE_POLICY.version),
                dialogue_metadata,
                catalog_metadata,
                *source_text_metadata(read_options),
            ),
        )
        namespace = request.source_namespace or SourceNamespace.from_locators(
            self.format_id.value, [entry.key for entry in (*entries, *parser.empty_layout_slots)]
        )
        snapshot = replace(snapshot, metadata=(*snapshot.metadata, ("source_namespace", namespace.value)))
        try:
            classification_orders = capture_plugin_classification_orders(
                entries, parser.empty_layout_slots, snapshot, cancellation=request.cancellation
            )
        except DialogueOrderCancelled:
            return self._cancelled_parse(request)
        mapped = tuple(
            replace(
                entry,
                entry_key=EntryKey(namespace, entry.key, entry.identity.original),
                metadata=(
                    *entry.metadata,
                    ("io.format", self.format_id.value),
                    ("io.locator", entry.key),
                    *classification_orders.get(entry.identity, ()),
                ),
            )
            for entry in entries
        )
        if options.get("capture_sst_export_facts", False):
            from .plugin_sst_facts import capture_plugin_sst_facts
            from .sst_export import SstExportCancelled

            try:
                sst_metadata, mapped = capture_plugin_sst_facts(
                    parser.get_plugin(),
                    parser.get_strings_lookup(),
                    content,
                    source_path.name,
                    mapped,
                    request.cancellation,
                )
            except SstExportCancelled:
                return self._cancelled_parse(request)
            snapshot = replace(snapshot, metadata=(*snapshot.metadata, sst_metadata))
        return ParseResult(
            OperationOutcome.COMPLETED,
            self.format_id,
            request.source,
            snapshot,
            mapped,
            (*parser.conflict_diagnostics, *source_text_fallback_diagnostics(parser.fallback_count)),
            ParseStats(parsed=len(mapped), skipped=parser.conflict_skipped_count),
            self.adapter_id,
            self.adapter_version,
            self.capabilities(),
        )

    def validate_write(self, request: WriteRequest) -> OperationResult[None]:
        validation = super().validate_write(request)
        if validation.outcome is not OperationOutcome.COMPLETED:
            return validation
        if request.source_snapshot is not None and dict(request.options).get("source_authority") != "hydration-v2":
            diagnostic = validate_localized_snapshot(request.source_snapshot)
            if diagnostic is not None:
                return OperationResult.failed_diagnostics(diagnostic, run_id=request.context.run_id)
        diagnostics = blocking_stage_diagnostics(request.entries, request.stage_policy or DEFAULT_STAGE_POLICY)
        if diagnostics:
            return OperationResult.failed_diagnostics(*diagnostics, run_id=request.context.run_id)
        return validation

    def write(self, request: WriteRequest, *, copy_source: bool = False) -> OperationResult[tuple[str, ...]]:
        validation = self.validate_write(request)
        if validation.outcome is not OperationOutcome.COMPLETED:
            return validation
        return write_plugin(request, copy_source=copy_source)

    def capabilities(self) -> FormatCapability:
        capability = super().capabilities()
        return replace(capability, localized=CapabilityLevel.EXPERIMENTAL)
