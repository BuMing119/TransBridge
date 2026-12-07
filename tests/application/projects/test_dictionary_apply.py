from dataclasses import replace
import hashlib
import logging
from types import SimpleNamespace

from transbridge.application.io.contracts import FormatId, SourceDescriptor, SourceSnapshot
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.io.open_translation_file import apply_open_file_dictionary
from transbridge.application.projects.dictionary_apply import (
    dictionary_library,
    dictionary_mod_id,
    prepare_library_application,
)
from transbridge.application.projects.provisioning_models import PreparedProjectSource, PreparedSourceHydration
from transbridge.application.projects.provisioning_sources import _apply_initial_dictionary
from transbridge.config.text_encoding import TextEncodings
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.v2.variant import SourceBaseline, SourceFingerprint, VariantEntryState


def test_application_preserves_input_and_full_entry_identity(tmp_path):
    ctx = SimpleNamespace(active_slot=SimpleNamespace(esp_path="Base.esp"))
    library = dictionary_library(ctx, tmp_path, encodings=TextEncodings())
    source = TranslationEntry("a", "a", "Open", "开启", 1, "ACTI:FULL")
    other = TranslationEntry("b", "b", "Open", "营业", 1, "MESG:FULL")
    assert library.save([source, other], dictionary_mod_id(ctx)) == 2
    empty = [replace(row, translation="", stage=0) for row in (source, other)]
    locked = TranslationEntry("lock", "lock", "Open", "", 9, None)
    hidden = TranslationEntry("hide", "hide", "Open", "", -1, None)
    existing = TranslationEntry("keep", "keep", "Open", "现有", 1, None)
    result = prepare_library_application([*empty, locked, hidden, existing], library, mod_file_id="Base")
    assert result.states == {source.identity: ("开启", 1), other.identity: ("营业", 1)}
    assert result.result.applied == 2
    assert (result.result.key_hits, result.result.text_hits) == (2, 0)
    assert all(row.translation == "" for row in empty)
    assert existing.translation == "现有"


def test_stale_key_does_not_fill_but_unchanged_text_marks_questionable(tmp_path):
    library = dictionary_library(None, tmp_path, encodings=TextEncodings())
    library.save([TranslationEntry("a", "a", "Hello", "你好", 1, None)], "Base")
    changed = TranslationEntry("a", "a", "Hello again", "", 0, None)
    fresh = TranslationEntry("b", "b", "Hello", "", 0, None)
    result = prepare_library_application([changed, fresh], library, mod_file_id="Base")
    assert result.states == {fresh.identity: ("你好", 2)}
    assert (result.result.key_hits, result.result.text_hits, result.result.misses) == (0, 1, 1)


def test_open_and_manual_apply_fill_only_empty_untranslated_entries_and_log_stats(tmp_path, caplog):
    library = dictionary_library(None, tmp_path, encodings=TextEncodings())
    exact = TranslationEntry("exact", "exact", "Sword", "长剑", 1, None)
    text_source = TranslationEntry("text-src", "text-src", "Wait", "等等", 1, None)
    library.save([exact, text_source], "Base")
    rows = [
        TranslationEntry("0", "0", "Wait", "", 0, None),
        replace(exact, translation="", stage=0),
        TranslationEntry("missing", "missing", "Missing", "", 0, None),
        *[
            TranslationEntry(str(i), str(i), "Wait", text, stage, None)
            for i, (text, stage) in enumerate([("", s) for s in (1, 2, 3, 5, 9, -1)] + [("草稿", 0)], start=10)
        ],
    ]
    manual = prepare_library_application(rows, library, mod_file_id="Base")
    assert manual.states == {rows[0].identity: ("等等", 2), rows[1].identity: ("长剑", 1)}
    assert (manual.result.applied, manual.result.key_hits, manual.result.text_hits, manual.result.misses) == (
        2,
        1,
        1,
        1,
    )
    with caplog.at_level(logging.INFO):
        opened, count = apply_open_file_dictionary(rows, library, "Base")
    assert count == 2
    opened_rows = list(opened)
    assert [(row.translation, row.stage) for row in opened_rows[:3]] == [("等等", 2), ("长剑", 1), ("", 0)]
    assert [(row.translation, row.stage) for row in opened_rows[3:]] == [
        (row.translation, row.stage) for row in rows[3:]
    ]
    assert "打开插件自动套用词典：Base（填入 2 条，精确 1 条，文本 1 条，未命中 1 条）" in caplog.text


def test_initial_dictionary_apply_updates_stages_and_logs_breakdown(tmp_path, caplog):
    library = dictionary_library(None, tmp_path, encodings=TextEncodings())
    ns = SourceNamespace("source:test")
    key_exact = EntryKey(ns, "k1")
    key_text = EntryKey(ns, "k2")
    library.save(
        [
            TranslationEntry("k1", "k1", "Fire", "火焰", 1, None, entry_key=key_exact),
            TranslationEntry("other", "other", "Ice", "寒冰", 1, None),
        ],
        "Mod",
    )
    row_exact = TranslationEntry("k1", "k1", "Fire", "", 0, None, entry_key=key_exact)
    row_text = TranslationEntry("k2", "k2", "Ice", "", 0, None, entry_key=key_text)
    snapshot = SourceSnapshot.from_bytes(SourceDescriptor("D:/Mod.esp", "Mod.esp", 3), FormatId.PLUGIN_SSE, b"mod")
    hydration = PreparedSourceHydration(
        "D:/Mod.esp",
        snapshot.sha256,
        FormatId.PLUGIN_SSE,
        snapshot,
        (row_exact.snapshot(), row_text.snapshot()),
    )
    baseline = SourceBaseline(
        SourceFingerprint(ns, snapshot.sha256),
        (
            VariantEntryState(key_exact, "", 0, revision=row_exact.revision),
            VariantEntryState(key_text, "", 0, revision=row_text.revision),
        ),
    )
    prepared = PreparedProjectSource(
        (("location", "D:/Mod.esp"), ("fingerprint", hashlib.sha256(b"mod").hexdigest())),
        baseline,
        hydration=hydration,
    )
    with caplog.at_level(logging.INFO):
        updated = _apply_initial_dictionary(prepared, library)
    applied_entries = {row.entry_key: (row.translation, row.stage) for row in updated.hydration.entries}
    assert applied_entries == {key_exact: ("火焰", 1), key_text: ("寒冰", 2)}
    assert "新建工程自动套用词典：D:/Mod.esp（填入 2 条，精确 1 条，文本 1 条，未命中 0 条）" in caplog.text
