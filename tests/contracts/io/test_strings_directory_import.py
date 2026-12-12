# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Strings imports must keep the original and translated table identities separate."""

from dataclasses import replace

import pytest

from tests.parser.test_localized_variant_identity import _plugin, _resources
from transbridge.application.io.contracts import FormatId, SourceDescriptor, SourceSnapshot
from transbridge.application.io.dsd_projection import DSD_LOCATOR_METADATA
from transbridge.application.io.translation_import import prepare_translation_import
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.plugin_parser import PluginParser
from transbridge.parser.strings_file import PluginStringsLookup, SkyrimStringsWriter


@pytest.fixture
def shared(tmp_path):
    plugin = _plugin(tmp_path / "Shared.esp")
    _resources(plugin)
    return PluginParser().parse_plugin(plugin, raise_on_error=True)


def _directory(tmp_path, tables):
    directory = tmp_path / "translated"
    directory.mkdir()
    for suffix, texts in tables.items():
        path = directory / f"Shared_Chinese{suffix}"
        path.write_bytes(SkyrimStringsWriter.to_bytes(texts, suffix != ".strings"))
    return directory


def _import(directory, target, **options):
    return prepare_translation_import(
        str(directory), target, format_hint="strings-directory", strings_lang="chinese", plugin_stem="Shared", **options
    )


def test_directory_and_direct_lookup_match_all_three_tables(tmp_path, shared):
    directory = _directory(
        tmp_path, {".strings": {148: "名字"}, ".dlstrings": {148: "说明"}, ".ilstrings": {148: "对白"}}
    )
    target = TranslationEntryCollection(shared)
    draft = _import(directory, target)
    assert draft.applied_count == 3
    assert [row.translation for row in draft.collection] == ["名字", "说明", "对白"]
    assert all(not row.translation for row in target)
    assert draft.strings_lookup.get_for_type(148, "FULL") == "名字"
    assert draft.strings_lookup.get(148) == "对白"

    lookup = PluginStringsLookup.from_strings_dir(directory, "Shared", "chinese")
    assert target.update_from_strings_lookup(lookup) == 3
    assert [row.translation for row in target] == ["名字", "说明", "对白"]


@pytest.mark.parametrize("other_tables", [{}, {".strings": {149: "别的名字"}}])
def test_shared_source_missing_translation_preserves_existing_even_on_overwrite(tmp_path, shared, other_tables):
    directory = _directory(tmp_path, {".dlstrings": {148: "说明"}, **other_tables})
    name = replace(shared[0], translation="原有名字", stage=2)
    target = TranslationEntryCollection([name, *shared[1:]])
    draft = _import(directory, target, replace_existing=True)

    assert draft.applied_count == 1
    assert [row.translation for row in draft.collection] == ["原有名字", "说明", ""]
    assert draft.collection.get(name.identity) == name
    assert draft.collection.get(shared[2].identity) == shared[2]


def test_shared_source_stays_scoped_when_only_one_reference_is_imported(tmp_path, shared):
    directory = _directory(tmp_path, {".dlstrings": {148: "说明"}})
    target = TranslationEntryCollection(shared[:1])
    assert _import(directory, target).applied_count == 0


def test_reopened_project_uses_saved_plugin_name_and_field_even_for_old_entries(tmp_path, shared):
    directory = _directory(tmp_path, {".dlstrings": {148: "说明"}})
    rows = []
    for row in shared[:2]:
        locator = (row.form_id_with_plugin, row.dsd_type, row.dsd_index, row.editor_id)
        rows.append(replace(row, dsd_type="", context="", metadata=((DSD_LOCATOR_METADATA, locator),)))
    snapshot = SourceSnapshot(
        SourceDescriptor("project-source:demo", "Shared.esp"), FormatId.PLUGIN_SSE, "a" * 64, 0, lease_id="project"
    )
    draft = prepare_translation_import(
        str(directory), TranslationEntryCollection(rows), format_hint="strings-directory", target_snapshot=snapshot
    )
    assert draft.applied_count == 1
    assert [row.translation for row in draft.collection] == ["", "说明"]


def test_legacy_rows_include_protected_references_when_checking_for_collisions(tmp_path, shared):
    directory = _directory(tmp_path, {".dlstrings": {148: "说明"}})
    name = replace(shared[0], metadata=(), dsd_type="")
    desc = replace(shared[1], metadata=(), dsd_type="", translation="已翻译", stage=1)
    target = TranslationEntryCollection([name, desc])
    assert _import(directory, target).applied_count == 0


def test_unique_id_keeps_numeric_fallback_for_multiple_references_to_one_table(tmp_path, shared):
    directory = _directory(tmp_path, {".dlstrings": {900: "通用译文"}})
    rows = [
        replace(row, metadata=(), string_id=900, dsd_type=field)
        for row, field in zip(shared[:2], ("NPC_ FULL", "NPC_ SHRT"), strict=True)
    ]
    draft = _import(directory, TranslationEntryCollection(rows))
    assert draft.applied_count == 2
    assert [row.translation for row in draft.collection] == ["通用译文", "通用译文"]


@pytest.mark.parametrize("suffix", [".strings", ".dlstrings"])
def test_one_actual_source_table_can_be_referenced_by_different_field_types(tmp_path, suffix):
    plugin = _plugin(tmp_path / "Shared.esp")
    _resources(plugin, variants={".strings": "Shared original"})
    target = TranslationEntryCollection(PluginParser().parse_plugin(plugin, raise_on_error=True))
    directory = _directory(tmp_path, {suffix: {148: "通用译文"}})

    draft = _import(directory, target)
    assert draft.applied_count == 3
    assert [row.translation for row in draft.collection] == ["通用译文"] * 3


def test_shared_translation_uses_the_actual_unique_table_for_every_reference(tmp_path):
    plugin = _plugin(tmp_path / "Shared.esp")
    _resources(plugin, variants={".strings": "Shared original"})
    target = TranslationEntryCollection(PluginParser().parse_plugin(plugin, raise_on_error=True))
    directory = _directory(tmp_path, {".strings": {148: "名字"}, ".dlstrings": {148: "其他内容"}})

    draft = _import(directory, target)
    assert [row.translation for row in draft.collection] == ["名字"] * 3


@pytest.mark.parametrize("context", ["", "NPC_:missing"])
def test_shared_translation_never_guesses_an_unknown_field(tmp_path, context):
    directory = _directory(tmp_path, {".strings": {148: "名字"}, ".dlstrings": {148: "说明"}})
    row = TranslationEntry("unknown", "unknown", "Original", "", 0, context, string_id=148)
    assert _import(directory, TranslationEntryCollection([row])).applied_count == 0
