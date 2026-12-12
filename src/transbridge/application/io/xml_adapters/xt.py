# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import xml.etree.ElementTree as ET

from transbridge.application.contracts import Diagnostic, OperationResult
from transbridge.converter.translation_entry import STAGE_TRANSLATED, TranslationEntry
from transbridge.parser.xt import XT_XmlParser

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
from ..xml_template import xt_locator
from .translation_xml import map_xml_entries, write_translation_xml, xml_probe, xml_snapshot


class XtXmlAdapter(SnapshotFormatAdapter):
    format_id = FormatId.XML_XT
    adapter_id = "transbridge.io.xt-xml"

    def probe(self, request: ProbeRequest) -> FormatProbe:
        return xml_probe(request, self.format_id, "SSTXMLRessources")

    def parse(self, request: ParseRequest) -> ParseResult:
        if cancellation_requested(request.cancellation):
            return self._cancelled_parse(request)
        try:
            source_path = request.source.local_path()
            content = source_path.read_bytes()
            root = parse_xml_root(content)
            if root.tag.rsplit("}", 1)[-1] != "SSTXMLRessources":
                raise ValueError("unexpected XT root element")
            parser = XT_XmlParser.from_tree(ET.ElementTree(root), xml_path=source_path)
        except (OSError, ValueError, ET.ParseError) as exc:
            return self._failed_parse(
                request,
                Diagnostic("XT_PARSE_FAILED", f"XT XML is invalid ({type(exc).__name__})."),
            )
        snapshot = xml_snapshot(request, self.format_id, content)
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
        return map_xml_entries(self, request, snapshot, entries)

    def write(self, request: WriteRequest) -> OperationResult[tuple[str, ...]]:
        return write_translation_xml(request, self.validate_write(request), "XT")
