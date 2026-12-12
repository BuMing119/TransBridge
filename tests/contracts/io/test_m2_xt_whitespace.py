"""XT text whitespace survives parsing, import and publication."""

import codecs
from dataclasses import replace
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import FormatId, ParseRequest, SourceDescriptor, WriteRequest, XtXmlAdapter
from transbridge.application.io.legacy_migration import prepare_legacy_migration
from transbridge.application.io.publish import (
    FormatAdapterRenderer,
    FormatRoundTripValidator,
    ImmediateCommitGuard,
    OsPublishFilesystem,
    PublishCoordinator,
    PublishTarget,
)
from transbridge.application.io.translation_import import prepare_translation_import
from transbridge.application.projects.translation_templates import extract_xml_records, rebuild_xml
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.xt import XT_Entry, XT_XmlParser
from transbridge.writer.xt_xml_writer import XTWriter

ORIGINAL = " \tHello, traveler.  \n"
TRANSLATION = "\n\u3000你好，旅行者。\t "
FIELDS = f"<Source>{ORIGINAL}</Source><Dest>{TRANSLATION}</Dest>"


def _write_xt(path: Path, fields: str = FIELDS) -> None:
    path.write_text(
        "<SSTXMLRessources><Params><Addon> Test.esp </Addon></Params>"
        '<Content><String List=" 1 "><EDID> Greeting </EDID><REC id=" 2 "> NPC_:FULL </REC>'
        f"{fields}</String></Content></SSTXMLRessources>",
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("fields", "original", "translation"),
    [
        (FIELDS, ORIGINAL, TRANSLATION),
        ("<Source>  </Source><Dest>\t\n</Dest>", "  ", "\t\n"),
        ("<Source/><Dest/>", "", ""),
        ("", "", ""),
    ],
    ids=["padded", "whitespace-only", "empty", "missing"],
)
def test_xt_file_and_stream_trim_only_identifiers(tmp_path, fields, original, translation):
    source = tmp_path / "source.xml"
    _write_xt(source, fields)
    expected = XT_Entry(1, "Greeting", "NPC_:FULL", original, translation, index=3)

    parser = XT_XmlParser.from_file(str(source))

    assert parser.params == {"Addon": "Test.esp"}
    assert parser.get_by_edid("Greeting") == [expected]
    assert list(XT_XmlParser._iter_entries(str(source))) == [expected]


def test_xt_import_matches_untrimmed_original_and_keeps_translation(tmp_path):
    source = tmp_path / "source.xml"
    donor = tmp_path / "translated.xml"
    _write_xt(source, f"<Source>{ORIGINAL}</Source><Dest/>")
    _write_xt(donor)
    parsed = XtXmlAdapter().parse(ParseRequest(SourceDescriptor(str(source)), RequestContext("m2"), FormatId.XML_XT))
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    target = TranslationEntryCollection(parsed.entries)

    draft = prepare_translation_import(str(donor), target)

    assert draft.applied_count == 1
    (updated,) = draft.collection
    assert (updated.original, updated.translation) == (ORIGINAL, TRANSLATION)
    assert next(iter(target)).translation == ""


def test_xt_legacy_migration_preserves_translation_whitespace(tmp_path):
    source = tmp_path / "translated.xml"
    _write_xt(source)
    entry = TranslationEntry("Greeting:00000800|3~NPC_:FULL", "key", ORIGINAL, "", 0, "NPC_:FULL")

    draft = prepare_legacy_migration(TranslationEntryCollection([entry]), xt_path=str(source))

    assert draft.applied_count == 1
    assert next(iter(draft.collection)).translation == TRANSLATION


def _publish_xt(source: Path, target: Path, *, edit: str | None = None) -> None:
    adapter = XtXmlAdapter()
    context = RequestContext("test", run_id="m2")
    parsed = adapter.parse(ParseRequest(SourceDescriptor(str(source)), context, FormatId.XML_XT))
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    (entry,) = parsed.entries
    if edit is not None:
        entry = replace(entry, translation=edit)
    request = WriteRequest(
        SourceDescriptor(str(target)),
        FormatId.XML_XT,
        (entry,),
        0,
        context,
        source_snapshot=parsed.source_snapshot,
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


@pytest.mark.parametrize("translation", [TRANSLATION, "\t  \n"], ids=["padded", "whitespace-only"])
def test_xt_unedited_publication_preserves_both_texts(tmp_path, translation):
    source = tmp_path / "source.xml"
    target = tmp_path / "published.xml"
    _write_xt(source, f"<Source>{ORIGINAL}</Source><Dest>{translation}</Dest>")

    _publish_xt(source, target)

    output = ET.parse(target)
    assert output.findtext(".//Source") == ORIGINAL
    assert output.findtext(".//Dest") == translation


# These adjacent code points contain an unaligned UTF-16 CR byte pair in either byte order.
CR_XML = (
    '<SSTXMLRessources xmlns="urn:xt" xmlns:ext="urn:other"><Content><String List="1">'
    '<EDID>Greeting</EDID><REC id="2">NPC_:FULL</REC>'
    "<Source>&#13;\u0d05一\u0d05 &amp;#13; &lt;名&gt;&#13;&#10;</Source>"
    "<ext:Dest>Other&#13;field</ext:Dest><Dest>&#13;&#10;译文 &amp; 🌙&#13;</Dest>"
    "</String></Content></SSTXMLRessources>"
)
CR_ORIGINAL = "\r\u0d05一\u0d05 &#13; <名>\r\n"
CR_TRANSLATION = "\r\n译文 & 🌙\r"
CR_EDIT = " \r新译文\r\n&#13; <&> "


def _check_cr_text(content: bytes, translation: str) -> None:
    root = ET.fromstring(content)
    assert root.findtext(".//{urn:xt}Source") == CR_ORIGINAL
    assert root.findtext(".//{urn:xt}Dest") == translation
    assert root.findtext(".//{urn:other}Dest") == "Other\rfield"


@pytest.mark.parametrize(
    ("encoding", "bom"),
    [
        ("utf-8", b""),
        ("utf-16-le", codecs.BOM_UTF16_LE),
        ("utf-16-be", codecs.BOM_UTF16_BE),
        ("utf-16-le", b""),
        ("utf-16-be", b""),
    ],
)
@pytest.mark.parametrize("edit", [None, CR_EDIT], ids=["unchanged", "edited"])
def test_xt_publication_preserves_cr_references(tmp_path, encoding, bom, edit):
    source = tmp_path / "source.xml"
    target = tmp_path / "published.xml"
    source.write_bytes(bom + CR_XML.encode(encoding))

    _publish_xt(source, target, edit=edit)

    output = target.read_bytes()
    assert output.startswith(bom + "<?xml".encode(encoding))
    _check_cr_text(output, CR_TRANSLATION if edit is None else edit)


@pytest.mark.parametrize("edit", [None, CR_EDIT], ids=["unchanged", "edited"])
def test_legacy_xt_writer_preserves_cr_references(tmp_path, edit):
    source = tmp_path / "source.xml"
    target = tmp_path / "written.xml"
    source.write_bytes(CR_XML.encode("utf-16"))
    parser = XT_XmlParser.from_file(str(source))
    (record,) = parser.entries
    assert (record.source, record.dest) == (CR_ORIGINAL, CR_TRANSLATION)
    writer = XTWriter(parser)
    if edit is not None:
        entry = TranslationEntry("Greeting:00000800|3~NPC_:FULL", "key", record.source, edit, 1, record.rec)
        assert writer.apply_collection(TranslationEntryCollection([entry])) == 1

    writer.write(target)

    output = target.read_bytes()
    assert output.startswith(b"<?xml")
    _check_cr_text(output, CR_TRANSLATION if edit is None else edit)


@pytest.mark.parametrize("legacy", [False, True], ids=["new-records", "existing-records"])
@pytest.mark.parametrize(
    ("encoding", "bom", "declaration"),
    [("utf-16-be", codecs.BOM_UTF16_BE, "UTF-16"), ("cp1252", b"", "cp1252")],
)
def test_xt_project_template_preserves_cr_references(legacy, encoding, bom, declaration):
    xml = f'<?xml version="1.0" encoding="{declaration}"?>\n' + CR_XML
    header, records = extract_xml_records(bom + xml.encode(encoding, errors="xmlcharrefreplace"))
    if legacy:
        # Older project records stored the literal CR emitted by ElementTree.
        records = tuple((fragment.replace("&#13;", "\r"), tail) for fragment, tail in records)
    else:
        assert "\r" not in records[0][0]

    rebuilt = rebuild_xml(header, records, encoding, bom)

    assert rebuilt.startswith(bom + "<?xml".encode(encoding))
    _check_cr_text(rebuilt, CR_TRANSLATION)
