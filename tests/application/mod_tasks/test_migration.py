# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline assistant and Codex source updates against a real three-variant project."""

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tests.application.projects import test_nexus_source_update as project
from transbridge.application.io import Stage
from transbridge.application.mod_tasks.migration import execute
from transbridge.application.mod_tasks.nexus import Downloaded
from transbridge.application.mod_tasks.types import Result, TaskError
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, Selection
from transbridge.application.projects.nexus_binding import project_nexus_binding
from transbridge.persistence.project_store.history import ProjectHistory
from transbridge.persistence.project_store.source_updates import ProjectSourceRevisionStore

services = project.services
tracked = project.tracked


class _Run:
    def __init__(self, services, tracked, root):
        request, self.path, self.ref, self.pairs, evidence = tracked
        self.store = ProjectSourceRevisionStore(services.projects)
        self.before = self.store.read(self.ref)
        self.project_id = self.ref.identity.value
        self.variant_id = services.project_lifecycle.active.formal_variant_ref.identity.value
        self.request = replace(request, project_id=self.project_id, variant_id=self.variant_id)
        self.ctx = SimpleNamespace(
            active_version_identity=(self.project_id, self.variant_id),
            project_open_generation=1,
            nexus_binding=project_nexus_binding(self.before.project),
            dirty=False,
            project_opening=False,
            project_view_failed=False,
        )
        self.generation = 1
        self.nexus = SimpleNamespace(
            config=SimpleNamespace(is_current=lambda generation: generation == self.generation)
        )
        self.use_cases = SimpleNamespace(
            resolve={"project_source_updates": services.project_source_updates}.__getitem__
        )
        self.migration = SimpleNamespace(save=lambda run: True, commit=self._commit)
        self.cancel_requested = False
        self.output = root / "sources"
        self.archive = root / "original.zip"
        version = FileVersion(evidence.file_id, evidence.version_id, evidence.version)
        page = ModPage(evidence.page_id, evidence.mod_id, "原版")
        self.selection = Selection(page, ModFile(evidence.mod_id, evidence.file_id, "主文件"), (version,), version)
        self.results = {"lookup": ("nexus.lookup", Result({}, self.selection))}
        self.consumed = set()
        self.package()

    def package(self, *, duplicate=False, missing=False):
        with ZipFile(self.archive, "w") as archive:
            for _, path in self.pairs:
                name = Path(path).name
                if missing and name == "patch.esp":
                    continue
                archive.write(path, f"Data/{name}")
                if duplicate and name == "main.esp":
                    archive.write(path, f"Optional/{name}")
        self.results["download"] = ("nexus.download", Result({}, Downloaded(self.archive, self.selection)))

    def _commit(self, run, operation, *, before_begin):
        before_begin(self.ctx)
        return operation(), True

    def ui(self, callback):
        return callback(self.ctx)

    def check(self):
        if self.cancelled():
            raise TaskError("CANCELLED", "任务已取消。")

    def cancelled(self):
        return self.cancel_requested

    def migration_cancelled(self):
        return not self.nexus.config.is_current(self.generation)

    def progress(self, text):
        pass

    def previous(self, task_id, *allowed):
        if task_id in self.consumed:
            raise TaskError("TASK_CONSUMED", "预览已使用。")
        action, result = self.results[task_id]
        assert action in allowed
        return result

    def consume(self, task_id, *allowed):
        result = self.previous(task_id, *allowed)
        self.consumed.add(task_id)
        return result

    def preview(self, **params):
        self.id = "preview"
        params = params or {"download_task_id": "download", "output_dir": str(self.output)}
        result = execute(self, "nexus.preview_migration", params)
        self.consumed.discard(self.id)
        self.results[self.id] = ("nexus.preview_migration", result)
        return json.loads(json.dumps(result.data))

    def migrate(self):
        self.id = "commit"
        result = execute(self, "nexus.migrate", {"preview_task_id": "preview", "confirmed": True})
        return json.loads(json.dumps(result.data))


@pytest.fixture
def run(services, tracked, tmp_path):
    return _Run(services, tracked, tmp_path)


def test_download_preview_and_commit_update_all_variants_only_once(run, services):
    preview = run.preview()
    assert preview["status"] == "ready" and preview["variant_count"] == 3
    assert sorted((item["changed"], item["added"]) for item in preview["differences"]) == [(0, 1), (1, 0)]
    assert run.store.read(run.ref) == run.before
    result = run.migrate()
    assert result["status"] == "committed" and result["refreshed"] is True
    assert result["backup_path"].startswith("project-snapshot:")
    after = run.store.read(run.ref)
    assert project._versions(after.project) == ["101", "101"]
    assert len(after.variants) == 3
    for variant in after.variants:
        assert len(variant.entries) == 4
        assert sum(entry.stage == Stage.QUESTIONABLE and entry.translation == "译文" for entry in variant.entries) == 1
        assert len(ProjectHistory(services.projects).list(variant.ref)) == 1
    targets = services.project_source_updates.list_sources(run.path, run.request).value
    assert all(Path(item.location).is_relative_to(run.output) and Path(item.location).is_file() for item in targets)
    with pytest.raises(TaskError):
        run.migrate()
    assert run.store.read(run.ref) == after


@pytest.mark.parametrize("reason", ["input", "binding", "reopened", "account", "dirty", "discarded", "cancelled"])
def test_stale_preview_cannot_change_sources_adaptation_or_snapshots(run, services, reason):
    run.preview()
    if reason == "input":
        next(run.output.rglob("patch.esp")).write_bytes(b"replaced after preview")
    elif reason == "binding":
        run.ctx.nexus_binding = None
    elif reason == "reopened":
        run.ctx.project_open_generation += 1
    elif reason == "account":
        run.generation += 1
    elif reason == "dirty":
        run.ctx.dirty = True
    elif reason == "discarded":
        run.results["preview"][1].cleanup()
    else:
        run.cancel_requested = True
    with pytest.raises(TaskError):
        run.migrate()
    assert run.store.read(run.ref) == run.before
    assert all(not ProjectHistory(services.projects).list(variant.ref) for variant in run.before.variants)


@pytest.mark.parametrize("manual", [False, True])
def test_manual_archive_or_duplicate_members_require_complete_listed_choices(run, manual):
    if manual:
        review = run.preview(selection_task_id="lookup", archive_path=str(run.archive), output_dir=str(run.output))
    else:
        run.package(duplicate=True)
        review = run.preview()
        assert review["ambiguous"]
    assert review["status"] == "needs_confirmation"
    assert review["manual_archive"] is manual
    with pytest.raises(TaskError):
        run.migrate()
    choices = {row["source_id"]: row["member"] for row in review["candidates"] if row["member"].startswith("Data/")}
    wrong = {**choices, next(iter(choices)): "../unlisted.esp"}
    with pytest.raises(TaskError):
        run.preview(mapping_task_id="preview", choices=wrong, confirmed=True)
    assert run.store.read(run.ref) == run.before
    preview = run.preview(mapping_task_id="preview", choices=choices, confirmed=True)
    assert preview["variant_count"] == 3
    run.migrate()
    assert project._versions(run.store.read(run.ref).project) == ["101", "101"]


def test_missing_plugin_blocks_the_whole_archive(run):
    run.package(missing=True)
    review = run.preview()
    assert review["status"] == "missing_sources" and review["missing"]
    with pytest.raises(TaskError):
        run.migrate()
    assert run.store.read(run.ref) == run.before


def test_replaced_download_never_becomes_a_verified_package(run):
    run.archive.write_bytes(b"other file")
    with pytest.raises(TaskError) as error:
        run.preview()
    assert error.value.code == "DOWNLOAD_CHANGED"
    assert not run.output.exists()
    assert run.store.read(run.ref) == run.before


def test_cancel_after_prepare_releases_the_queued_source_update(run, services, monkeypatch):
    service = services.project_source_updates
    prepare = service.prepare_batch
    tokens = []

    def cancel(*args, **kwargs):
        result = prepare(*args, **kwargs)
        tokens.append(result.value.token)
        run.cancel_requested = True
        return result

    monkeypatch.setattr(service, "prepare_batch", cancel)
    with pytest.raises(TaskError) as error:
        run.preview()
    assert error.value.code == "CANCELLED"
    assert not service.commit(tokens[0], run.request).is_success
    assert run.store.read(run.ref) == run.before


def test_unconfirmed_preview_cannot_commit(run):
    run.preview()
    with pytest.raises(TaskError):
        execute(run, "nexus.migrate", {"preview_task_id": "preview", "confirmed": False})
    assert run.store.read(run.ref) == run.before


def test_local_source_update_preserves_translations_without_claiming_an_upstream_version(run):
    source_id, path = next(pair for pair in run.pairs if Path(pair[1]).name == "main.esp")
    preview = run.preview(source_id=source_id, replacement_path=path)
    assert len(preview["differences"]) == 1 and preview["differences"][0]["changed"] == 1
    run.migrate()
    after = run.store.read(run.ref)
    assert project._versions(after.project) == []
    for variant in after.variants:
        assert any(entry.stage == Stage.QUESTIONABLE and entry.translation == "译文" for entry in variant.entries)
