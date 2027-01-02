"""Verify publication receipts through the same desktop actions as external callers."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.desktop_actions.test_export import _export, desk as desk_fixture
from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.mod_tasks.types import TaskError
from transbridge.desktop_actions.execution.file_output_access import authorize_file_outputs

desk = desk_fixture


def test_generated_companions_are_checked_individually_before_directory_creation(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    request = RequestContext("workbench", authorized_roots=(str(root),))
    target = root / "export" / "Example.esp"
    strings = target.parent / "Strings" / "Example_English.strings"
    assert authorize_file_outputs(request, [target, strings]) == (target, strings)
    with pytest.raises(TaskError) as error:
        authorize_file_outputs(request, [target, tmp_path / "outside" / strings.name])
    assert error.value.code == "PATH_OUTSIDE_GRANT"
    assert not target.parent.exists() and not (tmp_path / "outside").exists()


def test_missing_project_encoding_binding_stops_export_before_publication(desk):
    desk.app.project_text_encodings = SimpleNamespace(active_project_path=lambda request: None)
    with pytest.raises(TaskError) as error:
        _export(desk, target="esp", output_dir=str(desk.output))
    assert error.value.code == "TEXT_ENCODING_READ_FAILED"
    assert not desk.output.exists()


def test_existing_destination_is_backed_up_but_never_used_as_a_plugin_template(desk):
    desk.output.mkdir(parents=True)
    target = write_plugin(
        desk.output / desk.plugin.name,
        [(0x800, "Name", "Changed target"), (0x801, "Extra", "Destination only")],
    )
    previous = target.read_bytes()
    original = desk.plugin.read_bytes()

    receipt = _export(desk, target="esp", output_dir=str(desk.output), overwrite=True)

    assert receipt["outcome"] == "completed" and receipt["artifacts"] == [str(target)]
    assert Path(receipt["backup_path"]).read_bytes() == previous
    content = target.read_bytes()
    assert b"Pending" in content and b"Destination only" not in content
    assert desk.plugin.read_bytes() == original


@pytest.mark.parametrize(
    ("operation", "outcome", "code"),
    [
        ("fsync_file", "failed", "PUBLISH_IO_FAILED"),
        ("fsync_directory", "partial", "DIRECTORY_FSYNC_FAILED"),
    ],
)
def test_sync_failure_reports_whether_the_plugin_was_replaced(desk, monkeypatch, operation, outcome, code):
    def fail_sync(*_args):
        raise OSError("injected sync failure")

    target = desk.output / desk.plugin.name
    original = desk.plugin.read_bytes()
    monkeypatch.setattr(OsPublishFilesystem, operation, fail_sync)

    receipt = _export(desk, target="esp", output_dir=str(desk.output))

    assert receipt["outcome"] == outcome
    assert receipt["diagnostics"][0]["code"] == code
    assert receipt["artifacts"] == ([str(target)] if outcome == "partial" else [])
    assert "written_count" not in receipt
    assert target.exists() is (outcome == "partial")
    assert desk.plugin.read_bytes() == original
