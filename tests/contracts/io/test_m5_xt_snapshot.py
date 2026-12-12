"""XT entries and their write template must come from the same source read."""

import codecs
from pathlib import Path
from types import SimpleNamespace

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import FormatId, ParseRequest, SourceDescriptor, XtXmlAdapter
from transbridge.parser.xt import XT_XmlParser
from transbridge.writer.xt_xml_writer import XTWriter

XT_FIXTURE = Path(__file__).with_name("fixtures") / "xt-small.xml"


def test_xt_entries_use_captured_bytes_when_source_is_replaced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "来源.xml"
    xml = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        '<SSTXMLRessources><Content><String List="1">'
        '<EDID>Greeting</EDID><REC id="2">INFO:NAM1</REC>'
        "<Source>Welcome!</Source><Dest>欢迎！</Dest>"
        "</String></Content></SSTXMLRessources>"
    )
    captured = codecs.BOM_UTF16_LE + xml.encode("utf-16-le")
    source.write_bytes(captured)
    replacement = XT_FIXTURE.read_bytes()
    read_bytes = Path.read_bytes
    reads = []

    def read_then_replace(path: Path) -> bytes:
        content = read_bytes(path)
        if path == source:
            reads.append(path)
            path.write_bytes(replacement)
        return content

    monkeypatch.setattr(Path, "read_bytes", read_then_replace)
    request = ParseRequest(SourceDescriptor(str(source)), RequestContext("xt-snapshot"), FormatId.XML_XT)
    result = XtXmlAdapter().parse(request)

    assert reads == [source]
    assert result.outcome is OperationOutcome.COMPLETED
    snapshot = result.source_snapshot
    assert snapshot is not None and snapshot.source == request.source
    assert snapshot.content == captured
    assert (snapshot.encoding, snapshot.bom) == ("utf-16-le", codecs.BOM_UTF16_LE)
    (entry,) = result.entries
    assert (entry.original, entry.translation) == ("Welcome!", "欢迎！")
    assert entry.identity.local_key == '["xt",1,"Greeting","INFO:NAM1",3]'


def test_xt_file_parser_keeps_tree_for_writer(tmp_path: Path):
    parser = XT_XmlParser.from_file(str(XT_FIXTURE))
    target = tmp_path / "roundtrip.xml"

    XTWriter(parser).write(target)
    reparsed = XT_XmlParser.from_file(str(target))

    assert reparsed.params == parser.params
    assert reparsed.entries == parser.entries


def test_xt_cancellation_precedes_source_read(tmp_path: Path):
    request = ParseRequest(
        SourceDescriptor(str(tmp_path / "absent.xml")),
        RequestContext("xt-snapshot"),
        FormatId.XML_XT,
        cancellation=SimpleNamespace(is_cancelled=True),
    )
    result = XtXmlAdapter().parse(request)

    assert result.outcome is OperationOutcome.CANCELLED
    assert result.diagnostics[0].code == "PARSE_CANCELLED"


@pytest.mark.parametrize(
    ("content", "error"),
    [(None, "FileNotFoundError"), (b"<DocumentElement/>", "ValueError"), (b"<SSTXMLRessources>", "ParseError")],
)
def test_xt_capture_failure_keeps_parse_diagnostic(tmp_path: Path, content: bytes | None, error: str):
    source = tmp_path / "source.xml"
    if content is not None:
        source.write_bytes(content)
    request = ParseRequest(SourceDescriptor(str(source)), RequestContext("xt-snapshot"), FormatId.XML_XT)

    result = XtXmlAdapter().parse(request)

    assert result.outcome is OperationOutcome.FAILED
    assert result.entries == () and result.source_snapshot is None
    assert result.diagnostics[0].code == "XT_PARSE_FAILED"
    assert result.diagnostics[0].message == f"XT XML is invalid ({error})."
