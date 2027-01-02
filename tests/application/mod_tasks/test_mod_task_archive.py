"""Exercise the Codex archive actions with local files only."""

from dataclasses import replace
import json
import os
from pathlib import Path
from time import monotonic, sleep
from zipfile import ZipFile

import pytest

from transbridge.application.mod_tasks import archive as archive_actions, catalog
from transbridge.application.mod_tasks.archive import ACTIONS, execute
from transbridge.application.mod_tasks.paths import absolute_path
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import TaskError


class _Run:
    stopped = False

    def __init__(self):
        self.results = {}

    def previous(self, task_id, *allowed):
        assert f"archive.{task_id}" in allowed
        return self.results[task_id]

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
        self.results[operation] = result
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
    for key in ("changed", "hash_reprocessed", "hash_reused", "removed", "unchanged"):
        assert run.call("page", task_id="diff", category=key)["rows"] == diff[key]


def test_pack_infers_7z_but_rejects_mismatched_or_unknown_formats(tmp_path):
    run = _Run()
    root = tmp_path / "source"
    root.mkdir()
    (root / "sample").write_bytes(b"test")
    path = tmp_path / "example.7Z"
    run.call("pack", src_dir=root, archive_path=path)
    assert path.read_bytes().startswith(b"7z")
    for name, options in (("bad.7z", {"fmt": "zip"}), ("bad.rar", {}), ("missing", {})):
        target = tmp_path / name
        with pytest.raises(TaskError) as error:
            run.call("pack", src_dir=root, archive_path=target, **options)
        assert error.value.code == "ARCHIVE_FORMAT_MISMATCH" and not target.exists()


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
    (new / names[-1]).unlink()
    for task_id, result, key in [("diff", diff, "added"), ("filter", preview, "kept")]:
        assert result["truncated"] and result["summary"][key] == len(names)
        assert 0 < len(result[key]) < len(names)
        assert result[key] == names[: len(result[key])]
        params = dict(task_id=task_id, category=key)
        first = run.call("page", **params, limit=200)
        assert first == {"rows": names[:200], "total": 250, "next_offset": 200}
        last = run.call("page", **params, offset=first["next_offset"])
        assert last == {"rows": names[200:], "total": 250, "next_offset": None}
        assert run.call("page", **params, offset=250) == {"rows": [], "total": 250, "next_offset": None}


def test_long_unicode_names_are_paged_whole_without_exceeding_response_budget():
    run = _Run()
    prefix = ("图" * 200 + "/") * 5
    names = [f"{prefix}{index}.dds" for index in range(200)]
    preview = run.call("filter", files=names)
    assert preview["truncated"] and preview["stripped"] == names[:4]
    params = dict(task_id="filter", category="stripped", limit=200)
    first = run.call("page", **params)
    assert 0 < first["next_offset"] < 200
    last = run.call("page", **params, offset=first["next_offset"])
    assert first["rows"] + last["rows"] == names and last["next_offset"] is None
    with pytest.raises(TaskError) as error:
        run.call("page", task_id="filter", category="added")
    assert error.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize(
    "bad", [{"limit": 0}, {"limit": 201}, {"offset": -1}, {"category": "summary"}, {"task_id": ""}]
)
def test_page_parameters_checked_by_catalog(bad):
    assert not ACTIONS["archive.page"].write
    with pytest.raises(TaskError) as error:
        catalog.validate("archive.page", {"task_id": "id", "category": "removed", **bad})
    assert error.value.code == "INVALID_ARGUMENT"


def test_archive_page_uses_only_current_live_preview(monkeypatch):
    monkeypatch.setattr("transbridge.application.mod_tasks.queue._MAX_PREVIEWS", 1)
    queue = TaskQueue()
    scope = Scope(("workbench", "one"), ("project", "version"), 5, None, 2)

    def submit(identifier, action, params, owner=scope):
        run = _Run()
        run.previous = lambda task_id, *allowed: queue.previous(owner, task_id, allowed)
        queue.start(Job(owner, identifier, f"archive.{action}"), params, lambda _: run, run.check)
        deadline = monotonic() + 5.0
        while (job := queue.status(owner, identifier))["status"] == "running":
            assert monotonic() < deadline
            sleep(0.005)
        return job

    try:
        files = [f"{index}.esp" for index in range(55)]
        preview = submit("original", "filter", {"files": files})
        assert preview["result"]["kept"] == files[:50]
        query = {"task_id": "original", "category": "kept", "offset": 50}
        for owner in (replace(scope, owner=("workbench", "two")), replace(scope, opened=6), replace(scope, epoch=3)):
            job = submit(f"foreign-{owner}", "page", query, owner)
            assert job["error"]["code"] == "TASK_NOT_FOUND" and job["result"] is None
        assert submit("allowed", "page", query)["result"]["rows"] == files[50:]
        assert submit("wrong", "page", {**query, "task_id": "allowed"})["error"]["code"] == "TASK_NOT_FOUND"
        assert submit("new", "filter", {"files": files})["status"] == "completed"
        assert submit("stale", "page", query)["error"]["code"] == "TASK_NOT_FOUND"
    finally:
        queue.close()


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


@pytest.mark.parametrize("fmt", ["zip", "7z"])
def test_explicit_overwrite_retains_original_and_extract_reuses_empty_directory(tmp_path, fmt):
    run = _Run()
    source = tmp_path / "source"
    source.mkdir()
    payload = source / "file"
    payload.write_bytes(b"old")
    target = tmp_path / f"archive.{fmt}"
    params = dict(src_dir=source, archive_path=target, fmt=fmt, overwrite=True)
    assert "backup_path" not in run.call("pack", **params)
    original = target.read_bytes()
    payload.write_bytes(b"new")
    backup = Path(run.call("pack", **params)["backup_path"])
    assert backup.parent == tmp_path and backup.read_bytes() == original
    empty = tmp_path / "out"
    empty.mkdir()
    assert run.call("extract", archive_path=target, dest_dir=empty, reuse_empty=True)["extracted_count"] == 1
    assert (empty / "file").read_bytes() == b"new"
    with pytest.raises(TaskError) as error:
        run.call("extract", archive_path=target, dest_dir=empty, reuse_empty=True)
    assert error.value.code == "ARCHIVE_DESTINATION_NOT_EMPTY"
    second_backup = Path(run.call("pack", **params)["backup_path"])
    assert second_backup != backup and backup.read_bytes() == original


@pytest.mark.parametrize("cancel", [True, False])
def test_overwrite_rechecks_original_even_with_matching_size_and_timestamp(tmp_path, cancel):
    source = tmp_path / "source"
    source.mkdir()
    (source / "file").write_bytes(b"test")
    target = tmp_path / "target.zip"
    target.write_bytes(b"old")
    stat = target.stat()
    run = _Run()

    def intervene(_text):
        if cancel:
            run.stopped = True
        else:
            target.write_bytes(b"new")
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    run.progress = intervene
    with pytest.raises(TaskError) as error:
        run.call("pack", src_dir=source, archive_path=target, overwrite=True)
    assert error.value.code == ("CANCELLED" if cancel else "ARCHIVE_CHANGED")
    assert target.read_bytes() == (b"old" if cancel else b"new")
    assert set(tmp_path.iterdir()) == {source, target}


def test_overwrite_rechecks_target_after_backup_publication(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    target = tmp_path / "target.zip"
    target.write_bytes(b"old")
    publish = archive_actions._publish_new

    def concurrent_write(staged, destination):
        publish(staged, destination)
        target.write_bytes(b"new archive from another writer")

    monkeypatch.setattr(archive_actions, "_publish_new", concurrent_write)
    with pytest.raises(TaskError) as error:
        _Run().call("pack", src_dir=source, archive_path=target, overwrite=True)
    assert error.value.code == "ARCHIVE_CHANGED"
    assert target.read_bytes() == b"new archive from another writer"
    (backup,) = tmp_path.glob("*.bak")
    assert backup.read_bytes() == b"old" and str(backup) in error.value.message


def test_backup_failure_prevents_replacement(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    target = tmp_path / "target.zip"
    target.write_bytes(b"old")

    def cannot_copy(path, saved):
        saved.write_bytes(b"partial")
        raise OSError("no space")

    monkeypatch.setattr(archive_actions.shutil, "copy2", cannot_copy)
    with pytest.raises(TaskError) as error:
        _Run().call("pack", src_dir=source, archive_path=target, overwrite=True)
    assert error.value.code == "ARCHIVE_FILE_ERROR"
    assert target.read_bytes() == b"old"
    assert set(tmp_path.iterdir()) == {source, target}


def test_extraction_never_overwrites_a_concurrent_file_in_empty_directory(tmp_path):
    source = tmp_path / "archive.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("payload", "archive")
    empty = tmp_path / "output"
    empty.mkdir()
    run = _Run()
    run.progress = lambda _: (empty / "payload").write_text("other")
    with pytest.raises(TaskError):
        run.call("extract", archive_path=source, dest_dir=empty, reuse_empty=True)
    assert (empty / "payload").read_text() == "other"
    assert set(tmp_path.iterdir()) == {source, empty}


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
