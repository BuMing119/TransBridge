# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project workspaces use the Windows Documents folder and survive repeated launches."""

from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
from threading import Barrier
from uuid import uuid4

from PyQt6.QtCore import QSettings
import pytest

from transbridge.ui.coordinators import codex_launch


@pytest.fixture
def projects(tmp_path, monkeypatch):
    documents = tmp_path / "重定向的文档"
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: documents)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return documents / "TransBridge" / "Codex"


def _open(project_id, name):
    return codex_launch.prepare_launch(project_id, uuid4().hex, name).directory


def _legacy(tmp_path, project_id):
    return tmp_path / "local" / "TransBridge" / "Codex" / f"project-{project_id.encode().hex()}"


def _record_old_workspace(tmp_path, projects, project_id, name):
    previous = projects / name
    previous.mkdir(parents=True)
    info = previous.stat()
    settings_path = _legacy(tmp_path, project_id).parent / "workspaces.ini"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.setValue(project_id.encode().hex(), [name, f"{info.st_dev}:{info.st_ino}"])
    settings.sync()
    assert settings.status() == QSettings.Status.NoError
    return previous


def test_existing_workspace_is_renamed_in_place_once_and_keeps_user_material(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    before = previous.stat()
    files = ("scripts/检查.py", "knowledge/设定.md", "guides/sdk-1/API.md")
    for relative in files:
        path = previous / relative
        path.parent.mkdir(parents=True)
        path.write_text("个人资料", encoding="utf-8")

    directory = _open("A", "超越天际")
    assert directory == projects / "TransBridge-超越天际"
    assert not previous.exists()
    assert os.path.samestat(before, directory.stat())
    assert all((directory / relative).read_text(encoding="utf-8") == "个人资料" for relative in files)
    settings = QSettings(str(_legacy(tmp_path, "A").parent / "workspaces.ini"), QSettings.Format.IniFormat)
    assert settings.value(b"A".hex()) == [directory.name, f"{before.st_dev}:{before.st_ino}"]
    assert _open("A", "工程改名") == directory
    assert list(projects.iterdir()) == [directory]


def test_renaming_existing_workspace_avoids_occupied_target_and_retains_suffix(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "Skyrim")
    (previous / "我的资料").write_bytes(b"keep")
    occupied = projects / "TransBridge-Skyrim"
    occupied.mkdir()
    (occupied / "其他资料").write_bytes(b"unrelated")
    directory = _open("A", "Skyrim")
    assert directory == projects / "TransBridge-Skyrim (2)"
    assert not previous.exists()
    assert (directory / "我的资料").read_bytes() == b"keep"
    assert (occupied / "其他资料").read_bytes() == b"unrelated"
    assert not (occupied / "scripts").exists()
    assert _open("A", "Skyrim") == directory


def test_unrelated_replacement_of_old_workspace_is_not_renamed(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    backup = previous.rename(projects / "原工作区备份")
    previous.mkdir()
    note = previous / "外部文件"
    note.write_bytes(b"unrelated")
    directory = _open("A", "超越天际")
    assert directory == projects / "TransBridge-超越天际"
    assert backup.is_dir() and not list(backup.iterdir())
    assert list(previous.iterdir()) == [note] and note.read_bytes() == b"unrelated"
    assert not (directory / note.name).exists()


def test_project_name_with_existing_prefix_is_not_prefixed_twice(projects):
    assert _open("A", "TransBridge-超越天际") == projects / "TransBridge-超越天际"
    assert _open("B", "超越天际") == projects / "TransBridge-超越天际 (2)"


def test_interrupted_rename_recovers_only_the_original_directory(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    (projects / "TransBridge-超越天际").mkdir()
    renamed = previous.rename(projects / "TransBridge-超越天际 (2)")
    (renamed / "notes.md").write_bytes(b"keep")
    assert _open("A", "超越天际") == renamed
    settings = QSettings(str(_legacy(tmp_path, "A").parent / "workspaces.ini"), QSettings.Format.IniFormat)
    assert settings.value(b"A".hex())[0] == renamed.name
    assert (renamed / "notes.md").read_bytes() == b"keep"


def test_failed_rename_does_not_replace_the_old_record_or_create_a_blank_workspace(tmp_path, projects, monkeypatch):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    original = type(previous).rename

    def blocked(path, destination):
        if path == previous:
            raise PermissionError("busy")
        return original(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(type(previous), "rename", blocked)
        with pytest.raises(ValueError, match="占用.*Codex") as raised:
            _open("A", "超越天际")
    assert isinstance(raised.value.__cause__, PermissionError)
    assert list(projects.iterdir()) == [previous]
    assert _open("A", "超越天际") == projects / "TransBridge-超越天际"
    assert not previous.exists()


def test_each_project_keeps_its_workspace_after_name_collisions_and_renaming(projects):
    original = _open("A", "超越天际")
    assert original == projects / "TransBridge-超越天际"
    duplicate = _open("B", "超越天际")
    assert duplicate == projects / "TransBridge-超越天际 (2)"
    assert _open("C", "超越天际") == projects / "TransBridge-超越天际 (3)"
    assert _open("B", "新的工程名") == duplicate
    assert _open("A", "超越天际") == original


def test_another_process_reuses_the_saved_directory_for_the_same_project(projects):
    directory = _open("A", "超越天际, 特别版")
    script = """
from pathlib import Path
import sys
from transbridge.ui.coordinators import codex_launch

expected = Path(sys.argv[1])
codex_launch.documents_directory = lambda: expected.parents[2]
result = codex_launch.prepare_launch("A", "1" * 32, "新名称")
assert result.directory == expected
"""
    subprocess.run([sys.executable, "-IB", "-c", script, str(directory)], check=True, timeout=20)


def test_unrelated_folder_and_file_cannot_be_claimed_even_with_different_case(projects):
    occupied = projects / "TransBridge-Skyrim"
    occupied.mkdir(parents=True)
    note = occupied / "说明.md"
    note.write_text("原始资料", encoding="utf-8")
    other = projects / "TRANSBRIDGE-SKYRIM (2)"
    other.write_bytes(b"untouched")
    assert _open("first", "skyrim") == projects / "TransBridge-skyrim (3)"
    assert list(occupied.iterdir()) == [note] and note.read_text(encoding="utf-8") == "原始资料"
    assert other.read_bytes() == b"untouched"


def test_replacing_a_workspace_with_an_unrelated_folder_does_not_grant_access(projects):
    directory = _open("A", "超越天际")
    backup = directory.rename(projects / "原工作区备份")
    directory.mkdir()
    assert _open("A", "超越天际") == projects / "TransBridge-超越天际 (2)"
    assert not list(directory.iterdir())
    assert (backup / "scripts").is_dir()


@pytest.mark.parametrize("name", ["..", "CON.txt", 'A:B/..\\C*?"<>|\x01.  ', "超越天际🏔" * 100])
def test_workspace_is_one_valid_windows_component(projects, name):
    directory = _open("project", name)
    assert directory.resolve().parent == projects.resolve()
    assert directory.name.startswith("TransBridge-")
    assert directory.name and directory.name == directory.name.rstrip(" .")
    assert directory.name.partition(".")[0].casefold() != "con"
    assert all(ord(char) >= 32 and char not in '<>:"/\\|?*' for char in directory.name)
    assert len(directory.name.encode("utf-16-le")) <= 510
    assert (directory / "scripts").is_dir()
    assert _open("project", name) == directory


def test_first_open_copies_old_material_once_and_preserves_user_edits(projects, tmp_path):
    old = _legacy(tmp_path, "id-旧")
    files = ("scripts/工具/检查.py", "knowledge/专名.md", "guides/sdk-1/API.md")
    for relative in files:
        path = old / relative
        path.parent.mkdir(parents=True)
        path.write_text("个人内容", encoding="utf-8")

    directory = _open("id-旧", "超越天际")
    assert directory == projects / "TransBridge-超越天际"
    for relative in files:
        assert (directory / relative).read_text(encoding="utf-8") == "个人内容"
        (directory / relative).write_text("已更新", encoding="utf-8")
    (old / "scripts/后来添加.py").touch()
    assert _open("id-旧", "改名后") == directory
    assert not (directory / "scripts/后来添加.py").exists()
    for relative in files:
        assert (directory / relative).read_text(encoding="utf-8") == "已更新"
        assert (old / relative).read_text(encoding="utf-8") == "个人内容"


@pytest.mark.parametrize("linked_root", [True, False], ids=["legacy-root", "nested-knowledge"])
def test_legacy_directory_link_cannot_copy_external_files_or_prevent_retry(projects, tmp_path, linked_root):
    external = tmp_path / "外部"
    external.mkdir()
    (external / "private.txt").write_bytes(b"private")
    old = _legacy(tmp_path, "id")
    link = old if linked_root else old / "knowledge/linked"
    link.parent.mkdir(parents=True)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(external), str(link))
    else:
        link.symlink_to(external, target_is_directory=True)
    try:
        with pytest.raises(ValueError):
            _open("id", "工程")
        assert not list(projects.rglob("private.txt"))
    finally:
        if link.is_junction():
            link.rmdir()
        elif link.is_symlink():
            link.unlink()
    assert (external / "private.txt").read_bytes() == b"private"
    (old / "knowledge").mkdir(parents=True, exist_ok=True)
    (old / "knowledge/notes.md").write_bytes(b"keep")
    assert _open("id", "工程") == projects / "TransBridge-工程"
    assert (projects / "TransBridge-工程/knowledge/notes.md").read_bytes() == b"keep"


def test_concurrent_windows_share_only_their_own_project(projects):
    ready = Barrier(4, timeout=10)

    def launch(project_id):
        ready.wait()
        return _open(project_id, "同名")

    with ThreadPoolExecutor(max_workers=4) as pool:
        a, b, again_a, again_b = pool.map(launch, ("a", "b", "a", "b"))
    assert (a, b) == (again_a, again_b)
    assert {a, b} == {projects / "TransBridge-同名", projects / "TransBridge-同名 (2)"}
