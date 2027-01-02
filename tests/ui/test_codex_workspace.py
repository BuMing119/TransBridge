# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One Codex workspace survives repeated launches without mixing project-specific contents."""

from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
from threading import Barrier
from uuid import uuid4

from PyQt6.QtCore import QSettings
import pytest

from transbridge.filesystem_paths import extended_path
from transbridge.ui.coordinators import agent_setup, agent_workspace, codex_launch
from transbridge.ui.coordinators.agent_guides import install_instructions
from transbridge.ui.coordinators.agent_workspace import (
    ensure_project_knowledge,
    initialized_workspace,
    project_knowledge_path,
    project_workspace,
)


@pytest.fixture
def projects(tmp_path, monkeypatch):
    documents = tmp_path / "重定向的文档"
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: documents)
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


def _references(directory, project_id):
    return directory / "knowledge" / f"project-{project_id.encode().hex()}"


def test_preinstalled_instructions_do_not_grant_access_or_block_first_launch(projects):
    with project_workspace(None) as setup:
        install_instructions(setup.directory)
        instructions = setup.directory / "AGENTS.md"
        original = instructions.read_bytes()
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() is None
    assert not (setup.directory / "guides").exists()
    workspace = _open(None, None)
    assert initialized_workspace() == workspace == instructions.parent
    assert instructions.read_bytes() == original
    assert (workspace / "guides" / "CONNECT.md").is_file()


def test_discovery_requires_a_successful_launch_and_never_initializes_on_its_own(tmp_path, projects, monkeypatch):
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() is None
    assert not list(tmp_path.iterdir())
    ensure_project_knowledge("A")
    workspace = projects / "TransBridge 工作台"
    assert initialized_workspace() is None

    def fail(*args):
        raise OSError("no space")

    with monkeypatch.context() as patch:
        patch.setattr(agent_setup, "_install_guide", fail)
        with pytest.raises(OSError, match="no space"):
            _open(None, None)
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() is None
    assert _open(None, None) == workspace
    known = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")}
    assert initialized_workspace() == workspace
    assert known == {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")}


def test_refresh_repairs_missing_guides_without_launching_or_migrating_projects(projects, tmp_path, monkeypatch):
    workspace = _open(None, None)
    paths = [workspace / name for name in ("guides/CONNECT.md", "AGENTS.md", "guides/sdk-1/check.py")]
    original = {path: path.read_bytes() for path in paths}
    for path in paths:
        path.unlink()
    (workspace / "scripts").rmdir()
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() == workspace == initialized_workspace()
    assert all(path.read_bytes() == content for path, content in original.items())
    assert (workspace / "scripts").is_dir() and not (workspace / "knowledge").exists()
    moved = tmp_path / "new python.exe"
    monkeypatch.setattr(agent_setup, "_interpreter", lambda: moved)
    assert agent_setup.refresh_initialized_workspace() == workspace
    assert str(moved) in paths[0].read_text(encoding="utf-8")
    known = {path: path.stat().st_mtime_ns for path in workspace.rglob("*")}
    assert agent_setup.refresh_initialized_workspace() == workspace
    assert {path: path.stat().st_mtime_ns for path in workspace.rglob("*")} == known


def test_refresh_keeps_custom_guides_and_skips_occupied_versions(projects):
    workspace = _open(None, None)
    root = workspace / "guides"
    (root / "sdk-1/API.md").unlink()
    (root / "sdk-1/check.py").write_bytes(b"edited")
    (workspace / "AGENTS.md").write_bytes(b"personal")
    for index in range(2, 101):
        (root / f"sdk-{index}").write_bytes(b"other")
    assert agent_setup.refresh_initialized_workspace() == workspace
    assert "guides/sdk-101/API.md" in (root / "CONNECT.md").read_text(encoding="utf-8")
    assert not (root / "sdk-1/API.md").exists()
    assert (root / "sdk-1/check.py").read_bytes() == b"edited"
    assert (root / "sdk-2").read_bytes() == b"other"
    assert (workspace / "AGENTS.md").read_bytes() == b"personal"
    (root / "CONNECT.md").write_bytes(b"personal")
    (root / "sdk-101/API.md").write_bytes(b"edited")
    assert agent_setup.refresh_initialized_workspace() == workspace
    assert (root / "CONNECT.md").read_bytes() == b"personal"
    assert (root / "sdk-102/API.md").is_file()


@pytest.mark.parametrize("file", ["AGENTS.md", "guides/CONNECT.md"])
def test_link_substitution_blocks_discovery_and_preserves_outside_file(tmp_path, projects, file):
    workspace = _open(None, None)
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"private")
    path = workspace / file
    path.rename(path.with_suffix(".backup"))
    assert initialized_workspace() is None
    path.hardlink_to(outside)
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() is None
    with pytest.raises(ValueError, match="链接"):
        _open("A", "A")
    assert path.samefile(outside) and outside.read_bytes() == b"private"


def test_empty_launch_then_switch_resolves_only_the_requested_project(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "TransBridge-Skyrim")
    (previous / "notes.md").write_bytes(b"keep")
    workspace = _open(None, None)
    shared = {path: path.read_bytes() for path in workspace.rglob("*") if path.is_file()}
    assert not (workspace / "knowledge").exists()
    for missing in ("", " "):
        with pytest.raises(ValueError, match="缺少标识"):
            ensure_project_knowledge(missing)
    assert not (workspace / "knowledge").exists()
    folder = ensure_project_knowledge("A")
    assert folder == str(_references(workspace, "A").relative_to(workspace))
    copy = workspace / folder / "legacy/notes.md"
    assert copy.read_bytes() == b"keep"
    copy.write_bytes(b"edited")
    second = ensure_project_knowledge("a")
    assert second != folder and not list((workspace / second).iterdir())
    assert ensure_project_knowledge("A") == folder
    assert copy.read_bytes() == b"edited"
    assert (previous / "notes.md").read_bytes() == b"keep"
    assert {path: path.read_bytes() for path in workspace.rglob("*") if path.is_file()} == {**shared, copy: b"edited"}


def test_read_only_lookup_never_allocates_or_migrates_a_folder(tmp_path, projects):
    assert project_knowledge_path("A") is None
    assert not projects.parent.exists() and not (tmp_path / "local").exists()
    old = _record_old_workspace(tmp_path, projects, "A", "A")
    (old / "data.md").write_bytes(b"private")
    workspace = _open(None, None)
    assert project_knowledge_path("A") is None
    assert not (workspace / "knowledge").exists()
    other = ensure_project_knowledge("B")
    known = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")}
    assert project_knowledge_path("A") is None
    assert project_knowledge_path("") is None
    assert project_knowledge_path("B") == other
    assert {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")} == known
    actual = ensure_project_knowledge("A")
    assert project_knowledge_path("A") == actual
    assert (workspace / actual / "legacy/data.md").read_bytes() == b"private"


def test_reference_lookup_rejects_replaced_knowledge_parent(tmp_path, projects):
    directory = _open("A", "A")
    root = directory / "knowledge"
    moved = root.rename(tmp_path / "outside")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(moved), str(root))
    else:
        root.symlink_to(moved, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match="链接"):
            project_knowledge_path("A")
        with pytest.raises(ValueError, match="链接"):
            ensure_project_knowledge("B")
        assert len(list(moved.iterdir())) == 1
    finally:
        if root.is_junction():
            root.rmdir()
        elif root.is_symlink():
            root.unlink()


@pytest.mark.parametrize("old_name", ["超越天际", "TransBridge-超越天际 (2)"])
def test_existing_workspace_is_copied_once_and_keeps_user_material(tmp_path, projects, old_name):
    previous = _record_old_workspace(tmp_path, projects, "A", old_name)
    before = previous.stat()
    files = ("scripts/检查.py", "knowledge/设定.md", "guides/sdk-1/API.md", "AGENTS.md")
    for relative in files:
        path = previous / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("个人资料", encoding="utf-8")

    directory = _open("A", "超越天际")
    assert directory == projects / "TransBridge 工作台"
    assert os.path.samestat(before, previous.stat())
    copied = _references(directory, "A") / "legacy"
    assert all((copied / relative).read_text(encoding="utf-8") == "个人资料" for relative in files)
    assert (directory / "AGENTS.md").read_text(encoding="utf-8").isascii()
    assert not list((directory / "scripts").iterdir())
    (copied / "AGENTS.md").write_bytes(b"edited")
    settings = QSettings(str(_legacy(tmp_path, "A").parent / "workspaces.ini"), QSettings.Format.IniFormat)
    assert settings.value(b"A".hex()) == [previous.name, f"{before.st_dev}:{before.st_ino}"]
    assert _open("A", "工程改名") == directory
    assert (copied / "AGENTS.md").read_bytes() == b"edited"
    assert (previous / "AGENTS.md").read_text(encoding="utf-8") == "个人资料"
    assert set(projects.iterdir()) == {directory, previous}


def test_prefer_registered_documents_over_stale_appdata_and_keep_both(tmp_path, projects):
    old = _legacy(tmp_path, "A")
    old.mkdir(parents=True)
    (old / "notes.md").write_bytes(b"old")
    previous = _record_old_workspace(tmp_path, projects, "A", "TransBridge-Skyrim")
    (previous / "notes.md").write_bytes(b"current")
    directory = _open("A", "New name")
    assert (_references(directory, "A") / "legacy/notes.md").read_bytes() == b"current"
    assert (old / "notes.md").read_bytes() == b"old"
    assert (previous / "notes.md").read_bytes() == b"current"


def test_unrelated_replacement_of_old_workspace_is_not_renamed(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    backup = previous.rename(projects / "原工作区备份")
    previous.mkdir()
    note = previous / "外部文件"
    note.write_bytes(b"unrelated")
    directory = _open("A", "超越天际")
    assert directory == projects / "TransBridge 工作台"
    assert backup.is_dir() and not list(backup.iterdir())
    assert list(previous.iterdir()) == [note] and note.read_bytes() == b"unrelated"
    assert not list(directory.rglob(note.name))


def test_colliding_legacy_scripts_and_material_are_never_combined(tmp_path, projects):
    for key in ("A", "B"):
        previous = _record_old_workspace(tmp_path, projects, key, f"TransBridge-{key}")
        (previous / "scripts").mkdir()
        (previous / "scripts/shared.py").write_text(key)
        directory = _open(key, "同名")
        (directory / "scripts/shared.py").touch()
    assert (directory / "scripts/shared.py").read_text() == ""
    for key in ("A", "B"):
        assert (_references(directory, key) / "legacy/scripts/shared.py").read_text() == key


def test_interrupted_rename_recovers_only_the_original_directory(tmp_path, projects):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    (projects / "TransBridge-超越天际").mkdir()
    renamed = previous.rename(projects / "TransBridge-超越天际 (2)")
    (renamed / "notes.md").write_bytes(b"keep")
    directory = _open("A", "超越天际")
    assert (_references(directory, "A") / "legacy/notes.md").read_bytes() == b"keep"
    assert (renamed / "notes.md").read_bytes() == b"keep"


def test_staging_failure_leaves_the_original_and_no_partial_material(tmp_path, projects, monkeypatch):
    previous = _record_old_workspace(tmp_path, projects, "A", "超越天际")
    (previous / "notes.md").write_bytes(b"keep")

    def blocked(reader, writer):
        writer.write(b"partial")
        raise PermissionError("busy")

    with monkeypatch.context() as patch:
        patch.setattr("transbridge.ui.coordinators.codex_migration.shutil.copyfileobj", blocked)
        with pytest.raises(PermissionError, match="busy"):
            _open("A", "超越天际")
    assert list(projects.rglob("notes.md")) == [previous / "notes.md"]
    assert (_references(_open("A", "超越天际"), "A") / "legacy/notes.md").read_bytes() == b"keep"
    assert (previous / "notes.md").read_bytes() == b"keep"


def test_projects_keep_reference_folders_after_name_collisions_and_renaming(projects):
    original = _open("A", "超越天际")
    assert original == projects / "TransBridge 工作台"
    for project_id in ("A", "a", "C"):
        assert _open(project_id, "超越天际") == original
        (_references(original, project_id) / "notes.md").write_text(project_id)
    for project_id in ("A", "a", "C"):
        assert _open(project_id, "新的工程名") == original
        assert (_references(original, project_id) / "notes.md").read_text() == project_id
    assert len(list((original / "knowledge").iterdir())) == 3


def test_another_process_reuses_the_saved_directory_for_the_same_project(projects):
    directory = _open("A", "超越天际, 特别版")
    script = """
from pathlib import Path
import sys
from transbridge.ui.coordinators import agent_workspace, codex_launch
from transbridge.ui.coordinators.agent_workspace import initialized_workspace

expected = Path(sys.argv[1])
agent_workspace.documents_directory = lambda: expected.parents[2]
assert initialized_workspace() == expected
result = codex_launch.prepare_launch("A", "1" * 32, "新名称")
assert result.directory == expected
"""
    subprocess.run([sys.executable, "-IB", "-c", script, str(directory)], check=True, timeout=20)


def test_unrelated_reference_folder_and_file_are_never_claimed(projects):
    directory = _open("first", "Skyrim")
    occupied = _references(directory, "second")
    occupied.mkdir()
    note = occupied / "说明.md"
    note.write_text("原始资料", encoding="utf-8")
    other = occupied.with_name(f"{occupied.name.upper()} (2)")
    other.write_bytes(b"untouched")
    assert _open("second", "skyrim") == directory
    assert _open("second", "Skyrim") == directory
    assert occupied.with_name(f"{occupied.name} (3)").is_dir()
    assert len(list((directory / "knowledge").iterdir())) == 4
    assert list(occupied.iterdir()) == [note] and note.read_text(encoding="utf-8") == "原始资料"
    assert other.read_bytes() == b"untouched"


def test_replacing_a_workspace_with_an_unrelated_folder_does_not_grant_access(projects):
    directory = _open("A", "超越天际")
    backup = directory.rename(projects / "原工作区备份")
    directory.mkdir()
    assert project_knowledge_path("A") is None
    assert initialized_workspace() is None
    assert agent_setup.refresh_initialized_workspace() is None
    with pytest.raises(ValueError, match="占用"):
        _open("A", "超越天际")
    assert not list(directory.iterdir())
    assert (backup / "scripts").is_dir()


def test_replacing_a_reference_folder_does_not_mix_user_material(projects):
    workspace = _open("A", "A")
    directory = _references(workspace, "A")
    previous = directory.rename(workspace / "knowledge" / "old")
    directory.mkdir()
    (directory / "other.md").write_bytes(b"private")
    assert project_knowledge_path("A") is None
    launch = codex_launch.prepare_launch("A", uuid4().hex, "A")
    fresh = directory.with_name(f"{directory.name} (2)")
    assert str(fresh.relative_to(workspace)) in launch.prompt
    assert project_knowledge_path("A") == str(fresh.relative_to(workspace))
    assert not list(fresh.iterdir()) and not list(previous.iterdir())
    assert (directory / "other.md").read_bytes() == b"private"


def test_mismatched_reference_record_cannot_select_another_project(projects, tmp_path):
    _open("A", "A")
    _open("B", "B")
    settings = QSettings(str(_legacy(tmp_path, "A").parent / "workspaces.ini"), QSettings.Format.IniFormat)
    settings.setValue(f"knowledge/{b'A'.hex()}", settings.value(f"knowledge/{b'B'.hex()}"))
    settings.sync()
    with pytest.raises(ValueError, match="工程标识不符"):
        _open("A", "A")
    with pytest.raises(ValueError, match="工程标识不符"):
        project_knowledge_path("A")


@pytest.mark.parametrize("name", ["..", "CON.txt", 'A:B/..\\C*?"<>|\x01.  ', "超越天际🏔" * 100])
def test_untrusted_names_do_not_change_paths(projects, name):
    directory = _open("../project:CON", name)
    assert directory == projects / "TransBridge 工作台"
    references = _references(directory, "../project:CON")
    assert references.is_dir() and references.resolve().parent == (directory / "knowledge").resolve()
    assert _open("../project:CON", name) == directory


def test_long_project_reference_path_remains_reusable(tmp_path, projects, monkeypatch):
    documents = tmp_path / ("folder" * 22)
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: documents)
    project_id = "x" * 64
    workspace = _open(project_id, "project")
    assert workspace == documents / "TransBridge" / "Codex" / "TransBridge 工作台"
    references = _references(workspace, project_id)
    assert len(str(references)) > 260
    assert extended_path(references).is_dir()
    assert _open(project_id, "renamed") == workspace
    assert [path.name for path in extended_path(workspace / "knowledge", force=True).iterdir()] == [references.name]


def test_first_open_copies_old_material_once_and_preserves_user_edits(projects, tmp_path):
    old = _legacy(tmp_path, "id-旧")
    files = ("scripts/工具/检查.py", "knowledge/专名.md", "guides/sdk-1/API.md")
    for relative in files:
        path = old / relative
        path.parent.mkdir(parents=True)
        path.write_text("个人内容", encoding="utf-8")

    workspace = _open("id-旧", "超越天际")
    directory = _references(workspace, "id-旧") / "legacy"
    for relative in files:
        assert (directory / relative).read_text(encoding="utf-8") == "个人内容"
        (directory / relative).write_text("已更新", encoding="utf-8")
    (old / "scripts/后来添加.py").touch()
    assert _open("id-旧", "改名后") == workspace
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
    workspace = _open("id", "工程")
    assert (_references(workspace, "id") / "legacy/knowledge/notes.md").read_bytes() == b"keep"


def test_concurrent_windows_share_only_the_root_and_guides(projects):
    ready = Barrier(4, timeout=10)

    def launch(project_id):
        ready.wait()
        return _open(project_id, "同名")

    with ThreadPoolExecutor(max_workers=4) as pool:
        a, b, again_a, again_b = pool.map(launch, ("a", "b", "a", "b"))
    assert a == b == again_a == again_b == projects / "TransBridge 工作台"
    assert set((a / "knowledge").iterdir()) == {_references(a, "a"), _references(a, "b")}
    assert set((a / "guides").iterdir()) == {a / "guides/sdk-1", a / "guides/CONNECT.md"}
