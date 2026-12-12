# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import xml.etree.ElementTree as ET

from transbridge.application.contracts import Diagnostic, OperationResult
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.parser.eet_parser import EET_XmlParser

from ..contracts import (
    FormatId,
    FormatProbe,
    ParseRequest,
    ParseResult,
    ProbeRequest,
    WriteRequest,
    cancellation_requested,
)
from ..snapshot_adapter import SnapshotFormatAdapter
from ..xml_parsing import parse_xml_root
from .translation_xml import map_xml_entries, write_translation_xml, xml_probe, xml_snapshot


class EetXmlAdapter(SnapshotFormatAdapter):
    format_id = FormatId.XML_EET
    adapter_id = "transbridge.io.eet-xml"

    def probe(self, request: ProbeRequest) -> FormatProbe:
        return xml_probe(request, self.format_id, "DocumentElement")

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
            root = parse_xml_root(content)
            if root.tag.rsplit("}", 1)[-1] != "DocumentElement":
                raise ValueError("unexpected EET root element")
            parser = EET_XmlParser.from_string(content)
        except (OSError, ValueError, ET.ParseError) as exc:
            return self._failed_parse(
                request,
                Diagnostic("EET_PARSE_FAILED", f"EET XML is invalid ({type(exc).__name__})."),
            )
        snapshot = xml_snapshot(request, self.format_id, content)
        entries = [TranslationEntry.create_from_eet_entry(entry) for entry in parser.entries]
        return map_xml_entries(self, request, snapshot, entries)

    def write(self, request: WriteRequest) -> OperationResult[tuple[str, ...]]:
        return write_translation_xml(request, self.validate_write(request), "EET")
