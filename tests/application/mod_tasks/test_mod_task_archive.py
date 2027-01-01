"""Exercise the Codex archive actions with local files only."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from transbridge.application.mod_tasks.archive import ACTIONS, execute
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.types import TaskError


class _Run:
    stopped = False

    def check(self):
        if self.stopped:
            raise TaskError("CANCELLED", "任务已取消。")

    def cancelled(self):
        return self.stopped

    def progress(self, text):
        pass

    def call(self, operation, **params):
        params = {name: str(value) if isinstance(value, Path) else value for name, value in params.items()}
        result = execute(self, f"archive.{operation}", params)
        return json.loads(json.dumps(result.data))


@pytest.mark.parametrize("fmt", ["zip", "7z"])
def test_round_trip_and_compare_extracted_trees(tmp_path, fmt):
    run = _Run()
    root = tmp_path / "source"
    (root / "fomod").mkdir(parents=True)
    (root / "fomod" / "ModuleConfig.xml").write_text("<config/>")
    (root / "textures.bsa").write_bytes(b"old")
    path = tmp_path / f"pack.{fmt}"
    packed = run.call("pack", src_dir=root, archive_path=path, fmt=fmt)
    assert Path(packed["archive_path"]) == path
    unpacked = tmp_path / "unpacked"
    result = run.call("extract", archive_path=path, dest_dir=unpacked)
    assert Path(result["dest_dir"]) == unpacked and result["extracted_count"] == 2
    assert (unpacked / "textures.bsa").read_bytes() == b"old"
    (unpacked / "textures.bsa").write_bytes(b"new")
    (unpacked / "added.txt").write_text("only in new")
    (root / "removed.txt").write_text("only in old")
    diff = run.call("diff", old_dir=root, new_dir=unpacked)
    assert diff["summary"] == {"added": 1, "changed": 1, "removed": 1, "unchanged": 1}
    assert diff["added"] == ["added.txt"] and diff["removed"] == ["removed.txt"]
    assert diff["changed"] == diff["hash_reprocessed"] == ["textures.bsa"]
    assert diff["unchanged"] == ["fomod/ModuleConfig.xml"] and not diff["truncated"]


def test_filter_honors_installer_image_references_and_rules(tmp_path):
    assert not ACTIONS["archive.filter"].write and not ACTIONS["archive.diff"].write
    assert set(ACTIONS["archive.filter"].inputs) == {"fomod_dir", "rules_json"}
    root = tmp_path / "installer"
    (root / "fomod").mkdir(parents=True)
    xml = root / "fomod" / "ModuleConfig.xml"
    xml.write_text(r'<config><moduleImage path="Textures\Banner.png"/></config>')
    rules = tmp_path / "rules.json"
    rules.write_text('{"scope":"xml"}')
    files = ["fomod/ModuleConfig.xml", "textures/banner.png", "textures/unused.png", "sample.esp"]
    run = _Run()
    assert run.call("filter", files=files)["stripped"] == files[1:3]
    preview = run.call("filter", files=files, fomod_dir=root, rules_json=rules)
    assert preview["kept"] == files[:2] and preview["stripped"] == files[2:]
    xml.write_text("<invalid")
    with pytest.raises(TaskError) as error:
        run.call("filter", files=files, fomod_dir=root)
    assert error.value.code == "FOMOD_XML_PARSE_FAILED"


def test_preview_preserves_totals_without_returning_unbounded_lists(tmp_path):
    run = _Run()
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    names = [f"addon-{index:04}.esp" for index in range(250)]
    for name in names:
        (new / name).touch()
    diff = run.call("diff", old_dir=old, new_dir=new)
    preview = run.call("filter", files=names)
    for result, key in [(diff, "added"), (preview, "kept")]:
        assert result["truncated"] and result["summary"][key] == len(names)
        assert 0 < len(result[key]) < len(names)
        assert result[key] == names[: len(result[key])]


def test_reject_unsafe_members_in_archives_and_filter_inputs(tmp_path):
    source = tmp_path / "bad.zip"
    destination = tmp_path / "unpacked"
    with ZipFile(source, "w") as archive:
        archive.writestr("../outside", "unsafe")
    run = _Run()
    with pytest.raises(TaskError) as error:
        run.call("extract", archive_path=source, dest_dir=destination)
    assert error.value.code == "ARCHIVE_PATH_UNSAFE"
    assert not destination.exists() and not (tmp_path / "outside").exists()
    with pytest.raises(TaskError) as error:
        run.call("filter", files=[r"..\outside"])
    assert error.value.code == "ARCHIVE_PATH_UNSAFE"


def test_new_outputs_only_and_no_pack_inside_source(tmp_path):
    run = _Run()
    root = tmp_path / "source"
    root.mkdir()
    path = tmp_path / "existing.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("payload", "keep me")
    original = path.read_bytes()
    with pytest.raises(TaskError):
        run.call("extract", archive_path=path, dest_dir=root)
    assert not list(root.iterdir())
    with pytest.raises(TaskError):
        run.call("pack", src_dir=root, archive_path=path)
    assert path.read_bytes() == original
    with pytest.raises(TaskError):
        run.call("pack", src_dir=root, archive_path=root / "self.zip")
    assert not list(root.iterdir())


def test_diff_cannot_expand_scope_to_parent_fomod_root(tmp_path):
    (tmp_path / "fomod").mkdir()
    directory = tmp_path / "nested"
    directory.mkdir()
    with pytest.raises(TaskError):
        _Run().call("diff", old_dir=directory, new_dir=directory)


def test_task_paths_are_explicit_and_never_resolve_ambiguous_names(tmp_path):
    new = tmp_path / "new" / "本地包.zip"
    assert absolute_path(str(new)) == new
    assert not new.parent.exists()
    for path in [Path("relative"), tmp_path / ".." / "outside", tmp_path / "nul.xml", tmp_path / "archive:stream"]:
        with pytest.raises(TaskError) as error:
            absolute_path(path)
        assert error.value.code == "PATH_UNSAFE"


def test_linked_metadata_and_directory_members_are_not_followed(tmp_path, monkeypatch):
    root = tmp_path / "source"
    linked = root / "fomod"
    linked.mkdir(parents=True)
    (linked / "info.xml").write_text("<fomod/>")
    monkeypatch.setattr(Path, "is_junction", lambda path: path == linked)
    for action, params in [
        ("filter", {"files": ["fomod/info.xml"], "fomod_dir": root}),
        ("pack", {"src_dir": root, "archive_path": tmp_path / "new.zip"}),
        ("diff", {"old_dir": root, "new_dir": root}),
    ]:
        with pytest.raises(TaskError) as error:
            _Run().call(action, **params)
        assert error.value.code == "PATH_LINK"
    assert not (tmp_path / "new.zip").exists()


def test_concurrent_file_created_during_packing_survives(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_text("text")
    target = tmp_path / "new.zip"
    run = _Run()
    run.progress = lambda _text: target.write_bytes(b"other writer")
    with pytest.raises(TaskError) as error:
        run.call("pack", src_dir=source, archive_path=target)
    assert error.value.code == "ARCHIVE_DESTINATION_EXISTS"
    assert target.read_bytes() == b"other writer"
    assert set(tmp_path.iterdir()) == {source, target}


@pytest.mark.parametrize("operation", ["extract", "pack"])
def test_cancel_before_publication_leaves_no_output(tmp_path, operation):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_text("text")
    path = tmp_path / "source.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("file", "text")
    run = _Run()

    def cancel(_text):
        run.stopped = True

    run.progress = cancel
    with pytest.raises(TaskError):
        if operation == "pack":
            run.call("pack", src_dir=source, archive_path=tmp_path / "new.zip")
        else:
            run.call("extract", archive_path=path, dest_dir=tmp_path / "unpacked")
    assert set(tmp_path.iterdir()) == {source, path}
