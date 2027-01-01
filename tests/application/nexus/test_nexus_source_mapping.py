from pathlib import Path
from zipfile import ZipFile

import py7zr
import pytest
from sse_plugin_interface.flags import RecordFlags

from transbridge.application.io.contracts import FormatId
from transbridge.application.nexus.contracts import FileVersion, NexusError
from transbridge.application.nexus.downloads import WebDownloadRequired, download_id
from transbridge.application.nexus.source_mapping import extract_sources
from transbridge.application.projects.source_update_models import SourceUpdateTarget

MAIN = SourceUpdateTarget("main", r"C:\existing\Main.esp", FormatId.PLUGIN_SSE, "工程 A")
PATCH = SourceUpdateTarget("patch", "", FormatId.PLUGIN_SSE, "Patch.esl")
LOCALIZED = b"TES4" + bytes(4) + int(RecordFlags.Localized).to_bytes(4, "little")


def _archive(tmp_path, members):
    path = tmp_path / "source.zip"
    with ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def test_persistent_outputs_are_limited_to_plugin_and_its_own_companions(tmp_path):
    members = {
        "Main/Data/MAIN.ESP": LOCALIZED,
        "Main/Data/strings/main_english.STRINGS": b"localized",
        "Main/Data/Main.bsa": b"archive",
        "Main/Data/Strings/Other_english.strings": b"unrelated",
        "Main/Data/Other.esp": b"other",
        "Main/Data/Other.bsa": b"other",
        "Patch/Data/Main.bsa": b"wrong option",
        "Patch/Data/Strings/Main_English.strings": b"wrong option",
        "Patch/Data/Patch.esl": b"patch",
        "Scripts/Installer.exe": b"unrelated code",
    }
    archive = _archive(tmp_path, members)
    progress = []
    folder = tmp_path / "原版文件"
    result = extract_sources(archive, folder, (MAIN, PATCH), progress=lambda *args: progress.append(args))
    assert not result.missing and not result.ambiguous
    assert progress[-1] == (4, 4)
    main, patch = result.candidates
    assert main.resources == ("Main/Data/strings/main_english.STRINGS", "Main/Data/Main.bsa")
    assert patch.resources == ()
    assert result.directory.parent == folder
    assert {p.relative_to(result.directory).as_posix() for p in result.directory.rglob("*") if p.is_file()} == {
        main.relative_path,
        *main.resources,
        patch.relative_path,
    }
    pairs = result.confirm({"main": main.path, "patch": patch.path}, version_confirmed=True)
    assert pairs == (("main", main.path), ("patch", patch.path))
    archive.unlink()
    assert Path(main.path).read_bytes() == LOCALIZED
    assert Path(patch.path).read_bytes() == b"patch"
    assert ".tb_" not in main.path


def test_same_name_in_multiple_options_requires_explicit_choice_and_version_confirmation(tmp_path):
    archive = _archive(tmp_path, {"Option A/Main.esp": b"a", "Option B/Main.esp": b"b"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    assert result.ambiguous == ("main",)
    first, second = result.candidates
    assert not first.issue and not second.issue
    with pytest.raises(NexusError, match="每个源文件选择对应的新版文件"):
        result.confirm({}, version_confirmed=True)
    with pytest.raises(NexusError, match="确认压缩包的版本"):
        result.confirm({"main": first.path}, version_confirmed=False)
    with pytest.raises(NexusError, match="不匹配"):
        result.confirm({"main": str(archive)}, version_confirmed=True)
    assert result.confirm({"main": second.path}, version_confirmed=True) == (("main", second.path),)
    assert Path(second.path).read_bytes() == b"b"
    retry = extract_sources(archive, tmp_path, (MAIN,))
    assert retry.directory != result.directory
    assert Path(first.path).read_bytes() == b"a"
    with pytest.raises(NexusError, match="不匹配"):
        retry.confirm({"main": first.path}, version_confirmed=True)


def test_identical_source_names_may_not_share_one_path(tmp_path):
    second = SourceUpdateTarget("other", "Main.esp", FormatId.PLUGIN_SSE, "other")
    archive = _archive(tmp_path, {"Main.esp": b"main"})
    result = extract_sources(archive, tmp_path, (MAIN, second))
    assert result.ambiguous == ("main", "other")
    candidate = result.candidates[0]
    with pytest.raises(NexusError, match="同一个新版文件只能选一次"):
        result.confirm({"main": candidate.path, "other": candidate.path}, version_confirmed=True)


def test_missing_plugin_blocks_all_pairs(tmp_path):
    archive = _archive(tmp_path, {"Main.esp": b"main", "Patch.esp": b"wrong suffix"})
    result = extract_sources(archive, tmp_path, (MAIN, PATCH))
    assert result.missing == ("patch",)
    with pytest.raises(NexusError, match="缺少"):
        result.confirm({"main": result.candidates[0].path}, version_confirmed=True)


def test_wrong_archive_size_refused_even_when_plugin_name_matches(tmp_path):
    archive = _archive(tmp_path, {"Main.esp": b"main"})
    version = FileVersion("mod-file", "version", "v2", size_in_bytes=archive.stat().st_size + 1)
    with pytest.raises(NexusError, match="大小"):
        extract_sources(archive, tmp_path, (MAIN,), version=version)
    assert list(tmp_path.iterdir()) == [archive]


def test_missing_download_information_guides_user_to_website_then_local_file():
    version = FileVersion("mod-file", "version", "v2")
    with pytest.raises(WebDownloadRequired, match="从官网下载，再选择原版压缩包"):
        download_id(version)


def test_wrong_hand_selected_archive_and_unrelated_resources_are_not_silently_matched(tmp_path):
    archive = _archive(tmp_path, {"Other.esp": b"x", "Main.esp.bak": b"x", "Main.bsa": b"x"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    assert result.missing == ("main",)
    assert result.candidates == ()
    assert list(tmp_path.iterdir()) == [archive]
    with pytest.raises(NexusError):
        result.confirm({}, version_confirmed=True)


def test_localized_plugin_does_not_consume_another_install_options_strings(tmp_path):
    archive = _archive(tmp_path, {"A/Main.esp": LOCALIZED, "B/Strings/Main_English.strings": b"strings"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    assert result.missing == ("main",)
    assert "Strings" in result.candidates[0].issue
    with pytest.raises(NexusError, match="Strings"):
        result.confirm({"main": result.candidates[0].path}, version_confirmed=True)


def test_unusable_option_does_not_default_to_the_other_option(tmp_path):
    archive = _archive(tmp_path, {"A/Main.esp": LOCALIZED, "B/Main.esp": b"plain"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    assert result.ambiguous == ("main",)
    assert not result.missing
    invalid, valid = result.candidates
    with pytest.raises(NexusError, match="Strings"):
        result.confirm({"main": invalid.path}, version_confirmed=True)
    assert result.confirm({"main": valid.path}, version_confirmed=True) == (("main", valid.path),)


def test_deleted_resource_between_scan_and_confirmation_blocks_the_pair(tmp_path):
    archive = _archive(tmp_path, {"Main.esp": LOCALIZED, "Main.bsa": b"BSA"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    (result.directory / "Main.bsa").unlink()
    with pytest.raises(NexusError, match="缺失"):
        result.confirm({"main": result.candidates[0].path}, version_confirmed=True)


def test_replaced_same_length_file_does_not_inherit_the_original_pairing(tmp_path):
    archive = _archive(tmp_path, {"Main.esp": b"data"})
    result = extract_sources(archive, tmp_path, (MAIN,))
    path = result.candidates[0].path
    new = tmp_path / "replacement.esp"
    new.write_bytes(b"test")
    new.replace(path)
    with pytest.raises(NexusError, match="变化"):
        result.confirm({"main": path}, version_confirmed=True)


@pytest.mark.parametrize("bad_path", ["../../escape.esp", "C:/bad.txt", "a/../b", "MAIN.ESP", "path:stream"])
def test_all_archive_members_are_checked_even_when_not_selected(tmp_path, bad_path):
    archive = _archive(tmp_path, {"Main.esp": b"main", bad_path: b"bad"})
    with pytest.raises(NexusError, match="安全"):
        extract_sources(archive, tmp_path, (MAIN,))
    assert list(tmp_path.iterdir()) == [archive]


def test_7z_archive_uses_the_same_candidate_rules(tmp_path):
    archive = tmp_path / "original.7z"
    with py7zr.SevenZipFile(archive, "w") as writer:
        writer.writestr(b"main", "Nested/Data/Main.esp")
        writer.writestr(b"script", "Scripts/ignore.pex")
    result = extract_sources(archive, tmp_path, (MAIN,))
    assert result.candidates[0].relative_path == "Nested/Data/Main.esp"
    assert Path(result.candidates[0].path).read_bytes() == b"main"
    assert not (result.directory / "Scripts").exists()


def test_cancellation_leaves_no_temporary_or_partial_source_directory(tmp_path):
    archive = _archive(tmp_path, {"Main.esp": b"main", "Patch.esl": b"patch"})
    progress = []
    with pytest.raises(NexusError, match="取消"):
        extract_sources(
            archive,
            tmp_path,
            (MAIN, PATCH),
            cancelled=lambda: bool(progress),
            progress=lambda *args: progress.append(args),
        )
    assert progress == [(1, 2)]
    assert list(tmp_path.iterdir()) == [archive]
