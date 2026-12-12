"""Localized capture must preserve empty sources and ignore irrelevant resources."""

from dataclasses import replace
import struct
from types import SimpleNamespace

import pytest

from tests.bsa_fixtures import write_bsa
from tests.integration.publish.test_bsa_localized_write import _field, _group, _record, _strings
from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import FormatId, ParseRequest, SourceDescriptor, SsePluginAdapter, WriteRequest
from transbridge.application.io.plugin_localized_sources import capture_localized_sources
from transbridge.parser.plugin_parser import PluginParser


def _plugin(tmp_path, *, localized, string_id=1):
    path = tmp_path / "mod.esp"
    text = struct.pack("<I", string_id) if localized else b"Inline text\0"
    path.write_bytes(
        _record("TES4", 0, _field("HEDR", struct.pack("<fII", 1.7, 1, 0x801)), 0x80 if localized else 0)
        + _group("WEAP", _record("WEAP", 0x800, _field("EDID", b"Weapon\0") + _field("FULL", text)))
    )
    return path


def _request(path):
    return ParseRequest(SourceDescriptor(str(path)), RequestContext("capture-boundaries"), FormatId.PLUGIN_SSE)


def test_nonlocalized_plugin_ignores_corrupt_unrelated_archive(tmp_path):
    path = _plugin(tmp_path, localized=False)
    (tmp_path / "mod.bsa").write_bytes(b"unrelated broken archive")

    parsed = SsePluginAdapter().parse(_request(path))
    legacy = PluginParser()
    entries = legacy.parse_plugin(path)

    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert [entry.original for entry in parsed.entries] == ["Inline text"]
    assert [entry.original for entry in entries] == ["Inline text"]
    assert dict(parsed.source_snapshot.metadata)["localized_sources"] == ()
    assert legacy.get_strings_lookup() is None


def test_inline_valid_loose_table_is_preserved_without_entering_unrelated_archive(tmp_path):
    path = _plugin(tmp_path, localized=False)
    archive = tmp_path / "mod.bsa"
    archive.write_bytes(b"unrelated broken archive")
    strings = tmp_path / "Strings"
    strings.mkdir()
    payload = _strings({148: b"Caf\xe9 unrelated but preserved"}, "strings")
    (strings / "mod_English.strings").write_bytes(payload)
    adapter = SsePluginAdapter()
    parse_options = (("input_encoding", "cp1252"),)
    parsed = adapter.parse(replace(_request(path), options=parse_options))
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert len(dict(parsed.source_snapshot.metadata)["localized_sources"]) == 1
    target = tmp_path / "output" / "translated.esp"

    result = adapter.write(
        WriteRequest(
            SourceDescriptor(str(target)),
            FormatId.PLUGIN_SSE,
            (replace(parsed.entries[0], translation="Changed inline", stage=1),),
            1,
            RequestContext("inline-write"),
            source_snapshot=parsed.source_snapshot,
            options=(*parse_options, ("output_encoding", "cp1252")),
        )
    )

    assert result.outcome is OperationOutcome.COMPLETED, result.diagnostics
    assert (target.parent / "Strings" / "translated_English.strings").read_bytes() == payload
    assert archive.read_bytes() == b"unrelated broken archive"
    assert [entry.original for entry in adapter.parse(replace(_request(target), options=parse_options)).entries] == [
        "Changed inline"
    ]


def test_localized_partial_loose_table_still_rejects_corrupt_archive_dependency(tmp_path):
    path = _plugin(tmp_path, localized=True)
    (tmp_path / "mod.bsa").write_bytes(b"broken dependency")
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "mod_English.strings").write_bytes(_strings({1: b"Name"}, "strings"))

    parsed = SsePluginAdapter().parse(_request(path))

    assert parsed.outcome is OperationOutcome.FAILED
    assert parsed.source_snapshot is None
    assert any(item.code == "PLUGIN_PARSE_FAILED" for item in parsed.diagnostics)


@pytest.mark.parametrize("storage", ["archive", "loose"])
def test_empty_localized_tables_are_captured_even_without_a_lookup(tmp_path, storage):
    path = _plugin(tmp_path, localized=True, string_id=0)
    content = {f"mod_english.{suffix}": _strings({}, suffix) for suffix in ("strings", "dlstrings", "ilstrings")}
    if storage == "archive":
        write_bsa(tmp_path / "mod.bsa", {f"strings/{name}": raw for name, raw in content.items()})
    else:
        strings = tmp_path / "Strings"
        strings.mkdir()
        for name, raw in content.items():
            (strings / name).write_bytes(raw)

    parsed = SsePluginAdapter().parse(_request(path))

    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    sources = dict(parsed.source_snapshot.metadata)["localized_sources"]
    assert len(sources) == 3
    assert all(snapshot.content == struct.pack("<II", 0, 0) and entries == () for snapshot, entries in sources)


@pytest.mark.parametrize("resources", ["absent", "empty", "wrong-id"])
def test_missing_referenced_localized_text_fails_before_a_snapshot_is_created(tmp_path, resources):
    path = _plugin(tmp_path, localized=True)
    if resources != "absent":
        strings = tmp_path / "Strings"
        strings.mkdir()
        records = {} if resources == "empty" else {2: b"Unrelated text"}
        (strings / "mod_English.strings").write_bytes(_strings(records, "strings"))

    parsed = SsePluginAdapter().parse(_request(path))

    assert parsed.outcome is OperationOutcome.FAILED
    assert parsed.source_snapshot is None
    assert parsed.entries == ()
    diagnostic = next(item for item in parsed.diagnostics if item.code == "PLUGIN_LOCALIZED_INPUT_REQUIRED")
    assert "mod.esp" in diagnostic.message
    assert "0x00000001" in diagnostic.message
    assert "WEAP FULL (00000800|mod.esp)" in diagnostic.message
    assert "Strings files or BSA" in diagnostic.message


def test_one_needed_table_with_resolved_empty_text_is_valid(tmp_path):
    path = _plugin(tmp_path, localized=True)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "mod_English.strings").write_bytes(_strings({1: b""}, "strings"))

    parsed = SsePluginAdapter().parse(_request(path))

    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert parsed.entries == ()
    assert len(dict(parsed.source_snapshot.metadata)["localized_sources"]) == 1


def test_zero_localized_id_is_a_valid_empty_reference_without_tables(tmp_path):
    path = _plugin(tmp_path, localized=True, string_id=0)

    entries = PluginParser().parse_plugin(path)

    assert entries == []


@pytest.mark.parametrize(("language", "expected"), [(None, "Żółć"), ("french", "Łąka")])
def test_localized_suffix_is_independent_of_source_encoding_language(tmp_path, language, expected):
    path = _plugin(tmp_path, localized=True)
    strings = tmp_path / "Strings"
    strings.mkdir()
    for suffix, text in (("English", "Żółć"), ("French", "Łąka")):
        (strings / f"mod_{suffix}.strings").write_bytes(_strings({1: text.encode("cp1250")}, "strings"))
    options = {"source_language": "polish"}
    if language is not None:
        options["language"] = language

    parsed = SsePluginAdapter().parse(replace(_request(path), options=tuple(options.items())))

    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert [entry.original for entry in parsed.entries] == [expected]
    metadata = dict(parsed.source_snapshot.metadata)
    assert metadata["source_language"] == "polish"
    assert metadata["localized_language"] == (language or "english")


@pytest.mark.parametrize(
    ("with_english", "language", "expected"),
    [
        (True, None, "Hello"),
        (True, "japanese", "こんにちは"),
        (False, "japanese", "こんにちは"),
        (False, None, None),
    ],
)
def test_japanese_source_language_does_not_select_another_strings_file(tmp_path, with_english, language, expected):
    path = _plugin(tmp_path, localized=True)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "mod_Japanese.strings").write_bytes(_strings({1: "こんにちは".encode("cp932")}, "strings"))
    if with_english:
        (strings / "mod_English.strings").write_bytes(_strings({1: b"Hello"}, "strings"))
    options = {"source_language": "japanese"}
    if language is not None:
        options["language"] = language

    parsed = SsePluginAdapter().parse(replace(_request(path), options=tuple(options.items())))

    if expected is None:
        assert parsed.outcome is OperationOutcome.FAILED
        assert parsed.source_snapshot is None
        assert any(item.code == "PLUGIN_LOCALIZED_INPUT_REQUIRED" for item in parsed.diagnostics)
        return
    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert [entry.original for entry in parsed.entries] == [expected]
    metadata = dict(parsed.source_snapshot.metadata)
    assert metadata["localized_language"] == (language or "english")
    ((companion, entries),) = metadata["localized_sources"]
    assert companion.source.display_name == f"mod_{(language or 'english').capitalize()}.strings"
    assert [entry.original for entry in entries] == [expected]


@pytest.mark.parametrize(("source_language", "expected"), [("english", "20°"), (None, "20ｰ")])
def test_japanese_suffix_only_supplies_a_decoder_when_source_language_is_omitted(tmp_path, source_language, expected):
    path = _plugin(tmp_path, localized=True)
    strings = tmp_path / "Strings"
    strings.mkdir()
    # 0xB0 is a degree sign in CP1252 and a half-width prolonged sound mark in CP932.
    (strings / "mod_Japanese.strings").write_bytes(_strings({1: b"20\xb0"}, "strings"))
    options = {"language": "japanese"}
    if source_language is not None:
        options["source_language"] = source_language

    parsed = SsePluginAdapter().parse(replace(_request(path), options=tuple(options.items())))

    assert parsed.outcome is OperationOutcome.COMPLETED, parsed.diagnostics
    assert [entry.original for entry in parsed.entries] == [expected]
    ((_, entries),) = dict(parsed.source_snapshot.metadata)["localized_sources"]
    assert [entry.original for entry in entries] == [expected]


def test_legacy_parser_reports_missing_text_instead_of_returning_a_partial_plugin(tmp_path):
    path = _plugin(tmp_path, localized=True)
    parser = PluginParser()
    with pytest.raises(ValueError, match="unresolved localized string"):
        parser.parse_plugin(path)

    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "mod_English.strings").write_bytes(_strings({1: b"Recovered name"}, "strings"))

    assert [entry.original for entry in parser.parse_plugin(path)] == ["Recovered name"]


def test_cancellation_during_localized_capture_is_reported_as_cancelled(tmp_path, monkeypatch):
    path = _plugin(tmp_path, localized=True)
    strings = tmp_path / "Strings"
    strings.mkdir()
    (strings / "mod_English.strings").write_bytes(_strings({1: b"Name"}, "strings"))
    request = _request(path)

    def cancelled_capture(*args, **kwargs):
        return capture_localized_sources(
            path, "english", replace(request, cancellation=SimpleNamespace(is_cancelled=True))
        )

    monkeypatch.setattr("transbridge.application.io.sse_plugin_adapter.capture_localized_sources", cancelled_capture)

    parsed = SsePluginAdapter().parse(request)

    assert parsed.outcome is OperationOutcome.CANCELLED
    assert parsed.source_snapshot is None
    assert not any(item.code == "PLUGIN_LOCALIZED_SNAPSHOT_FAILED" for item in parsed.diagnostics)
