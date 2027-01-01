# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compare local evidence against real desktop project and file operations."""

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtWidgets import QMessageBox
import pytest

from tests.application.projects.test_durable_variant import disk_state, project as project_fixture, sources
from tests.test_fomod_staging_publish import _build_dir, _spec
from tests.ui.operations.test_strict_write_routes import _context, _submit, feature as feature_fixture
from tests.ui.operations.test_target_plugin_workflow import (
    _wait_until,
    qapp as qapp_fixture,
    transfer_case as transfer_fixture,
)
from tests.ui.operations.test_write_failed_subset import _intercept, _start, desktop as desktop_fixture
from tests.ui.operations.test_write_schemes import _schemes
from tests.ui.test_save_recovery import RecoveryContext
from transbridge.application.contracts import OperationOutcome
from transbridge.application.fomod import StagingPackPublisher
from transbridge.application.io.operation_write import HydratedWritePreflightService
from transbridge.application.io.operation_write_batch import HydratedWriteBatchWorkload
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.local_logs import configure_logs, shutdown_logs
from transbridge.application.tasks.result_application import ResultApplication
from transbridge.application.tasks.storage_contracts import (
    ApplicationState,
    ApplyCandidate,
    ApplyRequest,
    TaskApplication,
)
from transbridge.persistence.project_store import lifecycle as storage_lifecycle
from transbridge.ui.operations.write_batch import _HydratedWriteBatch, _write_batch_plan
from transbridge.ui.operations.write_schemes import PREFIX
from transbridge.ui.shell.save_recovery import SaveRecovery, write_recovery_bundle

feature = feature_fixture
project = project_fixture
desktop = desktop_fixture
qapp = qapp_fixture
transfer_case = transfer_fixture


@pytest.fixture
def records(tmp_path):
    root = tmp_path / "log"
    configure_logs(root)

    def read(category, kind):
        shutdown_logs()
        return [
            item
            for file in (root / category).glob("*/events.jsonl")
            for item in map(json.loads, file.read_text(encoding="utf-8").splitlines())
            if item["kind"] == kind
        ]

    try:
        yield read
    finally:
        shutdown_logs()


def test_blocked_export_stops_before_render(tmp_path, feature, records):
    draft = feature.feature.create_draft(_context(tmp_path, 2), True, {})
    target = tmp_path / "same.sst"
    request = _HydratedWriteBatch(tuple(replace(item, target_path=str(target)) for item in draft.request.drafts))
    assert not feature.feature.mapper.preflight(_write_batch_plan(request)).ready
    assert not target.exists()
    files = records("export", "file")
    assert len(files) == 2
    assert all("BATCH_OUTPUT_CONFLICT" in item["blocked"] for item in files)
    assert records("export", "render") == []


@pytest.mark.parametrize("durable", [True, False])
def test_replacement_is_distinct_from_durability(tmp_path, feature, records, monkeypatch, durable):
    target = tmp_path / "previous.esp"
    target.write_bytes(b"old")
    context = _context(tmp_path)
    if not durable:

        def fail(*args):
            raise OSError("directory sync failed")

        monkeypatch.setattr(OsPublishFilesystem, "fsync_directory", fail)
    draft = feature.feature.create_draft(context, False, {"target_path": str(target), "overwrite_confirmed": True})
    result = _submit(feature, draft)
    assert result.outcome is (OperationOutcome.COMPLETED if durable else OperationOutcome.PARTIAL)
    assert target.read_bytes() != b"old"
    (publication,) = records("export", "publication")
    assert publication["published"] and Path(publication["target"]) == target
    assert publication["durability"] == ("confirmed" if durable else "unknown")
    assert Path(publication["backup"]).read_bytes() == b"old"
    assert len(records("export", "replace")) == 1
    assert [row["translation"] for row in records("export", "entries")[0]["rows"]] == ["译文0", "译文1"]
    assert records("export", "file")[0]["source"] == context.active_slot.esp_path


def test_batch_sst_preserves_each_source_and_output(tmp_path, feature, records):
    context = _context(tmp_path, 2)
    initial = feature.feature.create_draft(context, True, {})
    output = tmp_path / "exports"
    edited = feature.feature.edit_draft(initial, (("output_format", "sst.ssu9"), ("output_directory", str(output))))
    assert _submit(feature, edited).outcome is OperationOutcome.COMPLETED
    files = records("export", "file")
    assert {item["source"] for item in files} == set(context.slots)
    assert {Path(item["target"]) for item in files} == set(output.iterdir())
    assert all(item["format"] == "sst.ssu9" for item in files)
    assert len(records("export", "publication")) == 2
    assert all(item["backup"] is None for item in records("export", "publication"))
    assert len(list((tmp_path / "log/export").iterdir())) == 1


@pytest.mark.parametrize("failed", [True, False])
def test_recovery_bundle_receipt_is_not_a_project_save(tmp_path, records, failed):
    target = tmp_path / ("missing" if failed else "") / "recovery.zip"
    capture = SaveRecovery(RecoveryContext()).capture()
    if failed:
        with pytest.raises(OSError):
            write_recovery_bundle(target, capture)
    else:
        assert write_recovery_bundle(target, capture) == target
    (receipt,) = records("project", "backup")
    assert receipt["target"] == str(target)
    assert receipt["published"] is target.exists()
    assert receipt["variant_revision"] == 3
    assert records("project", "save") == []


@pytest.mark.parametrize("failed", [True, False])
def test_save_evidence_tracks_only_edited_rows_and_actual_receipt(project, monkeypatch, records, failed):
    services, _, context, *_ = project
    active = services.project_lifecycle.active
    path = services.projects.path_for(active.project_ref)
    assert services.current_project_opener.open_path(path, context).is_success
    key = sources(project)[0].entries[0].identity
    commands = services.gui_project_commands
    assert commands.update_entry(key, context, translation="password 译文", stage=3).is_success
    if failed:

        def fail(*args):
            raise PermissionError("locked")

        monkeypatch.setattr(storage_lifecycle, "write_variant", fail)
    result = commands.save(context)
    assert result.is_success is not failed
    persisted = disk_state(services, active.formal_variant_ref)
    (opened,) = records("project", "open")
    assert Path(opened["path"]) == Path(path)
    assert opened["variant_id"] == active.formal_variant_ref.identity.value
    (receipt,) = records("project", "save")
    assert receipt["translations_saved"] is result.is_success
    assert receipt["outcome"] == result.outcome.value
    (change,) = records("project", "changes")
    assert len(change["rows"]) == 1
    assert change["rows"][0]["translation"] == "password 译文"
    assert any(item.translation == "password 译文" for item in persisted.entries) is not failed


def test_unwritable_log_root_preserves_real_publication(tmp_path, feature):
    unavailable = tmp_path / "log"
    unavailable.write_bytes(b"unrelated file")
    target = tmp_path / "written.esp"
    configure_logs(unavailable)
    try:
        draft = feature.feature.create_draft(_context(tmp_path), False, {"target_path": str(target)})
        assert _submit(feature, draft).outcome is OperationOutcome.COMPLETED
    finally:
        shutdown_logs()
    assert unavailable.read_bytes() == b"unrelated file"
    assert target.is_file()


def test_cancelled_batch_records_every_skipped_target(tmp_path, feature, records):
    initial = feature.feature.create_draft(_context(tmp_path, 2), True, {"output_directory": str(tmp_path / "out")})
    checked = tuple(HydratedWritePreflightService().preflight(draft) for draft in initial.request.drafts)
    context = SimpleNamespace(ref=SimpleNamespace(run_id="cancelled"), cancellation=SimpleNamespace(is_cancelled=True))
    result = HydratedWriteBatchWorkload(checked)(context)
    assert result.outcome is OperationOutcome.CANCELLED
    assert len(records("export", "member")) == 2
    assert {item["status"] for item in records("export", "member")} == {"cancelled"}
    assert not records("export", "publication")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("output_format", ["auto", "json.paratranz"])
def test_retry_receipt_identifies_original_run_and_only_failed_output(
    tmp_path, desktop, monkeypatch, records, output_format
):
    target = desktop.output / ("source-1.esp" if output_format == "auto" else "source-1.json")
    calls = _intercept(monkeypatch, {target})
    window = _start(desktop, _context(tmp_path, 2), output_format=output_format)
    _wait_until(lambda: window._checks.property("tbStatusId") == "partial")
    previous = desktop.tasks.list(desktop.owner)[0].ref
    child = desktop.facade.retry_write(previous, desktop.owner)
    _wait_until(lambda: child._checks.property("tbStatusId") == "completed")
    assert calls[target] == 2 and sum(calls.values()) == 3
    attempts = records("export", "attempt")
    assert len(attempts) == 2
    assert {item["previous_run_id"] for item in attempts} == {None, previous.run_id}
    assert [Path(item["target"]) for item in records("export", "publication")].count(target) == 2
    assert len(records("export", "replace")) == 2


def test_cross_plugin_transfer_tracks_template_and_only_selected_translations(transfer_case, records):
    case = transfer_case
    case.dialog._preflight_button.click()
    _wait_until(lambda: not case.facade._coordinator._preflight_workers)
    case.dialog._confirm_button.click()
    case.queued.pop()()
    _wait_until(lambda: not case.dialog._execution_running)
    (transfer,) = records("export", "transfer")
    assert transfer["source"] == str(case.old) and transfer["template"] == str(case.selected)
    assert transfer["issues"]
    assert [row["translation"] for row in records("export", "entries")[0]["rows"]] == ["译文 0"]
    assert Path(records("export", "publication")[0]["target"]) == case.output


def test_snapshot_restores_only_changed_contents(project, records):
    services, _, context, *_ = project
    commands = services.gui_project_commands
    key = sources(project)[0].entries[0].identity
    assert commands.update_entry(key, context, translation="快照原文", stage=3).is_success
    assert commands.save_snapshot("before", context).is_success
    snapshot = services.project_snapshots.list(context)[0]
    assert commands.update_entry(key, context, translation="edit", stage=3).is_success
    result = services.project_snapshots.restore(snapshot.identity, context, backup_name="backup")
    assert result.is_success
    assert records("project", "restore")[0]["snapshot_id"] == snapshot.identity
    assert records("project", "preimage")[0]["name"] == "backup"
    assert [row["translation"] for row in records("project", "changes")[0]["rows"]] == ["快照原文"]


def test_project_receipt_survives_task_acknowledgement_failure(project, records):
    services, _, context, *_ = project
    active = services.project_lifecycle.active
    ref = active.formal_variant_ref
    key = sources(project)[0].entries[0].identity
    request = ApplyRequest(
        "operation", "test-run", ref.project_id.value, ref.identity.value, (ApplyCandidate(key, 1),), "prefer_incoming"
    )
    application = TaskApplication(request, ApplicationState.PREPARED)
    receipt = SimpleNamespace(
        operation_id="operation",
        project_id=request.project_id,
        variant_id=request.variant_id,
        project_revision=1,
        variant_revision=2,
        application_outcomes=((key, "applied", "译文", 1),),
    )

    def fail(*args):
        raise OSError("disk full")

    decisions = SimpleNamespace(acknowledge=fail, candidate_values=lambda request: {key: ("译文", 1)})
    pending = ResultApplication(decisions, None, None).acknowledge(application, receipt)
    assert pending.state is ApplicationState.ACKNOWLEDGEMENT_PENDING
    (record,) = records("project", "task_record")
    assert record["project_committed"] and not record["task_record_saved"]
    assert record["operation_id"] == request.operation_id and record["confirmed_count"] == 1


def test_same_filename_exports_have_distinct_profiles_and_actual_translations(desktop, tmp_path, records):
    source = _schemes()
    window = desktop.facade.begin_write(_context(tmp_path), export_schemes=source)
    window._field_edits["scheme_directory"].setText(str(desktop.output))
    for key, _ in source.choices:
        window._field_edits[PREFIX + key].setChecked(True)
    window._confirm_button.click()
    _wait_until(lambda: window._checks.property("tbStatusId") == "completed")
    files = records("export", "file")
    assert {item["profile"]["terminology_profile_id"] for item in files} == {key for key, _ in source.choices}
    translations = {Path(item["target"]): item["rows"][0]["translation"] for item in records("export", "entries")}
    assert translations == {
        desktop.output / name / "source-0.esp": expected
        for (_, name), expected in zip(source.choices, ("甲译名", "乙译名"), strict=True)
    }


def test_fomod_archive_publication_retains_backup_and_manifest_facts(tmp_path, records):
    spec = _spec(tmp_path)
    target = Path(spec.output_archive)
    target.write_bytes(b"old")
    result = StagingPackPublisher().publish(spec, str(_build_dir(tmp_path)))
    assert result.published, result.diagnostics
    (publication,) = records("export", "publication")
    assert Path(publication["backup"]).read_bytes() == b"old"
    assert Path(publication["manifest"]).is_file()
    assert Path(publication["target"]) == target
    assert "plugin.esp" in records("export", "validated_members")[0]["paths"]


@pytest.mark.parametrize("include_snapshots", [True, False])
def test_project_package_source_identifies_saved_revisions(project, tmp_path, records, include_snapshots):
    services, _, context, *_ = project
    key = sources(project)[0].entries[0].identity
    assert services.gui_project_commands.update_entry(key, context, translation="已保存", stage=3).is_success
    assert services.gui_project_commands.save(context).is_success
    active = services.project_lifecycle.active
    store = services.projects.store_for(active.project_ref.identity)
    summary = store.summary()
    variant = next(item for item in summary.variants if item.identity == active.formal_variant_ref.identity)
    services.project_archive.export_project(
        str(tmp_path / "saved.transbridge"), context, include_snapshots=include_snapshots
    )
    (source,) = records("export", "source")
    assert Path(source["source"]) == store.path
    assert source["project_id"] == summary.identity.value
    assert source["variant_id"] == variant.identity.value
    assert source["project_revision"] == source["persisted_project_revision"] == summary.revision
    assert source["variant_revision"] == source["persisted_variant_revision"] == variant.revision
    assert source["include_snapshots"] is include_snapshots and source["dirty"] is False


def test_project_package_reidentification_has_distinct_source_and_installed_targets(project, tmp_path, records):
    services, _, context, *_ = project
    archive = services.project_archive
    path = archive.export_project(str(tmp_path / "copy.transbridge"), context)
    installed = archive.import_project(path, context, requested_name="导入副本", copy_on_identity_conflict=True)
    assert Path(installed).is_file()
    (exported,) = records("export", "publication")
    (admitted,) = records("project", "installed")
    assert exported["target"] == path and admitted["target"] == installed
    assert admitted["project_id"] != records("project", "validated")[0]["project_id"]


def test_bad_preflight_source_keeps_original_exception(tmp_path, feature, records, monkeypatch):
    target = tmp_path / "target.esp"
    draft = feature.feature.create_draft(_context(tmp_path), False, {"target_path": str(target)})

    def fail(*args):
        raise PermissionError("Cookie: private-example")

    monkeypatch.setattr(OsPublishFilesystem, "fingerprint", fail)
    with pytest.raises(PermissionError, match="private-example"):
        HydratedWritePreflightService().preflight(draft.request)
    assert Path(records("export", "file")[0]["target"]) == target
    assert records("export", "preflight_error")[0]["error"] == "PermissionError"
    assert not target.exists()
    assert not any(b"private-example" in p.read_bytes() for p in (tmp_path / "log").rglob("*") if p.is_file())


def test_declined_overwrite_is_not_a_failed_publication(desktop, tmp_path, monkeypatch, records):
    desktop.output.mkdir()
    existing = desktop.output / "source-0.esp"
    existing.write_bytes(b"untouched")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    window = desktop.facade.begin_write(_context(tmp_path, 2), batch=True, output_directory=str(desktop.output))
    window._confirm_button.click()
    _wait_until(lambda: "已取消替换" in window._checks.text())
    (decision,) = records("export", "overwrite")
    assert decision["reason"] == "declined" and not decision["submitted"]
    assert {Path(item["path"]) for item in decision["outputs"] if item["exists"]} == {existing}
    assert not records("export", "publication")
    assert existing.read_bytes() == b"untouched"


def test_replace_exception_after_real_rename_is_not_reported_as_unwritten(tmp_path, feature, records, monkeypatch):
    target = tmp_path / "uncertain.esp"
    draft = feature.feature.create_draft(_context(tmp_path), False, {"target_path": str(target)})
    publish = OsPublishFilesystem.atomic_replace

    def disconnect(fs, source, destination):
        publish(fs, source, destination)
        raise OSError("filesystem disconnected")

    monkeypatch.setattr(OsPublishFilesystem, "atomic_replace", disconnect)
    result = _submit(feature, draft)
    assert not result.is_success and target.is_file()
    (publication,) = records("export", "publication")
    assert publication["published"] is None and publication["durability"] == "unknown"
    assert len(records("export", "replace_error")) == 1


def test_blocked_export_protects_url_query_and_unrelated_metadata_including_directory_names(tmp_path, feature, records):
    initial = feature.feature.create_draft(_context(tmp_path), False, {"target_path": str(tmp_path / "output.esp")})
    snapshot = initial.request.source_snapshot
    descriptor = replace(snapshot.source, uri="https://example.invalid/mod?token=private-query-value")
    draft = replace(
        initial.request,
        source_snapshot=replace(snapshot, source=descriptor),
        target_path="",
        options=(("private_message_body", "private-mail-value"),),
    )
    assert not HydratedWritePreflightService().preflight(draft).ready
    assert records("export", "file")
    for path in (tmp_path / "log").rglob("*"):
        assert "private-query-value" not in str(path)
        if path.is_file():
            contents = path.read_bytes()
            assert b"private-query-value" not in contents and b"private-mail-value" not in contents


def test_failed_project_open_records_requested_path_and_diagnostic(project, tmp_path, records):
    services, _, context, *_ = project
    path = tmp_path / "unsupported.json"
    result = services.current_project_opener.open_path(path, context)
    assert not result.is_success
    (event,) = records("project", "open")
    assert Path(event["path"]) == path and event["codes"] == [result.diagnostics[0].code]
    assert event["phase"] == "prepare"
