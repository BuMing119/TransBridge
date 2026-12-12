"""XML encoding failures follow the same probe and parse contracts as invalid XML."""

from pathlib import Path

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import (
    FormatId,
    ParseRequest,
    ProbeEvidenceKind,
    ProbeRequest,
    ProbeStatus,
    SourceDescriptor,
    TranslationIoUseCase,
    default_format_catalog,
)
from transbridge.application.io.migration_import import MigrationImportError
from transbridge.application.io.translation_import import prepare_translation_import
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

FIXTURES = Path(__file__).with_name("fixtures")


@pytest.fixture(
    params=[
        (FormatId.XML_XT, "xt-small.xml", "XT_PARSE_FAILED"),
        (FormatId.XML_EET, "eet-small.xml", "EET_PARSE_FAILED"),
    ],
    ids=["xt", "eet"],
)
def xml_case(request):
    format_id, filename, failure_code = request.param
    return format_id, FIXTURES / filename, failure_code


def test_supported_xml_encoding_keeps_root_evidence_and_snapshot(xml_case):
    format_id, path, _ = xml_case
    content = path.read_bytes()
    source = SourceDescriptor(str(path))
    catalog = default_format_catalog()

    probe = catalog.resolve(ProbeRequest(source, content))
    assert probe.status is ProbeStatus.EXACT
    assert probe.candidates == (format_id,)
    assert any(item.kind is ProbeEvidenceKind.ROOT_ELEMENT for item in probe.evidence)

    result = TranslationIoUseCase(catalog).parse(ParseRequest(source, RequestContext("xml"), format_id))
    assert result.outcome is OperationOutcome.COMPLETED
    assert result.stats.parsed == 1
    assert result.source_snapshot.encoding == "utf-8"
    assert result.source_snapshot.content == content


@pytest.mark.parametrize("encoding", [b"m4-unknown", b"GBK", b"1invalid"])
def test_unreadable_xml_declaration_provides_no_format_evidence(xml_case, encoding):
    format_id, path, _ = xml_case
    content = path.read_bytes().replace(b"utf-8", encoding, 1)
    request = ProbeRequest(SourceDescriptor("input.xml"), content)
    catalog = default_format_catalog()

    assert catalog.adapter(format_id).probe(request).status is ProbeStatus.UNSUPPORTED
    probe = catalog.resolve(request)
    assert probe.status is ProbeStatus.UNSUPPORTED
    assert probe.candidates == ()
    assert probe.diagnostics[0].code == "FORMAT_UNSUPPORTED"


@pytest.mark.parametrize(
    ("encoding", "reason"),
    [(b"m4-unknown", "UnknownXmlEncodingError"), (b"GBK", "ValueError"), (b"1invalid", "ParseError")],
)
def test_explicit_xml_hint_selects_parser_but_bad_declaration_fails(tmp_path: Path, xml_case, encoding, reason):
    format_id, path, failure_code = xml_case
    content = path.read_bytes().replace(b"utf-8", encoding, 1)
    source = SourceDescriptor(str(tmp_path / path.name))
    source.local_path().write_bytes(content)
    catalog = default_format_catalog()

    probe = catalog.resolve(ProbeRequest(source, content, format_id))
    assert probe.status is ProbeStatus.EXACT
    assert probe.candidates == (format_id,)
    assert not any(item.kind is ProbeEvidenceKind.ROOT_ELEMENT for item in probe.evidence)

    result = TranslationIoUseCase(catalog).parse(ParseRequest(source, RequestContext("xml"), format_id))
    assert result.outcome is OperationOutcome.FAILED
    assert result.diagnostics[0].code == failure_code
    assert reason in result.diagnostics[0].message
    assert result.stats.failed == 1
    assert result.entries == ()
    assert result.source_snapshot is None


def test_import_with_explicit_xml_hint_rejects_unknown_encoding(tmp_path: Path, xml_case):
    format_id, path, _ = xml_case
    source = tmp_path / path.name
    source.write_bytes(path.read_bytes().replace(b"utf-8", b"m4-unknown", 1))

    with pytest.raises(MigrationImportError) as error:
        prepare_translation_import(str(source), TranslationEntryCollection(), format_hint=format_id.value)

    assert error.value.code == "IMPORT_XML_INVALID"
    assert "编码" in error.value.message
