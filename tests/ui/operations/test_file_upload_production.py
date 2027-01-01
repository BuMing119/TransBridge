"""The default production upload entry never enters string sync preflight."""

import json
from types import SimpleNamespace

import pytest
import requests

from tests.paratranz.concurrent_file_support import Backend
from tests.paratranz.test_file_publication import artifact, gateway, remote_rows
from tests.paratranz.transfer_logs import capture_transfer, detail_rows, read_transfer
from tests.ui.operations.test_production_facade import _runtime, _Signal
from transbridge.application.categorized_upload.diagnostics import diagnostic_scope
from transbridge.application.contracts import RequestContext
from transbridge.application.file_upload import execute_file_upload
from transbridge.ui.operations import production
from transbridge.ui.operations.plan_view import OperationKind


def test_default_production_uploads_launch_shared_file_ui_and_retain_windows(monkeypatch):
    calls = []

    def launch(context, *, batch):
        calls.append((context, batch))
        return SimpleNamespace(destroyed=_Signal())

    monkeypatch.setattr(production, "open_file_upload", launch)
    facade = production.build_operation_plan_facade(_runtime(), RequestContext("file-upload-test"))
    context = object()
    assert facade.supports("upload", context, batch=True)
    single = facade.begin_upload(context)
    batch = facade.begin_upload(context, batch=True)
    assert calls == [(context, False), (context, True)]
    assert facade.active_plan_count == 2
    single.destroyed.emit()
    batch.destroyed.emit()
    assert facade.active_plan_count == 0


def test_unified_upload_launches_with_the_project_context_and_window_owner(monkeypatch):
    calls = []

    def launch(context, *, batch, parent):
        calls.append((context, batch, parent))
        return SimpleNamespace(destroyed=_Signal())

    monkeypatch.setattr(production, "open_file_upload", launch)
    owner = object()
    facade = production.build_operation_plan_facade(_runtime(), RequestContext("file-upload-test"), parent=owner)
    context = SimpleNamespace(
        active_key="current",
        slots={"current": SimpleNamespace(collection=()), "another": SimpleNamespace(collection=())},
    )
    window = facade.begin_upload(context, batch=None)
    assert calls == [(context, None, owner)]
    assert facade.active_plan_count == 1
    window.destroyed.emit()
    assert facade.active_plan_count == 0


@pytest.mark.parametrize("custom_dialog", [False, True])
@pytest.mark.parametrize("operation", ["upload", "download"])
def test_explicit_targets_always_use_current_transfer_launcher(monkeypatch, custom_dialog, operation):
    calls = []
    context = object()
    runtime = _runtime()
    values = {"paratranz_project_id": 42, "paratranz_project_name": "Explicit"}

    def upload(ctx, *, batch=False, **options):
        calls.append((ctx, batch, options))
        return SimpleNamespace(destroyed=_Signal())

    def download(ctx, actual_runtime, *, values):
        assert actual_runtime is runtime
        calls.append((ctx, False, values))
        return SimpleNamespace(destroyed=_Signal())

    monkeypatch.setattr(production, "open_file_upload", upload)
    monkeypatch.setattr(production, "open_batch_download", download)
    options = (
        {"dialog_factory": lambda *_args: pytest.fail("Transfer entered the old plan flow")} if custom_dialog else {}
    )
    facade = production.build_operation_plan_facade(runtime, RequestContext("explicit-target"), **options)
    window = getattr(facade, f"begin_{operation}")(context, **values)
    assert calls == [(context, False, values)]
    assert set(facade._features) == {OperationKind.WRITE, OperationKind.FOMOD}
    assert facade.active_plan_count == 1
    window.destroyed.emit()
    assert facade.active_plan_count == 0


@pytest.mark.parametrize(
    "final,expected",
    [(requests.Timeout("mail-private"), "uncertain"), ((403, {"message": "mail-private"}, {}), "failed")],
)
def test_local_detail_tracks_exact_translation_parts_confirmed_before_failure(tmp_path, final, expected):
    file = artifact(3)
    remote = remote_rows(file, translation="")
    remote[2].update(
        translation="人工译文",
        token="sensitive",
        mail="mail-private",
        context="游戏里的 password 以及 file-publication-test-token",
    )
    port, session = gateway(
        [{"id": 20, "name": file.path}, {"id": 21, "name": "unselected.json"}],
        remote,
        (413, {}, {}),
        {"file": {"id": 20}, "revision": {"id": 51, "message": "mail-private"}},
        final,
    )
    with capture_transfer(tmp_path), diagnostic_scope("upload", operation_id="upload-run", session_id="window"):
        result = execute_file_upload(7, (file,), port, mode="trans_fill_empty")
    assert result.files[0].status == expected and result.files[0].translation_applied
    assert [req.method for req in session.calls] == ["GET", "GET", "POST", "POST", "POST"]
    summary, events = read_transfer(tmp_path)
    assert summary["run_id"] == "upload-run" and events[0]["session_id"] == "window"
    assert summary["status"] == ("uncertain" if expected == "uncertain" else "partial")
    assert [row["reason"] for row in detail_rows(events, "upload_decisions")] == [
        "fill_empty",
        "fill_empty",
        "remote_nonblank",
    ]
    assert detail_rows(events, "upload_remote")[2]["translation"] == "人工译文"
    submitted = [event for event in events if event["kind"] == "submission"]
    assert [event["rows"] for event in submitted] == [json.loads(req.body)["items"] for req in session.calls[2:]]
    (confirmed,) = [event for event in events if event["kind"] == "write_result"]
    assert confirmed["write_id"] == submitted[1]["write_id"]
    (reply,) = [event for event in events if event["kind"] == "http_result" and event["method"] == "POST"]
    assert reply["http_status"] == 200 and reply["revision"]["id"] == 51
    assert detail_rows(events, "upload_results")[0]["status"] == expected
    raw = json.dumps(events, ensure_ascii=False)
    assert "游戏里的 password" in raw
    for private in ("sensitive", "file-publication-test-token", "mail-private", "unselected.json"):
        assert private not in raw


def test_parallel_writes_retain_each_request_and_unexpected_successful_response_identity(tmp_path):
    files = (artifact(path="A.json"), artifact(path="B.json"))
    backend = Backend(handler=lambda row: {"file": {"id": 980}} if row["kind"] == "translation" else None)
    port = backend.gateway()
    try:
        with capture_transfer(tmp_path):
            receipt = execute_file_upload(7, files, port, mode="both")
    finally:
        port.close()

    assert receipt.succeeded == 2 and len(backend.calls) == 5
    _, events = read_transfer(tmp_path)
    writes = {row["write_id"]: row for row in events if row["kind"] == "submission"}
    replies = {row["write_id"]: row for row in events if row["kind"] == "http_result" and "write_id" in row}
    assert len(writes) == 4 and writes.keys() == replies.keys()
    for write_id, request in writes.items():
        file_id = backend.inventory[request["path"]]
        if request["phase"] == "create":
            assert replies[write_id]["file"]["id"] == file_id
            assert request["rows"][0]["context"] == "NPC_:FULL"
        else:
            assert request["file_id"] == file_id
            assert replies[write_id]["file"]["id"] == 980
            assert set(request["rows"][0]) == {"key", "stage", "translation"}


def test_unusable_log_path_neither_replays_upload_nor_changes_receipt(tmp_path):
    occupied = tmp_path / "logs"
    occupied.write_text("existing", encoding="utf-8")
    port, session = gateway([], {"file": {"id": 6}})
    with capture_transfer(occupied):
        receipt = execute_file_upload(7, (artifact(),), port)
    assert receipt.succeeded == 1
    assert [request.method for request in session.calls] == ["GET", "POST"]
    assert occupied.read_text(encoding="utf-8") == "existing"
