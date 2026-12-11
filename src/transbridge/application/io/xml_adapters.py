# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""EET and xTranslator XML adapters sharing snapshot mapping and template writes."""

from __future__ import annotations

import codecs
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from transbridge.application.contracts import (
    Diagnostic,
    OperationCounts,
    OperationOutcome,
    OperationResult,
)
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry
from transbridge.parser.eet_parser import EET_XmlParser
from transbridge.parser.xt import XT_XmlParser

from .contracts import (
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
from .snapshot_adapter import SnapshotFormatAdapter
from .stage_policy import DEFAULT_STAGE_POLICY
from .xml_template import TranslationXmlTemplate, xt_locator


class EetXmlAdapter(SnapshotFormatAdapter):
    format_id = FormatId.XML_EET
    adapter_id = "transbridge.io.eet-xml"

    def probe(self, request: ProbeRequest) -> FormatProbe:
        return _xml_probe(request, self.format_id, "DocumentElement")

    def parse(self, request: ParseRequest) -> ParseResult:
        if cancellation_requested(request.cancellation):
            return self._cancelled_parse(request)
        try:
            content = request.source.local_path().read_bytes()
        except (OSError, ValueError) as exc:
            return self._failed_parse(request, Diagnostic("EET_PARSE_FAILED", f"EET XML cannot be read: {exc}"))
        return self.parse_bytes(request, content)

    def parse_bytes(self, request: ParseRequest, content: bytes) -> ParseResult:
        if cancellation_requested(request.cancellation):
            return self._cancelled_parse(request)
        try:
            root = ET.fromstring(content)
            if root.tag.rsplit("}", 1)[-1] != "DocumentElement":
                raise ValueError("unexpected EET root element")
            parser = EET_XmlParser.from_string(content)
        except (OSError, ValueError, ET.ParseError) as exc:
            return self._failed_parse(
                request,
                Diagnostic("EET_PARSE_FAILED", f"EET XML is invalid ({type(exc).__name__})."),
            )
        snapshot = _xml_snapshot(request, self.format_id, content)
        entries = [TranslationEntry.create_from_eet_entry(entry) for entry in parser.entries]
        return _map_xml_entries(self, request, snapshot, entries)

    def write(self, request: WriteRequest) -> OperationResult[tuple[str, ...]]:
        return _write_translation_xml(request, self.validate_write(request), "EET")


class XtXmlAdapter(SnapshotFormatAdapter):
    format_id = FormatId.XML_XT
    adapter_id = "transbridge.io.xt-xml"

    def probe(self, request: ProbeRequest) -> FormatProbe:
        return _xml_probe(request, self.format_id, "SSTXMLRessources")

    def parse(self, request: ParseRequest) -> ParseResult:
        if cancellation_requested(request.cancellation):
            return self._cancelled_parse(request)
        try:
            content = request.source.local_path().read_bytes()
            root = ET.fromstring(content)
            if root.tag.rsplit("}", 1)[-1] != "SSTXMLRessources":
                raise ValueError("unexpected XT root element")
            parser = XT_XmlParser.from_file(str(request.source.local_path()))
        except (OSError, ValueError, ET.ParseError) as exc:
            return self._failed_parse(
                request,
                Diagnostic("XT_PARSE_FAILED", f"XT XML is invalid ({type(exc).__name__})."),
            )
        snapshot = _xml_snapshot(request, self.format_id, content)
        entries = [
            TranslationEntry(
                xt_locator(entry.list_id, entry.edid, entry.rec, entry.index),
                xt_locator(entry.list_id, entry.edid, entry.rec, entry.index),
                entry.source,
                entry.dest,
                STAGE_TRANSLATED if entry.dest else 0,
                entry.rec,
            )
            for entry in parser.entries
        ]
        return _map_xml_entries(self, request, snapshot, entries)

    def write(self, request: WriteRequest) -> OperationResult[tuple[str, ...]]:
        return _write_translation_xml(request, self.validate_write(request), "XT")


def _map_xml_entries(
    adapter: SnapshotFormatAdapter,
    request: ParseRequest,
    snapshot: SourceSnapshot,
    entries: list[TranslationEntry],
) -> ParseResult:
    locator_groups: dict[str, list[int]] = defaultdict(list)
    for index, entry in enumerate(entries):
        locator_groups[entry.key].append(index)
    conflicted = {index for indices in locator_groups.values() if len(indices) > 1 for index in indices}
    diagnostics = tuple(
        Diagnostic(
            "SOURCE_LOCATOR_CONFLICT",
            "More than one source entry has the same write locator.",
            details=(
                ("record_index", index),
                ("locator", source_locator),
                ("conflicting_indices", tuple(indices)),
            ),
        )
        for source_locator, indices in locator_groups.items()
        if len(indices) > 1
        for index in indices
    )
    valid = [entry for index, entry in enumerate(entries) if index not in conflicted]
    namespace = request.source_namespace or SourceNamespace.from_locators(
        adapter.format_id.value,
        [entry.key for entry in entries],
    )
    mapped = tuple(
        replace(
            entry,
            entry_key=EntryKey(namespace, entry.key),
            metadata=(*entry.metadata, ("io.format", adapter.format_id.value), ("io.locator", entry.key)),
        )
        for entry in valid
    )
    snapshot = replace(snapshot, metadata=(*snapshot.metadata, ("source_namespace", namespace.value)))
    if not diagnostics:
        return ParseResult.completed(
            adapter.format_id,
            request.source,
            snapshot,
            mapped,
            adapter_id=adapter.adapter_id,
            adapter_version=adapter.adapter_version,
            capability=adapter.capabilities(),
        )
    if mapped:
        return ParseResult(
            OperationOutcome.PARTIAL,
            adapter.format_id,
            request.source,
            snapshot,
            mapped,
            diagnostics,
            ParseStats(parsed=len(mapped), failed=len(conflicted)),
            adapter.adapter_id,
            adapter.adapter_version,
            adapter.capabilities(),
        )
    return ParseResult(
        OperationOutcome.FAILED,
        adapter.format_id,
        request.source,
        diagnostics=diagnostics,
        stats=ParseStats(failed=max(len(conflicted), 1)),
        adapter_id=adapter.adapter_id,
        adapter_version=adapter.adapter_version,
        capability=adapter.capabilities(),
    )


def _xml_snapshot(
    request: ParseRequest,
    format_id: FormatId,
    content: bytes,
) -> SourceSnapshot:
    encoding, bom = _xml_encoding(content)
    return SourceSnapshot.from_bytes(
        request.source,
        format_id,
        content,
        encoding=encoding,
        bom=bom,
    )


def _xml_encoding(content: bytes) -> tuple[str, bytes]:
    signatures = (
        (b"\xef\xbb\xbf", "utf-8"),
        (b"\xff\xfe", "utf-16-le"),
        (b"\xfe\xff", "utf-16-be"),
    )
    for bom, encoding in signatures:
        if content.startswith(bom):
            return encoding, bom
    if content.startswith(b"<\x00?\x00"):
        return "utf-16-le", b""
    if content.startswith(b"\x00<\x00?"):
        return "utf-16-be", b""
    declaration = re.search(rb"<\?xml[^>]+encoding=[\"']([^\"']+)[\"']", content[:256], re.IGNORECASE)
    if declaration is None:
        return "utf-8", b""
    try:
        return codecs.lookup(declaration.group(1).decode("ascii")).name, b""
    except (LookupError, UnicodeDecodeError):
        return "utf-8", b""


def _xml_probe(request: ProbeRequest, format_id: FormatId, expected_root: str) -> FormatProbe:
    try:
        root = ET.fromstring(request.content)
    except ET.ParseError:
        return FormatProbe(ProbeStatus.UNSUPPORTED)
    actual = root.tag.rsplit("}", 1)[-1]
    if actual != expected_root:
        return FormatProbe(ProbeStatus.UNSUPPORTED)
    return FormatProbe(
        ProbeStatus.EXACT,
        (format_id,),
        (
            ProbeEvidence(
                format_id,
                ProbeEvidenceKind.ROOT_ELEMENT,
                actual,
                ProbeConfidence.EXACT,
            ),
        ),
    )


def _write_translation_xml(
    request: WriteRequest, validation: OperationResult, format_name: str
) -> OperationResult[tuple[str, ...]]:
    if validation.outcome is not OperationOutcome.COMPLETED:
        return validation
    snapshot = request.source_snapshot
    if snapshot is None or snapshot.content is None:
        return OperationResult.failed_diagnostics(
            Diagnostic("SOURCE_SNAPSHOT_REQUIRED", f"{format_name} writes require an in-memory source template."),
            run_id=request.context.run_id,
        )
    try:
        template = TranslationXmlTemplate(snapshot.content, request.format_id)
        diagnostics = template.apply(
            request.entries, snapshot.require_namespace(), request.stage_policy or DEFAULT_STAGE_POLICY
        )
        if diagnostics:
            return OperationResult.failed_diagnostics(*diagnostics, run_id=request.context.run_id)
        if cancellation_requested(request.cancellation):
            return OperationResult.cancelled(run_id=request.context.run_id)
        target = request.target.local_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        template.write_to(target, snapshot)
    except (OSError, ValueError, ET.ParseError) as exc:
        return OperationResult.failed_diagnostics(
            Diagnostic(f"{format_name}_WRITE_FAILED", f"{format_name} XML write failed ({type(exc).__name__})."),
            run_id=request.context.run_id,
        )
    return _completed_write(target, len(request.entries), request.context.run_id)


def _completed_write(target: Path, count: int, run_id: str | None) -> OperationResult[tuple[str, ...]]:
    artifact = str(target)
    return OperationResult.completed(
        (artifact,),
        counts=OperationCounts(succeeded=count),
        artifact_refs=(artifact,),
        run_id=run_id,
    )
