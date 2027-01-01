"""Batch pairs use real plugins as their only source of record identities."""

import json
from threading import Event

import pytest

from tests.application.projects.test_source_update_plugin import _plugin, _strings
from tests.contracts.io.test_translation_import_policy import target_and_source
from tests.eet_fixtures import eet_record, write_eet
from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.projects.dictionary_batch.parse import read_pair
from transbridge.application.tasks.controls import CancellationToken, TaskCancelled
from transbridge.config.text_encoding import TextEncodings
from transbridge.parser.plugin_parser import PluginParser


def _read(plugin, translation, *, encodings=TextEncodings(), cancel=None):
    return read_pair(
        plugin,
        translation,
        RequestContext("test.dictionary.batch"),
        encodings=encodings,
        cancellation=CancellationToken(cancel),
    )


@pytest.mark.parametrize(
    "kind", ["binary.eet", "sst.ssu8", "sst.ssu9", "json.dsd", "json.paratranz", "xml.eet", "xml.xt", "plugin.sse"]
)
def test_donor_matches_plugin_and_keeps_plugin_identity(tmp_path, kind):
    _, donor = target_and_source(tmp_path, kind)
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800, "Greeting", "Hello"), (0x801, "Farewell", "Bye")])
    expected = PluginParser().parse_plugin(plugin)
    before = plugin.read_bytes(), donor.read_bytes()

    pair = _read(plugin, donor)

    assert pair.matched == 1
    assert [(row.original, row.translation) for row in pair.entries] == [("Hello", "你好"), ("Bye", "")]
    assert [row.key for row in pair.entries] == [row.key for row in expected]
    assert pair.entries[0].form_id_with_plugin == expected[0].form_id_with_plugin
    assert pair.entries[0].form_id_with_plugin.endswith("|Test.esp")
    assert (plugin.read_bytes(), donor.read_bytes()) == before


@pytest.mark.parametrize(
    "kind", ["xml.eet", "xml.xt", "binary.eet", "sst.ssu8", "sst.ssu9", "json.dsd", "json.paratranz"]
)
def test_stale_original_cannot_be_collected_even_at_matching_locator(tmp_path, kind):
    _, donor = target_and_source(tmp_path, kind)
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800, "Greeting", "Changed")])

    pair = _read(plugin, donor)

    assert pair.matched == 0
    assert pair.note
    assert pair.entries[0].translation == ""


def test_unconfirmed_paratranz_translations_are_not_promoted(tmp_path):
    stages = (0, 1, 2, 3, 5, -1, 9)
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800 + i, f"Npc{i}", str(i)) for i in range(len(stages))])
    donor = tmp_path / "Test.json"
    records = [
        {"key": entry.key, "original": entry.original, "translation": "译文", "stage": stage}
        for entry, stage in zip(PluginParser().parse_plugin(plugin), stages, strict=True)
    ]
    donor.write_text(json.dumps(records), encoding="utf-8")

    pair = _read(plugin, donor)

    assert pair.matched == 3
    assert [row.stage for row in pair.entries if row.translation] == [1, 3, 5]


@pytest.mark.parametrize(
    ("kind", "before", "after"),
    [
        ("xml.xt", "<String>", '<String Partial="2">'),
        ("xml.eet", "<STATUS>99</STATUS>", "<STATUS>2</STATUS>"),
    ],
)
def test_native_xml_flags_are_not_paratranz_stages(tmp_path, kind, before, after):
    _, donor = target_and_source(tmp_path, kind)
    content = donor.read_text(encoding="utf-8")
    assert before in content
    donor.write_text(content.replace(before, after), encoding="utf-8")

    pair = _read(tmp_path / "Test.esp", donor)

    assert pair.matched == 1
    assert (pair.entries[0].translation, pair.entries[0].stage) == ("你好", 1)


def test_strings_directory_uses_target_language_and_keeps_original_plugin_id(tmp_path):
    plugin = tmp_path / "Test.esm"
    _plugin(plugin, [(0x800, 1)], localized=True)
    _strings(tmp_path / "Strings" / "Test_English.strings", "Greeting")
    _strings(tmp_path / "Translations" / "Test_French.strings", "Salut")
    _strings(tmp_path / "Translations" / "Test_Chinese.strings", "你好")

    pair = _read(plugin, tmp_path / "Translations", encodings=TextEncodings(target_language="french"))

    assert pair.matched == 1
    row = pair.entries[0]
    assert (row.original, row.translation, row.string_id) == ("Greeting", "Salut", 1)


def test_database_disguised_as_single_translation_is_refused(tmp_path):
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800, "Greeting", "Hello")])
    database = write_eet(tmp_path / "Test.xml", type_dt=2)
    with pytest.raises(ValueError, match="BDD"):
        _read(plugin, database)


@pytest.mark.parametrize("kind", ["xml.eet", "binary.eet"])
def test_menu_and_script_resources_do_not_block_or_replace_plugin_records(tmp_path, kind):
    _, donor = target_and_source(tmp_path, kind)
    if kind == "binary.eet":
        write_eet(
            donor,
            [
                eet_record(group="MCM_", field="MCM_", form_id="\ufeff$Difficulty", translation="设置"),
                eet_record(group="SCPT", field="SCPT", form_id="ScriptSymbol", translation="脚本"),
                eet_record(),
            ],
        )
    else:
        content = donor.read_text(encoding="utf-8").replace(
            "<DocumentElement>",
            "<DocumentElement>"
            "<ESP><GRUP>MCM_</GRUP><CHAMP>MCM_</CHAMP><ID>\ufeff$Difficulty</ID>"
            "<ORIGINAL>Hello</ORIGINAL><TRADUIT>设置</TRADUIT></ESP>"
            "<ESP><GRUP>SCPT</GRUP><CHAMP>SCPT</CHAMP><ID>ScriptSymbol</ID>"
            "<ORIGINAL>Hello</ORIGINAL><TRADUIT>脚本</TRADUIT></ESP>",
        )
        donor.write_text(content, encoding="utf-8")

    pair = _read(tmp_path / "Test.esp", donor)

    assert pair.matched == 1
    assert [entry.translation for entry in pair.entries] == ["你好"]


def test_invalid_plugin_form_id_still_rejects_xml_pair(tmp_path):
    _, donor = target_and_source(tmp_path, "xml.eet")
    donor.write_text(donor.read_text(encoding="utf-8").replace("00000800", "$NotAFormID"), encoding="utf-8")
    with pytest.raises(ValueError, match="IMPORT_XML_INVALID"):
        _read(tmp_path / "Test.esp", donor)


@pytest.mark.parametrize("hardlink", [False, True])
def test_plugin_cannot_be_its_own_translation(tmp_path, hardlink):
    plugin = write_plugin(tmp_path / "Test.esp", [(0x800, "Greeting", "Hello")])
    alias = plugin
    if hardlink:
        alias = tmp_path / "Translated.esp"
        try:
            alias.hardlink_to(plugin)
        except PermissionError:
            pytest.skip("Creating hard links is not permitted in this environment")
    with pytest.raises(ValueError, match="同一个文件"):
        _read(plugin, alias)


def test_cancel_before_io(tmp_path):
    cancel = Event()
    cancel.set()
    with pytest.raises(TaskCancelled):
        _read(tmp_path / "not-read.esp", tmp_path / "not-read.xml", cancel=cancel)
