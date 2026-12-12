"""M1: staged XT and EET XML must reparse in the captured byte order."""

import codecs
from dataclasses import replace
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import EetXmlAdapter, ParseRequest, SourceDescriptor, WriteRequest, XtXmlAdapter
from transbridge.application.io.publish import (
    FormatAdapterRenderer,
    FormatRoundTripValidator,
    ImmediateCommitGuard,
    OsPublishFilesystem,
    PublishCoordinator,
    PublishTarget,
)

FIXTURES = Path(__file__).with_name("fixtures")
XML_HEADER = '<?xml version="1.0" encoding="{}"?>\n'


@pytest.mark.parametrize(
    ("adapter", "fixture", "translation_tag"),
    [(XtXmlAdapter(), "xt-small.xml", "Dest"), (EetXmlAdapter(), "eet-small.xml", "TRADUIT")],
    ids=["xt", "eet"],
)
@pytest.mark.parametrize(
    ("codec", "bom", "declaration", "preamble"),
    [
        ("utf-16-le", codecs.BOM_UTF16_LE, "UTF-16", XML_HEADER),
        ("utf-16-be", codecs.BOM_UTF16_BE, "UTF-16", XML_HEADER),
        ("utf-16-le", b"", "UTF-16LE", XML_HEADER),
        ("utf-16-be", b"", "UTF-16BE", XML_HEADER),
        ("utf-16-le", b"", "UTF-16LE", ""),
        ("utf-16-be", b"", "UTF-16BE", ""),
        ("utf-16-le", b"", "UTF-16LE", "\r\n  "),
        ("utf-16-be", b"", "UTF-16BE", "\t "),
        ("utf-8", codecs.BOM_UTF8, "UTF-8", XML_HEADER),
        ("utf-8", b"", "UTF-8", XML_HEADER),
        ("utf-8", b"", "UTF-8", ""),
        ("cp1252", b"", "cp1252", XML_HEADER),
    ],
)
@pytest.mark.parametrize("edited", [False, True], ids=["unchanged", "edited"])
def test_xml_publication_preserves_encoding_and_text(
    tmp_path, adapter, fixture, translation_tag, codec, bom, declaration, preamble, edited
):
    source = tmp_path / fixture
    root = ET.parse(FIXTURES / fixture).getroot()
    root.find(f".//{translation_tag}").text = "Café"
    status = root.find(".//STATUS")
    if status is not None:
        status.text = "99"
    source.write_bytes(bom + (preamble.format(declaration) + ET.tostring(root, encoding="unicode")).encode(codec))
    context = RequestContext("test", run_id="m1")
    parsed = adapter.parse(ParseRequest(SourceDescriptor(str(source)), context, adapter.format_id))
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert (parsed.source_snapshot.encoding, parsed.source_snapshot.bom) == (codec, bom)
    assert parsed.entries[0].translation == "Café"
    entry = replace(parsed.entries[0], translation="旅人 & 🌙") if edited else parsed.entries[0]
    target = tmp_path / "output.xml"
    request = WriteRequest(
        SourceDescriptor(str(target)), adapter.format_id, (entry,), 1, context, source_snapshot=parsed.source_snapshot
    )
    filesystem = OsPublishFilesystem()

    result = PublishCoordinator(filesystem).publish(
        request,
        PublishTarget(str(target)),
        renderer=FormatAdapterRenderer(adapter),
        validator=FormatRoundTripValidator(adapter, filesystem),
        commit_guard=ImmediateCommitGuard(context.run_id),
    )

    assert result.outcome is OperationOutcome.COMPLETED, (result.code, result.message)
    assert result.validation.fidelity_valid
    output = target.read_bytes()
    assert output.startswith(bom + "<?xml".encode(codec))
    header = output.removeprefix(bom).decode(codec).partition("?>")[0]
    assert f"encoding='{declaration.lower()}'" in header.lower().replace('"', "'")
    reparsed = adapter.parse(ParseRequest(SourceDescriptor(str(target)), context, adapter.format_id))
    assert reparsed.outcome is OperationOutcome.COMPLETED, reparsed.diagnostics
    assert (reparsed.source_snapshot.encoding, reparsed.source_snapshot.bom) == (codec, bom)
    assert reparsed.entries[0].identity == entry.identity
    assert reparsed.entries[0].original == entry.original
    assert reparsed.entries[0].translation == entry.translation
