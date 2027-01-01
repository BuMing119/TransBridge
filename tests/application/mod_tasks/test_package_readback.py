"""Verify offline package actions against real files and the Nexus release inspector."""

import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sse_plugin_interface.flags import RecordFlags

from tests.bsa_fixtures import write_bsa
from tests.plugin_fixtures import write_plugin
from transbridge.application.mod_tasks import package
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.nexus.release_archive import inspect_archive
from transbridge.parser.localized_string_records import encode_chunk, render


class _Run:
    project_id = "current-project"
    variant_id = "current-variant"

    def __init__(self):
        self.results = {}
        self.cancel = False

    def call(self, action, **params):
        self.id = uuid4().hex
        result = package.execute(self, action, params)
        self.results[self.id] = (action, result)
        return self.id, json.loads(json.dumps(result.data))

    def previous(self, task_id, *allowed_actions):
        action, result = self.results[task_id]
        if action not in allowed_actions:
            raise TaskError("INVALID_TASK", "任务类型不符")
        return result

    def check(self):
        pass

    def cancelled(self):
        return self.cancel

    def progress(self, text):
        pass


@pytest.mark.parametrize("dsd", [False, True])
def test_selected_files_only_and_verified_handoff(tmp_path, dsd):
    run = _Run()
    plugin = write_plugin(tmp_path / "Patch.esp", [(0x812, "Guard", "守卫")])
    patch = tmp_path / "译文.json"
    records = [{"form_id": "0x812|Base.esm", "type": "NPC_ FULL", "string": "守卫"}]
    patch.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    write_plugin(tmp_path / "旧版本.esp", [(0x812, "Guard", "卫兵")])
    (tmp_path / "credentials.json").write_text("{}")
    target = tmp_path / "汉化.zip"
    selected = patch if dsd else plugin
    expected = f"SKSE/Plugins/DynamicStringDistributor/Patch.esp/{patch.name}" if dsd else plugin.name
    options = {"plugin_name": plugin.name} if dsd else {}
    preview_id, preview = run.call("nexus.preview_package", paths=[str(selected)], **options)
    assert preview["members"] == [expected]
    assert not target.exists()
    with pytest.raises(TaskError):
        package.packaged_archive(run, preview_id)

    task_id, result = run.call("nexus.package", preview_task_id=preview_id, output_path=str(target))
    assert Path(result["output_path"]) == target
    with ZipFile(target) as archive:
        assert [item.filename for item in archive.infolist() if not item.is_dir()] == [expected]
        assert archive.read(expected) == selected.read_bytes()

    path, digest = package.packaged_archive(run, task_id)
    assert Path(path) == target
    assert digest == inspect_archive(path, required=(expected,)).sha256


@pytest.mark.parametrize("changed", [False, True])
def test_existing_archive_survives_conflict_or_same_size_input_change(tmp_path, changed):
    run = _Run()
    source = write_plugin(tmp_path / "Guard.esp", [(0x812, "Guard", "守卫")])
    target = tmp_path / "汉化.zip"
    with ZipFile(target, "w") as archive:
        archive.writestr(source.name, source.read_bytes())
    original = target.read_bytes()
    preview_id, _ = run.call("nexus.preview_package", paths=[str(source)])
    params = {"preview_task_id": preview_id, "output_path": str(target)}
    if changed:
        write_plugin(source, [(0x812, "Guard", "卫兵")])
        params["overwrite"] = True
    with pytest.raises(TaskError):
        run.call("nexus.package", **params)
    assert target.read_bytes() == original

    fresh_id, _ = run.call("nexus.preview_package", paths=[str(source)])
    run.call("nexus.package", preview_task_id=fresh_id, output_path=str(target), overwrite=True)
    with ZipFile(target) as archive:
        assert archive.read(source.name) == source.read_bytes()


@pytest.mark.parametrize("packed", [False, True])
def test_localized_plugin_needs_explicit_companion(tmp_path, packed):
    run = _Run()
    plugin = write_plugin(tmp_path / "Demo.esp", [])
    content = bytearray(plugin.read_bytes())
    content[8:12] = int(RecordFlags.Localized).to_bytes(4, "little")
    plugin.write_bytes(content)
    strings = tmp_path / "Demo_English.strings"
    strings.write_bytes(render([(1, encode_chunk("守卫", "utf-8", False))]))
    relative = f"Strings/{strings.name}"
    resource = write_bsa(tmp_path / "Demo.bsa", {relative: strings.read_bytes()}) if packed else strings
    with pytest.raises(TaskError, match="缺少配套文件"):
        run.call("nexus.preview_package", paths=[str(plugin)])
    _, preview = run.call("nexus.preview_package", paths=[str(plugin), str(resource)])
    assert preview["members"] == [plugin.name, resource.name if packed else relative]
    assert preview["size_bytes"] == plugin.stat().st_size + resource.stat().st_size


def test_no_directory_sweep_or_guessed_plugin_name(tmp_path):
    run = _Run()
    write_plugin(tmp_path / "Demo.esp", [])
    with pytest.raises(TaskError, match="目录"):
        run.call("nexus.preview_package", paths=[str(tmp_path)])
    with pytest.raises(TaskError, match="插件文件名"):
        run.call("nexus.preview_package", paths=[str(tmp_path / "Demo.json")])


def test_cancel_before_build_preserves_existing_archive(tmp_path):
    run = _Run()
    plugin = write_plugin(tmp_path / "Demo.esp", [])
    preview_id, _ = run.call("nexus.preview_package", paths=[str(plugin)])
    target = tmp_path / "汉化.7z"
    target.write_bytes(b"old")
    run.cancel = True
    with pytest.raises(TaskError, match="取消"):
        run.call("nexus.package", preview_task_id=preview_id, output_path=str(target), overwrite=True)
    assert target.read_bytes() == b"old"
