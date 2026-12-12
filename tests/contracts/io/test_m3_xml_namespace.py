"""XT and EET records and fields belong to the XML root's namespace."""

import codecs
from dataclasses import replace
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import (
    EetXmlAdapter,
    ParseRequest,
    ProbeRequest,
    ProbeStatus,
    SourceDescriptor,
    WriteRequest,
    XtXmlAdapter,
    default_format_catalog,
)
from transbridge.application.io.legacy_migration import prepare_legacy_migration
from transbridge.application.io.publish import (
    FormatAdapterRenderer,
    FormatRoundTripValidator,
    ImmediateCommitGuard,
    OsPublishFilesystem,
    PublishCoordinator,
    PublishTarget,
)
from transbridge.application.io.source_preservation import source_entry_texts
from transbridge.application.io.translation_import import prepare_translation_import
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.eet_parser import EET_XmlParser
from transbridge.parser.xt import XT_Entry, XT_XmlParser
from transbridge.writer.eet_xml_writer import EETWriter
from transbridge.writer.xt_xml_writer import XTWriter

NS = "https://example.org/translations/v1"
ORIGINAL = " \tHello, traveler.  \n"
TRANSLATION = "\n\u3000你好，旅行者。\t "
EDIT = " \t旅人 & 🌙\n"
KEY = "Greeting:00000800|3~NPC_:FULL"
ROOT = {"xt": "SSTXMLRessources", "eet": "DocumentElement"}
FIELD = {"xt": "Dest", "eet": "TRADUIT"}
pytestmark = pytest.mark.parametrize("kind", ["xt", "eet"])


def _xml(kind, *, writable=True):
    root = ROOT[kind]
    field = FIELD[kind]
    target = f"<{field}>{TRANSLATION}</{field}>" if writable else ""
    fields = (
        "<ext:EDID>Wrong</ext:EDID><EDID> Greeting </EDID>"
        f'<ext:{field}>foreign</ext:{field}><{field} xmlns="">unqualified</{field}>{target}'
    )
    if kind == "xt":
        body = (
            "<Params><Addon> Source.esp </Addon><ext:Addon>Other</ext:Addon></Params>"
            "<ext:Content><String/></ext:Content><Content><ext:String/><String xmlns=''/>"
            f'<String List=" 1 " ext:List="7">{fields}<ext:REC/><REC id=" 2 "> NPC_:FULL </REC>'
            f"<ext:Source>Other</ext:Source><Source>{ORIGINAL}</Source></String></Content>"
        )
    else:
        body = (
            f"<ext:ESP/><ESP xmlns=''/><ESP>{fields}<GRUP> NPC_ </GRUP><CHAMP>FULL</CHAMP>"
            "<ext:ID>0</ext:ID><ID>00000800</ID><INDEX>3</INDEX><ext:STATUS>8</ext:STATUS><STATUS>0</STATUS>"
            f"<ext:ORIGINAL>Other</ext:ORIGINAL><ORIGINAL>{ORIGINAL}</ORIGINAL></ESP>"
        )
    return f'<{root} xmlns="{NS}" xmlns:ext="urn:other">{body}</{root}>'


def _assert_only_translation_changed(kind, source, output):
    expected = ET.parse(source)
    expected.find(f".//{{{NS}}}{FIELD[kind]}").text = EDIT
    if kind == "eet":
        expected.find(f".//{{{NS}}}STATUS").text = "99"

    def elements(tree):
        return [(node.tag, node.attrib, node.text, node.tail) for node in tree.iter()]

    assert elements(ET.parse(output)) == elements(expected)


def test_adding_only_a_default_namespace_preserves_fixture_entries(tmp_path, kind):
    fixture = Path(__file__).with_name("fixtures") / f"{kind}-small.xml"
    source = tmp_path / fixture.name
    root = ROOT[kind]
    xml = fixture.read_text(encoding="utf-8").replace(f"<{root}>", f'<{root} xmlns="{NS}">', 1)
    source.write_text(xml, encoding="utf-8")
    adapter = XtXmlAdapter() if kind == "xt" else EetXmlAdapter()
    context = RequestContext("m3")
    baseline = adapter.parse(ParseRequest(SourceDescriptor(str(fixture)), context, adapter.format_id))
    parsed = adapter.parse(ParseRequest(SourceDescriptor(str(source)), context, adapter.format_id))
    assert parsed.outcome is OperationOutcome.COMPLETED
    assert parsed.stats.parsed == 1
    assert parsed.entries == baseline.entries


@pytest.mark.parametrize(
    ("codec", "bom"),
    [("utf-8", b""), ("utf-16-le", codecs.BOM_UTF16_LE), ("utf-16-be", b"")],
)
def test_default_namespace_publication_preserves_identity_and_foreign_nodes(tmp_path, kind, codec, bom):
    source = tmp_path / "source.xml"
    output = tmp_path / "published.xml"
    content = bom + _xml(kind).encode(codec)
    source.write_bytes(content)
    adapter = XtXmlAdapter() if kind == "xt" else EetXmlAdapter()
    context = RequestContext("test", run_id="m3")
    descriptor = SourceDescriptor(str(source))
    probe = ProbeRequest(descriptor, content)
    for result in (adapter.probe(probe), default_format_catalog().resolve(probe)):
        assert result.status is ProbeStatus.EXACT and result.candidates == (adapter.format_id,)
    parsed = adapter.parse(ParseRequest(descriptor, context, adapter.format_id))
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert parsed.source_snapshot.content == content
    (entry,) = parsed.entries
    assert entry.identity.local_key == ('["xt",1,"Greeting","NPC_:FULL",3]' if kind == "xt" else KEY)
    assert (entry.original, entry.translation) == (ORIGINAL, TRANSLATION)
    request = WriteRequest(
        SourceDescriptor(str(output)),
        adapter.format_id,
        (replace(entry, translation=EDIT),),
        1,
        context,
        source_snapshot=parsed.source_snapshot,
    )
    assert source_entry_texts(request) == {entry.identity.local_key: (ORIGINAL, TRANSLATION)}
    filesystem = OsPublishFilesystem()
    result = PublishCoordinator(filesystem).publish(
        request,
        PublishTarget(str(output)),
        renderer=FormatAdapterRenderer(adapter),
        validator=FormatRoundTripValidator(adapter, filesystem),
        commit_guard=ImmediateCommitGuard(context.run_id),
    )
    assert result.outcome is OperationOutcome.COMPLETED, result.message
    assert result.validation.fidelity_valid
    _assert_only_translation_changed(kind, source, output)
    reparsed = adapter.parse(ParseRequest(request.target, context, adapter.format_id))
    assert (reparsed.source_snapshot.encoding, reparsed.source_snapshot.bom) == (codec, bom)
    (item,) = reparsed.entries
    assert (item.identity, item.original, item.translation) == (entry.identity, ORIGINAL, EDIT)


def test_foreign_translation_node_is_not_a_write_target(tmp_path, kind):
    source = tmp_path / "source.xml"
    source.write_text(_xml(kind, writable=False), encoding="utf-8")
    output = tmp_path / "target.xml"
    output.write_bytes(b"untouched")
    adapter = XtXmlAdapter() if kind == "xt" else EetXmlAdapter()
    context = RequestContext("m3")
    parsed = adapter.parse(ParseRequest(SourceDescriptor(str(source)), context, adapter.format_id))
    (entry,) = parsed.entries
    assert (entry.original, entry.translation) == (ORIGINAL, "")
    changed = replace(entry, translation=EDIT, stage=1)
    result = adapter.write(
        WriteRequest(SourceDescriptor(str(output)), adapter.format_id, (changed,), 1, context, parsed.source_snapshot)
    )
    assert result.outcome is OperationOutcome.FAILED
    assert result.diagnostics[0].code == "SOURCE_TRANSLATION_NODE_MISSING"
    assert output.read_bytes() == b"untouched"


def test_legacy_writer_skips_foreign_only_translation_without_changing_status(tmp_path, kind):
    source = tmp_path / "source.xml"
    source.write_text(_xml(kind, writable=False), encoding="utf-8")
    if kind == "xt":
        writer = XTWriter(XT_XmlParser.from_file(str(source)))
    else:
        writer = EETWriter(EET_XmlParser.from_file(source))
    before = ET.tostring(writer.root)
    entry = TranslationEntry(KEY, KEY, ORIGINAL, EDIT, 1, "NPC_:FULL")
    assert writer.apply_collection(TranslationEntryCollection([entry])) == 0
    assert ET.tostring(writer.root) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_namespaced_utf16_import_preserves_exact_text(tmp_path, kind, legacy):
    source = tmp_path / "source.xml"
    source.write_bytes(_xml(kind).encode("utf-16"))
    target = TranslationEntryCollection([TranslationEntry(KEY, KEY, ORIGINAL, "", 0, "NPC_:FULL")])
    if legacy:
        draft = prepare_legacy_migration(target, **{f"{kind}_path": str(source)})
    else:
        draft = prepare_translation_import(str(source), target)
    assert draft.applied_count == 1
    assert draft.collection.get(KEY).translation == TRANSLATION
    assert target.get(KEY).translation == ""


@pytest.mark.parametrize("match", ["exact", "original", "fallback"])
def test_legacy_parser_and_writer_respect_root_namespace(tmp_path, kind, match):
    source = tmp_path / "source.xml"
    output = tmp_path / "target.xml"
    source.write_bytes(_xml(kind).encode("utf-16"))
    if kind == "xt":
        parser = XT_XmlParser.from_file(str(source))
        assert parser.params == XT_XmlParser._parse_params(str(source)) == {"Addon": "Source.esp"}
        expected = XT_Entry(1, "Greeting", "NPC_:FULL", ORIGINAL, TRANSLATION, 3)
        assert parser.entries == list(XT_XmlParser._iter_entries(str(source))) == [expected]
        writer = XTWriter(parser)
    else:
        parser = EET_XmlParser.from_file(source)
        (row,) = parser.entries
        assert (row.id, row.original, row.traduit, row.status) == ("00000800", ORIGINAL, TRANSLATION, 0)
        writer = EETWriter(parser)
    key = "Other:00000900|3~NPC_:FULL" if match == "fallback" else KEY
    entry = TranslationEntry(key, key, ORIGINAL, EDIT, 1, "NPC_:FULL", requires_original_match=match == "original")
    assert writer.apply_collection(TranslationEntryCollection([entry])) == 1
    writer.write(output)
    _assert_only_translation_changed(kind, source, output)


@pytest.mark.parametrize("namespace", ["", NS])
def test_empty_root_is_a_successful_empty_input(tmp_path, kind, namespace):
    source = tmp_path / "empty.xml"
    source.write_text(f'<{ROOT[kind]} xmlns="{namespace}" xmlns:ext="urn:other"/>', encoding="utf-8")
    adapter = XtXmlAdapter() if kind == "xt" else EetXmlAdapter()
    result = adapter.parse(ParseRequest(SourceDescriptor(str(source)), RequestContext("m3"), adapter.format_id))
    assert result.outcome is OperationOutcome.COMPLETED
    assert result.entries == () and result.stats.parsed == 0 and not result.diagnostics
