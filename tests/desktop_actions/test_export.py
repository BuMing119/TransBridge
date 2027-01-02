"""Guarded file publication from paginated project sources, without an assistant session."""

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.io import FormatId
from transbridge.application.io.operation_write import HydratedWritePreflightService
from transbridge.application.io.publish import ImmediateCommitGuard
from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.queue import Job, Scope
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.projects import ProjectSourceRequest
from transbridge.application.projects.models import TransitionTarget
from transbridge.application.projects.source_extraction import extract_source
from transbridge.application.workbench_api.scopes import Grant
from transbridge.desktop_actions import export
from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer
from transbridge.persistence.project_store.paged_reads import read_workbench_candidate
from transbridge.persistence.project_store.records import WorkspaceProjects
from transbridge.persistence.v2.ids import ProjectId, ProjectRef, VariantId, VariantRef
from transbridge.persistence.v2.variant import VariantEntryState
from transbridge.ui.coordinators.workbench_tasks import WorkbenchRun
from transbridge.ui.project_rows import build_paged_slots


@pytest.fixture
def desk(tmp_path):
    source = tmp_path / "inputs"
    source.mkdir()
    plugin = write_plugin(source / "Greeter.esp", [(0x800, "Name", "Original")])
    xml = source / "Messages.xml"
    xml.write_bytes(Path("tests/contracts/io/fixtures/eet-small.xml").read_bytes())
    native = source / "Native.json"
    native.write_text(
        json.dumps([{"key": f"entry-{i}", "original": str(i), "stage": 0, "translation": ""} for i in range(215)]),
        encoding="utf-8",
    )
    request = RequestContext("codex", project_id="demo", variant_id="main", session_id="window")
    preparer = TranslationIoProjectSourcePreparer()
    sources = tuple(
        extract_source(
            preparer.prepare_source(ProjectSourceRequest(str(path)), request, role="primary", common_options=())
        )
        for path in (plugin, xml, native)
    )
    projects = WorkspaceProjects(tmp_path / "projects")
    project_id, variant_id = ProjectId(request.project_id), VariantId(request.variant_id)
    projects.store_for(project_id).create(project_id, "Demo", variant_id, "Main", sources)
    reader = read_workbench_candidate(
        projects, TransitionTarget(ProjectRef(project_id), VariantRef(variant_id, project_id))
    ).paged_read
    slots = dict(build_paged_slots(reader))
    keys = {slot.label: key for key, slot in slots.items()}
    changes = [VariantEntryState(item.entries[-1].snapshot.entry_key, "Pending", 1) for item in sources]
    revision = reader.token.variant_revision + 1
    for slot in slots.values():
        slot.collection.sync(
            {
                "variant_revision": revision,
                "persisted_project_revision": reader.token.project_revision,
                "persisted_variant_revision": reader.token.variant_revision,
            },
            reader.authority().patched(changes),
            None,
            {},
            None,
        )
    app = SimpleNamespace(
        active_version_identity=("demo", "main"),
        project_revision=reader.token.project_revision,
        variant_revision=revision,
        slots=slots,
        active_key=keys[plugin.name],
        active_slot=slots[keys[plugin.name]],
        collection=slots[keys[plugin.name]].collection,
        project_source_references=projects,
    )

    def dispatch(callback, check):
        check()
        return callback()

    grant = Grant("original", ())
    job = Job(
        Scope(("codex", grant.id), app.active_version_identity, 1, None, grant.epoch), "test", "export.write_back"
    )
    desktop = SimpleNamespace(
        request=request,
        context=app,
        runtime=SimpleNamespace(tasks=None, use_cases=None),
        queue=SimpleNamespace(progress=lambda job, message: None),
        dispatch=SimpleNamespace(call=dispatch),
    )
    run = WorkbenchRun(desktop, SimpleNamespace(grant=grant, require_editable=lambda keys: None), job, None)
    return SimpleNamespace(
        app=app,
        run=run,
        plugin=plugin,
        xml=xml,
        native=native,
        keys=keys,
        output=tmp_path / "output" / "nested",
        grant=grant,
        job=job,
    )


def _export(desk, action="export.write_back", **params):
    handlers = catalog.handlers_for(export)
    catalog.validate(action, params, handlers=handlers)
    data = catalog.execute(desk.run, action, params, handlers=handlers).data
    return json.loads(json.dumps(data))


def test_native_batch_uses_full_pending_sources_and_reports_partial_publication(desk):
    desk.output.mkdir(parents=True)
    existing = desk.output / desk.plugin.name
    existing.write_bytes(b"existing")
    result = _export(desk, target="auto", output_dir=str(desk.output), source_keys=list(desk.keys.values()))
    assert result["outcome"] == "partial"
    outcomes = {item["source_key"]: item["status"] for item in result["outcomes"]}
    assert outcomes == {
        desk.keys[desk.plugin.name]: "failed",
        desk.keys[desk.xml.name]: "succeeded",
        desk.keys[desk.native.name]: "succeeded",
    }
    assert existing.read_bytes() == b"existing"
    assert b"Pending" in (desk.output / desk.xml.name).read_bytes()
    rows = json.loads((desk.output / desk.native.name).read_text(encoding="utf-8"))
    assert len(rows) == 215 and rows[-1]["translation"] == "Pending"
    assert desk.app.active_key == desk.keys[desk.plugin.name]


def test_original_requires_explicit_overwrite_and_retains_a_verified_backup(desk):
    before = desk.plugin.read_bytes()
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", destination_mode="original")
    assert error.value.code == "OVERWRITE_CONFIRMED" and desk.plugin.read_bytes() == before
    result = _export(desk, target="esp", destination_mode="original", overwrite=True)
    assert result["outcome"] == "completed" and result["artifacts"] == [str(desk.plugin)]
    assert Path(result["backup_path"]).read_bytes() == before and b"Pending" in desk.plugin.read_bytes()


@pytest.mark.parametrize("change", ["edit", "switch"])
def test_recheck_at_replace_preserves_the_original_when_the_workbench_changes(desk, monkeypatch, change):
    commit = ImmediateCommitGuard.commit

    def edit(self, *args):
        if change == "edit":
            desk.app.variant_revision += 1
        else:
            desk.grant.begin_transition()
            desk.grant.finish_transition("second")
        return commit(self, *args)

    monkeypatch.setattr(ImmediateCommitGuard, "commit", edit)
    result = _export(desk, target="esp", output_dir=str(desk.output))
    assert result["outcome"] == "failed" and result["diagnostics"][0]["code"] == "COMMIT_GUARD_REJECTED"
    assert not (desk.output / desk.plugin.name).exists()


def test_cancel_after_first_file_keeps_receipt_and_suppresses_later_publication(desk, monkeypatch):
    commit = ImmediateCommitGuard.commit

    def cancel(self, *args):
        decision = commit(self, *args)
        desk.job.stopped.set()
        return decision

    monkeypatch.setattr(ImmediateCommitGuard, "commit", cancel)
    keys = [desk.keys[desk.xml.name], desk.keys[desk.plugin.name]]
    result = _export(desk, target="auto", output_dir=str(desk.output), source_keys=keys)
    assert result["outcome"] == "partial" and result["artifacts"] == [str(desk.output / desk.xml.name)]
    assert [row["status"] for row in result["outcomes"]] == ["succeeded", "cancelled"]
    assert not (desk.output / desk.plugin.name).exists()


def test_output_and_input_must_be_authorized_local_paths(desk):
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output), input_plugins={desk.app.active_key: "relative.esp"})
    assert error.value.code == "PATH_UNSAFE"
    desk.run.request = replace(desk.run.request, authorized_roots=(str(desk.plugin.parent),))
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output))
    assert error.value.code == "PATH_OUTSIDE_GRANT"
    assert not desk.output.exists()


def test_explicit_replacement_is_verified_and_used_for_one_export_only(desk):
    relocated = desk.output.parent / "relocated"
    relocated.mkdir(parents=True)
    candidate = relocated / desk.plugin.name
    content = desk.plugin.read_bytes()
    desk.plugin.unlink()
    write_plugin(candidate, [(0x800, "Name", "Different text")])
    with pytest.raises(TaskError):
        _export(desk, target="esp", input_plugin=str(candidate), output_dir=str(desk.output))
    assert not desk.output.exists()
    candidate.write_bytes(content)
    result = _export(desk, target="esp", input_plugin=str(candidate), output_dir=str(desk.output))
    assert result["outcome"] == "completed" and b"Pending" in (desk.output / candidate.name).read_bytes()
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output), overwrite=True)
    assert error.value.code == "WRITE_PLUGIN_INPUT_REQUIRED"


def _plugin_info(desk):
    store = desk.app.project_source_references.store_for(ProjectId("demo"))
    return next(row for row in store.sources(native_fields=False) if row.format_id is FormatId.PLUGIN_SSE)


def _plugin_reference(desk):
    return _plugin_info(desk).reference_path


def test_remember_reuses_the_registered_plugin_from_a_still_open_workbench(desk):
    relocated = desk.plugin.parent.parent / "relocated"
    relocated.mkdir()
    candidate = desk.plugin.rename(relocated / desk.plugin.name)
    result = _export(
        desk, target="esp", input_plugin=str(candidate), remember_plugins=True, output_dir=str(desk.output)
    )
    assert result["outcome"] == "completed" and _plugin_reference(desk) == str(candidate)
    second = desk.output / "again"
    result = _export(desk, target="esp", output_dir=str(second))
    assert result["outcome"] == "completed" and b"Pending" in (second / candidate.name).read_bytes()
    desk.run.request = replace(desk.run.request, authorized_roots=(str(desk.output), str(desk.plugin.parent)))
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output / "outside"))
    assert error.value.code == "PATH_OUTSIDE_GRANT"
    desk.run.request = replace(desk.run.request, authorized_roots=(str(relocated),))
    before = candidate.read_bytes()
    result = _export(desk, target="esp", destination_mode="original", overwrite=True)
    assert result["artifacts"] == [str(candidate)] and Path(result["backup_path"]).read_bytes() == before
    assert b"Pending" in candidate.read_bytes() and not desk.plugin.exists()


def test_remember_updates_only_verified_plugins_passing_their_own_batch_preflight(desk):
    desk.output.mkdir(parents=True)
    candidate = desk.output.parent / desk.plugin.name
    write_plugin(candidate, [(0x800, "Name", "Different text")])
    args = dict(
        target="auto",
        source_keys=[desk.app.active_key, desk.keys[desk.xml.name]],
        input_plugins={desk.app.active_key: str(candidate)},
        remember_plugins=True,
        output_dir=str(desk.output),
    )
    with pytest.raises(TaskError):
        _export(desk, **args)
    assert _plugin_reference(desk) == str(desk.plugin)
    candidate.write_bytes(desk.plugin.read_bytes())
    target = desk.output / desk.plugin.name
    target.write_bytes(b"blocked")
    assert _export(desk, **args)["outcome"] == "partial"
    assert _plugin_reference(desk) == str(desk.plugin) and target.read_bytes() == b"blocked"
    target.unlink()
    assert _export(desk, **args)["outcome"] == "partial"
    assert _plugin_reference(desk) == str(candidate) and b"Pending" in target.read_bytes()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("edit", "WRITE_SOURCE_CHANGED"),
        ("source", "WRITE_SOURCE_CHANGED"),
        ("switch", "SOURCE_CHANGED"),
        ("cancel", "CANCELLED"),
        ("revoke", "BINDING_EXPIRED"),
    ],
)
def test_remember_rechecks_live_source_and_grant_after_preflight(desk, monkeypatch, change, code):
    candidate = desk.plugin.parent.parent / desk.plugin.name
    candidate.write_bytes(desk.plugin.read_bytes())
    preflight = HydratedWritePreflightService.preflight

    def interrupt(self, *args, **kwargs):
        checked = preflight(self, *args, **kwargs)
        assert checked.ready
        if change == "edit":
            desk.app.variant_revision += 1
        elif change == "source":
            desk.app.active_slot.source_id = "different"
        elif change == "switch":
            desk.grant.begin_transition()
            desk.grant.finish_transition("second")
        elif change == "cancel":
            desk.job.stopped.set()
        else:
            desk.grant.revoked.set()
        return checked

    monkeypatch.setattr(HydratedWritePreflightService, "preflight", interrupt)
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output), input_plugin=str(candidate), remember_plugins=True)
    assert error.value.code == code
    assert _plugin_reference(desk) == str(desk.plugin) and not (desk.output / desk.plugin.name).exists()


def test_remember_does_not_replace_a_concurrently_repaired_path(desk, monkeypatch):
    candidate = desk.plugin.parent.parent / desk.plugin.name
    candidate.write_bytes(desk.plugin.read_bytes())
    repaired = desk.plugin.with_name("Moved.esp")
    repaired.write_bytes(desk.plugin.read_bytes())
    preflight = HydratedWritePreflightService.preflight

    def repair(self, *args, **kwargs):
        checked = preflight(self, *args, **kwargs)
        info = _plugin_info(desk)
        assert desk.app.project_source_references.update_source_reference(
            ProjectId("demo"),
            desk.app.active_slot.source_id,
            info.namespace,
            expected_fingerprint=info.fingerprint,
            expected_path=info.reference_path,
            reference_path=str(repaired),
        )
        return checked

    monkeypatch.setattr(HydratedWritePreflightService, "preflight", repair)
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output), input_plugin=str(candidate), remember_plugins=True)
    assert error.value.code == "WRITE_SOURCE_CHANGED"
    assert _plugin_reference(desk) == str(repaired) and not (desk.output / desk.plugin.name).exists()


@pytest.mark.parametrize(("value", "code"), [(True, "WRITE_PLUGIN_INPUT_INVALID"), ("yes", "INVALID_ARGUMENT")])
def test_remember_requires_an_explicit_plugin_and_boolean(desk, value, code):
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output), remember_plugins=value)
    assert error.value.code == code and _plugin_reference(desk) == str(desk.plugin)


def test_fully_blocked_batch_reports_each_reason_and_changes_no_file(desk):
    desk.output.mkdir(parents=True)
    names = (desk.xml.name, desk.plugin.name)
    for name in names:
        (desk.output / name).write_bytes(b"existing")
    keys = [desk.keys[name] for name in names]
    result = _export(desk, target="auto", source_keys=keys, output_dir=str(desk.output))
    assert result["outcome"] == "failed" and not result["artifacts"]
    assert [row["source_key"] for row in result["outcomes"]] == keys
    assert all(row["code"] == "OVERWRITE_CONFIRMED" for row in result["outcomes"])
    assert all((desk.output / name).read_bytes() == b"existing" for name in names)


@pytest.mark.parametrize("target", ["json.dsd", "json.paratranz"])
def test_json_uses_the_desktop_exporter_with_pending_entries(desk, target):
    output = desk.output / "copy.json"
    result = _export(desk, "export.json", target=target, path=str(output))
    assert result["outcome"] == "completed" and result["artifacts"] == [str(output)]
    assert "Pending" in output.read_text(encoding="utf-8")
