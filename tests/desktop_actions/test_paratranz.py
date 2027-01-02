"""Use the real project binding and ZIP publisher with an isolated ParaTranz HTTP boundary."""

from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

from PyQt6.QtWidgets import QApplication
import pytest

from tests.application.projects.test_categorized_upload import project as project_fixture
from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.tasks import CancellationToken
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.desktop_actions import paratranz
from transbridge.paratranz.paratranz_client import ParatranzClient
from transbridge.ui.context import AppContext

_HANDLERS = catalog.handlers_for(paratranz)
_SECRET = "synthetic-private-value"
project = project_fixture


@pytest.fixture
def desktop(project, monkeypatch, tmp_path):
    qt = QApplication.instance() or QApplication([])
    services, _, request, *_ = project
    config = ParatranzConfig(
        token=_SECRET,
        user_id=7,
        base_url="https://paratranz.invalid/api",
        environment={},
        credential_store=UnavailableCredentialStore(),
        config_path=tmp_path / "test.ini",
    )
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    app = AppContext(
        project_projection=services.project_projection,
        project_commands=services.gui_project_commands,
        project_remote_bindings=services.project_remote_bindings,
        runtime_context=request,
    )
    app.current_user = {"id": 7}
    app.current_project = {"id": 80, "name": "Unrelated browser selection"}
    calls = []
    previews = {}

    def consume(identifier, action):
        assert action == "paratranz.preview_export"
        if identifier not in previews:
            raise TaskError("TASK_CONSUMED", "used")
        return previews.pop(identifier)

    run = SimpleNamespace(
        app=app,
        id="internal-run",
        request=request,
        cancellation_token=CancellationToken(),
        consume=consume,
        ui=lambda fn: fn(app),
        progress=lambda message: None,
        require_editable=lambda: None,
        check=lambda: None,
        previews=previews,
        calls=calls,
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("source.json", "[]")
    run.content = buffer.getvalue()
    run.on_request = lambda: None
    run.pending = False

    def send(client, method, path, **kwargs):
        assert client.config.token == _SECRET
        calls.append((method, path, kwargs.get("params")))
        run.on_request()
        if path == "/projects":
            return [{"id": 42, "name": "One"}, {"id": 43, "name": "Two"}]
        if path == "/projects/42":
            return {"id": 42, "name": "One", "members": [{"id": 7, "token": _SECRET}]}
        if path == "/projects/42/files/revisions":
            return [{"name": "token.json", "insert": 1, "token": _SECRET, "user": {"email": _SECRET}}]
        if path == "/projects/42/artifacts":
            if method == "POST":
                return {"id": 19, "status": 0, "auth": _SECRET}
            number = 2 if any(verb == "POST" for verb, *_ in calls) else 1
            return [{"id": number, "downloadUrl": _SECRET}]
        if path == "/projects/42/jobs/19":
            return {"id": 19, "status": 0 if run.pending else 1, "url": _SECRET}
        if path == "/projects/42/artifacts/download":
            return SimpleNamespace(iter_content=lambda **_: [run.content], close=lambda: None)
        pytest.fail(f"unexpected simulated request {method} {path}")

    monkeypatch.setattr(ParatranzClient, "_request", send)
    yield run
    app.close_projection()
    qt.processEvents()


def _call(desktop, action, **params):
    name = f"paratranz.{action}"
    catalog.validate(name, params, handlers=_HANDLERS)
    result = catalog.execute(desktop, name, params, handlers=_HANDLERS)
    assert _SECRET not in repr(result)
    if action == "preview_export":
        desktop.previews["preview"] = result
    return result.data


def _export(desktop):
    return _call(desktop, "export", preview_task_id="preview", confirmed=True)


def test_project_queries_and_local_binding_use_authoritative_project_not_browse_state(desktop):
    assert _call(desktop, "binding") == {"selected_project": None}
    with pytest.raises(TaskError, match="project_id"):
        _call(desktop, "project")
    assert not desktop.calls
    assert _call(desktop, "projects", limit=1)["next_offset"] == 1
    assert desktop.calls[-1][2]["uid"] == 7
    assert _call(desktop, "projects", uid="", offset=1)["projects"][0]["id"] == 43
    assert "uid" not in desktop.calls[-1][2]
    with pytest.raises(TaskError, match="成员"):
        _call(desktop, "bind", project_id=44)
    assert _call(desktop, "bind", project_id=42)["name"] == "One"
    assert _call(desktop, "binding")["id"] == 42
    assert _call(desktop, "project")["member_count"] == 1
    assert _call(desktop, "history", page=2)["history"] == [{"name": "token.json", "insert": 1}]
    assert desktop.calls[-1][2] == {"page": 2, "pageSize": 50}
    with pytest.raises(TaskError, match="绑定"):
        _call(desktop, "unbind", project_id=43)
    assert _call(desktop, "unbind", project_id=42)["unbound"] == 42
    assert desktop.app.paratranz_binding is None
    assert desktop.app.current_project["id"] == 80
    assert all(verb == "GET" for verb, *_ in desktop.calls)


def test_binding_rechecks_unsaved_credentials_after_membership_lookup(desktop):
    desktop.on_request = lambda: desktop.app.config.update_token("replacement")
    with pytest.raises(TaskError, match="变化"):
        _call(desktop, "bind", project_id=42)
    assert desktop.app.paratranz_binding is None


def test_query_rejects_stale_account_and_explicit_invalid_target(desktop):
    _call(desktop, "bind", project_id=42)
    desktop.calls.clear()
    with pytest.raises(TaskError):
        _call(desktop, "history", project_id=False)
    assert not desktop.calls
    desktop.on_request = lambda: desktop.app.config.update_token("replacement")
    with pytest.raises(TaskError) as caught:
        _call(desktop, "history")
    assert caught.value.code == "ACCOUNT_CHANGED"


def test_preview_is_single_use_and_pending_export_can_be_checked_without_reposting(desktop, monkeypatch):
    _call(desktop, "preview_export", mode="trigger", project_id=42)
    with pytest.raises(TaskError):
        _call(desktop, "export", preview_task_id="preview", confirmed=False)
    assert not desktop.calls
    desktop.pending = True
    monkeypatch.setattr(CancellationToken, "wait", lambda *_: False)
    assert _export(desktop) == {"status": "pending", "project_id": 42, "job": {"id": 19, "status": 0}, "artifact": None}
    with pytest.raises(TaskError, match="used"):
        _export(desktop)
    desktop.pending = False
    assert _call(desktop, "export_status", project_id=42, job_id=19)["status"] == "succeeded"
    assert [verb for verb, *_ in desktop.calls].count("POST") == 1


def test_trigger_waits_for_a_new_export_without_exposing_signed_urls(desktop):
    _call(desktop, "preview_export", mode="trigger", project_id=42)
    result = _export(desktop)
    assert result["status"] == "ready" and result["artifact"] == {"id": 2}


@pytest.mark.parametrize("stage", ["baseline", "submit"])
def test_export_timeout_distinguishes_missing_receipt_from_failed_read(desktop, stage):
    _call(desktop, "preview_export", mode="trigger", project_id=42)

    def timeout():
        if stage == "baseline" or desktop.calls[-1][0] == "POST":
            raise ExternalServiceError(ExternalServiceCategory.TIMEOUT, _SECRET)

    desktop.on_request = timeout
    with pytest.raises(TaskError) as caught:
        _export(desktop)
    failure = caught.value
    assert failure.code == "REMOTE_TIMEOUT" and "超时" in failure.message
    assert ("无法确认远端是否受理" in failure.message) == (stage == "submit")
    assert sum(verb == "POST" for verb, *_ in desktop.calls) == int(stage == "submit")
    assert _SECRET not in failure.message and "重试" not in failure.message


@pytest.mark.parametrize("when", ["after_preview", "after_baseline"])
def test_changed_connection_prevents_remote_export(desktop, when):
    _call(desktop, "preview_export", mode="trigger", project_id=42)
    if when == "after_preview":
        desktop.app.config.update_token("different")
    else:
        desktop.on_request = lambda: desktop.app.config.update_token("different")
    with pytest.raises(TaskError, match="变化"):
        _export(desktop)
    assert all(verb != "POST" for verb, *_ in desktop.calls)


def test_download_requires_explicit_overwrite_and_rejects_late_edits(desktop, tmp_path):
    path = tmp_path / "latest.zip"
    path.write_bytes(b"existing")
    args = {"project_id": 42, "mode": "download", "output_path": str(path)}
    with pytest.raises(TaskError, match="已存在"):
        _call(desktop, "preview_export", **args)
    _call(desktop, "preview_export", **args, overwrite=True)
    path.write_bytes(b"manual")
    with pytest.raises(TaskError) as failure:
        _export(desktop)
    assert failure.value.code == "ARTIFACT_TARGET_CHANGED"
    assert path.read_bytes() == b"manual" and not desktop.calls
    _call(desktop, "preview_export", **args, overwrite=True)
    assert _export(desktop)["status"] == "completed"
    assert path.read_bytes() == desktop.content
    assert desktop.calls == [("GET", "/projects/42/artifacts/download", None)]


def test_new_destination_never_overwrites_a_file_created_after_preview(desktop, tmp_path):
    path = tmp_path / "new.zip"
    preview = _call(desktop, "preview_export", project_id=42, mode="download", output_path=str(path))
    assert not preview["overwrite"] and not path.exists()
    path.write_bytes(b"other export")
    with pytest.raises(TaskError) as failure:
        _export(desktop)
    assert failure.value.code == "ARTIFACT_TARGET_CHANGED"
    assert not desktop.calls and path.read_bytes() == b"other export"


@pytest.mark.parametrize("failure", ["invalid_archive", "account_switch", "remote_denied"])
def test_failed_download_preserves_existing_file_and_hides_secrets(desktop, tmp_path, failure):
    path = tmp_path / "latest.zip"
    path.write_bytes(b"existing")
    _call(desktop, "preview_export", project_id=42, mode="download", output_path=str(path), overwrite=True)
    if failure == "invalid_archive":
        desktop.content = b"invalid"
    elif failure == "account_switch":
        desktop.on_request = lambda: desktop.app.config.update_token("replacement")
    else:

        def denied():
            raise ExternalServiceError(ExternalServiceCategory.AUTHORIZATION, _SECRET)

        desktop.on_request = denied
    with pytest.raises(TaskError) as caught:
        _export(desktop)
    assert _SECRET not in caught.value.message
    assert path.read_bytes() == b"existing" and not list(tmp_path.glob("*.part"))
