# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import codecs
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from transbridge.application.contracts import Diagnostic, OperationCounts, OperationOutcome, OperationResult
from transbridge.converter.translation_entry import TranslationEntry

from ..contracts import (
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
from ..identity import EntryKey, SourceNamespace
from ..snapshot_adapter import SnapshotFormatAdapter
from ..stage_policy import DEFAULT_STAGE_POLICY
from ..xml_parsing import parse_xml_root
from ..xml_template import TranslationXmlTemplate


def map_xml_entries(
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


def xml_snapshot(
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
    # Without a declaration, XML can start with markup or XML whitespace.
    if re.match(rb"[< \t\r\n]\x00", content):
        return "utf-16-le", b""
    if re.match(rb"\x00[< \t\r\n]", content):
        return "utf-16-be", b""
    declaration = re.search(rb"<\?xml[^>]+encoding=[\"']([^\"']+)[\"']", content[:256], re.IGNORECASE)
    if declaration is None:
        return "utf-8", b""
    try:
        return codecs.lookup(declaration.group(1).decode("ascii")).name, b""
    except (LookupError, UnicodeDecodeError):
        return "utf-8", b""


def xml_probe(request: ProbeRequest, format_id: FormatId, expected_root: str) -> FormatProbe:
    try:
        root = parse_xml_root(request.content)
    except (ET.ParseError, ValueError):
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


def write_translation_xml(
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
