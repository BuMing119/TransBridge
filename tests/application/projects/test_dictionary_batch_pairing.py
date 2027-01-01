# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

import json
from threading import Event

import pytest

from transbridge.application.projects.dictionary_batch.pairing import suggest_pair
from transbridge.application.tasks.controls import CancellationToken, TaskCancelled
from transbridge.parser.eet_binary_codec import EetDocument, EetRecord
from transbridge.parser.xt.sst_codec import SstDocument


def _plugin(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"TES4")
    return path


def _eet(comment="", *, type_dt=1):
    record = EetRecord("INFO", "00000800", "", "NAM1", "Test", "测试", "", 1, 1, 0, comment, 0, "Test", 0)
    return EetDocument(3, "Skyrim SE", (record,), type_dt=type_dt).to_bytes()


@pytest.mark.parametrize("tag", ["Addon", "Filename"])
def test_xt_params_match_declared_plugin_only_within_selected_paths(tmp_path, tag):
    translation = tmp_path / "renamed.xml"
    translation.write_text(
        f'<SSTXMLRessources xmlns="test" xmlns:ext="other"><Params><ext:Addon>Other.esp</ext:Addon>'
        f"<{tag}> C:\\Data\\Actual.esp </{tag}></Params></SSTXMLRessources>"
    )
    plugin = _plugin(tmp_path / "actual.ESP")
    other = _plugin(tmp_path / "Other.esp")
    pair = suggest_pair(translation, (plugin, other))
    assert pair.plugin == plugin and pair.format_label == "xTranslator XML"
    assert suggest_pair(translation, (other,)).plugin is None
    clash = _plugin(tmp_path / "renamed.esp")
    assert suggest_pair(translation, (plugin, clash)).plugin is None


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [
        ("Vigilant_60ADF20B.xml", b"<DocumentElement/>", "Vigilant.esm"),
        ("Quest_Partial_20260114.xml", b"<DocumentElement/>", "Quest.esl"),
        ("3DNPC (1)_AC915556.eet", _eet(), "3DNPC.esp"),
        ("Quest_B675CB1D_BA3D60BA.eet", _eet(), "Quest.esp"),
        ("Quest_english_chinese.sst", SstDocument(b"SSU8", 0, (), (), ()).to_bytes(), "Quest.esp"),
        ("Quest_English_Chinese.xml", b"<SSTXMLRessources/>", "Quest.esp"),
        ("Quest.esp.json", b'[{"key":"1","original":"Hello"}]', "Quest.esp"),
    ],
)
def test_filename_recognition(tmp_path, name, content, expected):
    translation = tmp_path / name
    translation.write_bytes(content)
    plugin = _plugin(tmp_path / expected)
    assert suggest_pair(translation, (plugin,)).plugin == plugin


@pytest.mark.parametrize("binary", [True, False])
def test_voice_paths_are_evidence_but_script_mentions_are_not(tmp_path, binary):
    plugin = _plugin(tmp_path / "Actual.esp")
    master = _plugin(tmp_path / "Skyrim.esm")
    translation = tmp_path / ("renamed.eet" if binary else "renamed.xml")
    for comment, expected in (
        ("GetModByName('Skyrim.esm')", None),
        (r"Audio : \Sound\Voice\actual.esp\voice\line.fuz", plugin),
        (r"Sound/voice/actual.esp/voice/a.fuz Sound/Voice/skyrim.esm/voice/b.fuz", None),
    ):
        xml = f"<DocumentElement><ESP><COMMENTAIRE>{comment}</COMMENTAIRE></ESP></DocumentElement>"
        translation.write_bytes(_eet(comment) if binary else xml.encode())
        pair = suggest_pair(translation, (plugin, master))
        assert pair.plugin == expected
        assert not pair.blocked


@pytest.mark.parametrize("current", ["quest.esp", "quest"])
def test_ssu9_selects_current_plugin_instead_of_master_and_honors_content(tmp_path, current):
    plugin = _plugin(tmp_path / "Quest.esp")
    master = _plugin(tmp_path / "Skyrim.esm")
    translation = tmp_path / "Renamed.xml"
    translation.write_bytes(SstDocument(b"SSU9", 0, ("skyrim.esm", current), (), ()).to_bytes())
    pair = suggest_pair(translation, (master, plugin))
    assert pair.plugin == plugin and "SSU9" in pair.format_label
    assert suggest_pair(translation, (master,)).plugin is None


def test_dsd_owner_must_be_unambiguous(tmp_path):
    plugin = _plugin(tmp_path / "Quest.esp")
    translation = tmp_path / "renamed.json"
    row = {"form_id": "800|Quest.esp", "type": "NPC_ FULL", "string": "Test"}
    translation.write_text(json.dumps([row]))
    assert suggest_pair(translation, (plugin,)).plugin == plugin
    translation.write_text(json.dumps([row, {**row, "form_id": "801|Other.esp"}]))
    assert suggest_pair(translation, (plugin,)).plugin is None
    translation.write_text(json.dumps([row, None]))
    assert suggest_pair(translation, (plugin,)).blocked


def test_plugin_disallows_same_file_and_multiple_same_named_targets(tmp_path):
    plugin = _plugin(tmp_path / "original" / "Quest.esp")
    translation = _plugin(tmp_path / "translated" / "Quest.esp")
    second = _plugin(tmp_path / "other" / "Quest.esp")
    assert suggest_pair(translation, (plugin,)).plugin == plugin
    for candidates in [(translation,), (plugin, second)]:
        pair = suggest_pair(translation, candidates)
        assert pair.plugin is None and not pair.blocked


def test_hardlinked_plugin_must_not_auto_pair(tmp_path):
    translation = _plugin(tmp_path / "translated" / "Quest.esp")
    link = tmp_path / "link" / "Quest.esp"
    link.parent.mkdir()
    try:
        link.hardlink_to(translation)
    except PermissionError:
        pytest.skip("Creating hard links is not permitted in this environment")
    assert suggest_pair(translation, (link,)).plugin is None


def test_bdd_and_broken_files_do_not_offer_pairing(tmp_path):
    plugin = _plugin(tmp_path / "Quest.esp")
    translation = tmp_path / "Quest.eet"
    translation.write_bytes(_eet(type_dt=2))
    pair = suggest_pair(translation, (plugin,))
    assert pair.blocked and pair.plugin is None and "BDD" in pair.note
    for malformed in (b"SSU9", b"<DocumentElement>", b"[]", b"EET_"):
        translation.write_bytes(malformed)
        assert suggest_pair(translation, (plugin,)).blocked
    folder = suggest_pair(tmp_path, (plugin,))
    assert not folder.blocked and folder.plugin is None


def test_cancellation_precedes_file_access(tmp_path):
    event = Event()
    event.set()
    with pytest.raises(TaskCancelled):
        suggest_pair(tmp_path / "missing.xml", (), cancellation=CancellationToken(event))
