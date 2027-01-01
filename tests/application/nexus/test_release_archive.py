import stat
from zipfile import ZipFile, ZipInfo

import pytest

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.release_plan import inspect_archive
from transbridge.fileops.archive import pack


@pytest.mark.parametrize("fmt", ["zip", "7z"])
def test_fomod_plugin_and_resource_layout_are_kept_without_repacking(tmp_path, fmt):
    source = tmp_path / "source"
    expected = {
        "fomod/ModuleConfig.xml": b'<config><file source="options\\a\\test.esp"/><folder source="Options/B"/></config>',
        "Options/A/Test.esp": b"A",
        "Options/B/Test.esp": b"B",
        "Options/A/Strings/Test_chinese.strings": b"resource",
        "SKSE/Plugins/DynamicStringDistributor/Test.esp/translation.json": b"[]",
    }
    for member, data in expected.items():
        path = source / member
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    target = tmp_path / f"成品.{fmt}"
    pack(str(source), str(target), fmt=fmt)
    original = target.read_bytes()
    result = inspect_archive(target, required=("OPTIONS/B/Test.esp",))
    assert set(result.members) == set(expected)
    assert result.path == str(target) and result.size == len(original)
    assert len(result.sha256) == 64
    with pytest.raises(NexusError, match="缺少必需文件"):
        inspect_archive(target, required=("Missing.esp",))
    assert target.read_bytes() == original


@pytest.mark.parametrize(
    "xml",
    [
        b'<config><file source="Missing.esp"/></config>',
        b'<config><folder source="Missing"/></config>',
        b'<config><file source="../Test.esp"/></config>',
        b"<not-xml",
    ],
)
def test_missing_or_unsafe_fomod_dependencies_block_preview(tmp_path, xml):
    package = tmp_path / "package.zip"
    with ZipFile(package, "w") as archive:
        archive.writestr("Mod/fomod/ModuleConfig.xml", xml)
        archive.writestr("Mod/Test.esp", b"plugin")
    with pytest.raises(NexusError):
        inspect_archive(package)


@pytest.mark.parametrize(
    "name",
    [
        "../outside.esp",
        "D:/game.esp",
        "Data/invalid?.esp",
        "Data/Test.ESP",
        "data/test.esp/inside.txt",
        "database.sqlite3",
        "project.transbridge",
        ".transbridge/config.json",
        "logs/diagnostics.txt",
        "token.json",
        ".env.local",
        "Credentials.json",
        "api_key.txt",
        "Game.esp.bak.1",
        "Old.7z",
    ],
)
def test_reject_unsafe_and_private_members_even_if_game_content_is_present(tmp_path, name):
    package = tmp_path / "package.zip"
    with ZipFile(package, "w") as archive:
        archive.writestr("Data/Test.esp", b"plugin")
        archive.writestr(name, b"private")
    with pytest.raises(NexusError):
        inspect_archive(package)
    assert not (tmp_path / "outside.esp").exists()


def test_link_inside_zip_is_rejected_before_streaming(tmp_path):
    package = tmp_path / "link.zip"
    with ZipFile(package, "w") as archive:
        archive.writestr("Test.esp", b"ok")
        member = ZipInfo("linked.esp")
        member.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(member, b"elsewhere")
    with pytest.raises(NexusError, match="包含链接.*linked.esp") as error:
        inspect_archive(package)
    assert error.value.__cause__.diagnostic.code == "ARCHIVE_MEMBER_LINK"


def test_missing_empty_unsupported_and_corrupt_archives(tmp_path):
    package = tmp_path / "package.zip"
    with pytest.raises(NexusError, match="不存在"):
        inspect_archive(package)
    with pytest.raises(NexusError, match="ZIP"):
        inspect_archive(tmp_path / "local.rar")
    with ZipFile(package, "w"):
        pass
    with pytest.raises(NexusError, match="空的"):
        inspect_archive(package)
    with ZipFile(package, "w") as archive:
        archive.writestr("README.md", b"not a game package")
    with pytest.raises(NexusError, match="找不到游戏文件"):
        inspect_archive(package)
    with ZipFile(package, "w") as archive:
        archive.writestr("Test.esp", b"")
    with pytest.raises(NexusError, match="文件为空"):
        inspect_archive(package)
    with ZipFile(package, "w") as archive:
        archive.writestr("Test.esp", b"normal")
    package.write_bytes(package.read_bytes().replace(b"normal", b"broken"))
    with pytest.raises(NexusError, match="损坏"):
        inspect_archive(package)
    package.write_bytes(b"not a zip")
    with pytest.raises(NexusError, match="无法打开") as error:
        inspect_archive(package)
    assert error.value.__cause__ is not None
