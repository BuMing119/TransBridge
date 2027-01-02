# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Real Windows listener and isolated SDK process, with an offscreen synthetic workbench."""

import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _application,
    _begin_open,
    _create_batch_project,
    _wait_until,
    _workbench,
)
from tests.integration.workbench_api.test_workbench_scripts import _edit, _sample_project, run_script
from transbridge.infra.workbench_ipc.discovery import revoke
from transbridge.sdk import _credentials, _discovery
from transbridge.ui.coordinators import agent_workspace, codex_launch
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]

_SCRIPT = """
import json
import sys
import time
from transbridge import sdk as tb

if sys.argv[1] == "undo":
    # A new script must still connect with the same launch on the following day.
    tomorrow = time.time() + 86400
    time.time = lambda: tomorrow

try:
    with tb.connect() as app:
        assert app.info.can_edit
        target = app.context.capture_selection(at="launch", for_edit=True)
        entries = list(target.entries(page_size=1))
        rows = [(row.original, row.translation) for row in entries]
        current = [row.original for row in app.context.capture_selection().entries(page_size=2)]
        if sys.argv[1] == "apply":
            edits = [tb.TranslationEdit(entries[1].ref, translation="跨进程修改")]
            result = app.ops.translation.apply(target, edits, operation_id="edit")
        else:
            assert app.ops.history.status("edit").status == "staged"
            result = app.ops.history.undo("edit", operation_id="undo")
        assert result.status == "staged" and result.count == 1
        print(json.dumps({"rows": rows, "current": current, "dirty": app.context.snapshot().dirty}))
except tb.WorkbenchError as error:
    print(json.dumps({"error": error.code}))
"""


def _require_logon_credentials():
    try:
        _credentials.read(uuid4().hex)
    except FileNotFoundError:
        return
    except OSError as exc:
        if exc.winerror not in {5, 1312}:
            raise
        pytest.skip(f"Windows credential manager unavailable for this logon token (WinError {exc.winerror})")
    pytest.fail("The synthetic credential name was already in use")


def _run_in_process(script, launch, *args):
    result = subprocess.run(
        [sys.executable, "-I", "-m", "transbridge.sdk", "--launch", launch, str(script), *args],
        cwd=script.parent,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _retired(launch):
    if _discovery.record_path(launch).parent.exists():
        return False
    try:
        _credentials.read(launch)
    except FileNotFoundError:
        return True
    return False


def test_two_live_windows_share_workspace_files_and_keep_operations_separate(tmp_path, monkeypatch):
    _require_logon_credentials()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: tmp_path / "docs")
    app = _application(monkeypatch)
    roots = tmp_path / "data-a", tmp_path / "data-b"
    databases = _create_batch_project(roots[0], tmp_path)[0], _sample_project(tmp_path, roots[1])
    with _workbench(roots[0], app) as first, _workbench(roots[1], app) as second:
        bridges, launches, handoffs, edited = [], [], [], []
        try:
            for (host, coordinator, _), database in zip((first, second), databases, strict=True):
                failures = _begin_open(host, coordinator, database)
                _wait_until(app, lambda: host.project_open_worker is None)
                assert not failures
                preview = host.workbench.preview
                _wait_until(app, lambda: preview.workbench_surface.paging.query_ready)
                preview.workbench_surface.table.select_rows((0, 1, 2))
                edited.append(preview.selected_row_entry_keys()[1])
                bridge = WorkbenchBridge(host.context, preview, host.workbench)
                bridges.append(bridge)
                launch = bridge.start()
                launches.append(launch)
                _wait_until(app, lambda: bridge.status == "等待连接" or not bridge.active)
                assert bridge.active
                details = bridge.describe()
                handoffs.append(
                    codex_launch.prepare_launch(
                        details["project_id"],
                        launch,
                        details["project"],
                        variant=details["variant"],
                        source=details["source"],
                    )
                )
            a, b = launches
            workspace = handoffs[0].directory
            assert workspace == handoffs[1].directory and a != b
            assert b not in handoffs[0].url and a not in handoffs[1].url
            assert len(list((workspace / "knowledge").iterdir())) == 2
            script = workspace / "scripts/shared.py"
            script.write_text(_SCRIPT, encoding="utf-8")

            def execute(launch, operation):
                return run_script(app, _run_in_process, script, launch, operation, timeout=25)

            assert execute(a, "apply")["rows"][1] == ["Original 001", ""]
            assert execute(b, "undo") == {"error": "OPERATION_NOT_FOUND"}
            assert execute(b, "apply")["rows"][1] == ["Dwemer ruins", ""]
            assert execute(a, "undo")["rows"][1] == ["Original 001", "跨进程修改"]
            assert first[0].context.collection.snapshot(edited[0]).translation == ""
            assert second[0].context.collection.snapshot(edited[1]).translation == "跨进程修改"
            bridges[0].disconnect()
            _wait_until(app, lambda: _retired(a))
            assert execute(a, "apply") == {"error": "BINDING_EXPIRED"}
            assert execute(b, "undo")["rows"][1] == ["Dwemer ruins", "跨进程修改"]
        finally:
            for bridge in bridges:
                bridge.close()
            for launch in launches:
                try:
                    _wait_until(app, lambda: _retired(launch))
                except AssertionError:
                    revoke(launch)
                    raise


def test_isolated_sdk_edits_and_undo_across_connections_until_explicit_disconnect(tmp_path, monkeypatch, caplog):
    _require_logon_credentials()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    workspace = tmp_path / "合成 工作区"
    workspace.mkdir()
    documents = tmp_path / "我的文档"
    documents.mkdir()
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: documents)
    script = workspace / "修改 与撤销.py"
    script.write_text(_SCRIPT, encoding="utf-8")
    app = _application(monkeypatch)
    root = tmp_path / "data"
    database, _ = _create_batch_project(root, tmp_path)
    with _workbench(root, app) as (host, coordinator, _):
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None)
        assert not failures
        preview = host.workbench.preview
        surface = preview.workbench_surface
        _wait_until(app, lambda: surface.paging.query_ready)
        table = surface.table
        table.select_rows((0, 250, 599))
        edited_key = preview.selected_row_entry_keys()[1]
        bridge = WorkbenchBridge(host.context, preview, host.workbench)
        statuses = []
        bridge.status_changed.connect(statuses.append)
        launch = None
        try:
            launch = bridge.start()
            _wait_until(app, lambda: bridge.status == "等待连接" or not bridge.active)
            assert bridge.active and bridge.status == "等待连接", bridge.status
            assert "已连接" not in statuses
            details = bridge.describe()
            handoff = codex_launch.prepare_launch(
                details["project_id"], launch, details["project"], variant=details["variant"], source=details["source"]
            )
            assert handoff.directory == documents / "TransBridge" / "Codex" / "TransBridge 工作台"
            check = handoff.directory / "guides" / "sdk-1" / "check.py"
            assert str(check.relative_to(handoff.directory)) in handoff.command
            assert run_script(app, _run_in_process, check, launch, timeout=25) == {
                **{key: details[key] for key in ("project_id", "project", "variant", "source")},
                "variant_id": host.context.active_variant_id,
                "source_id": host.context.active_slot.source_id,
                "selected_count": 3,
                "editable": True,
            }
            _wait_until(app, lambda: "已断开（授权仍有效）" in statuses)
            _edit(table, 0, "token 是普通译文")
            table.clearSelection()
            current = (10, 11, 12, 300, 598)
            table.select_rows(current)

            current_keys = preview.selected_row_entry_keys()
            for action, before, after in (("apply", "", "跨进程修改"), ("undo", "跨进程修改", "")):
                statuses.clear()
                assert run_script(app, _run_in_process, script, launch, action, timeout=25) == {
                    "rows": [["Original 000", "token 是普通译文"], ["Original 250", before], ["Original 599", ""]],
                    "current": [f"Original {i:03}" for i in current],
                    "dirty": True,
                }
                _wait_until(app, lambda: "已断开（授权仍有效）" in statuses)
                assert statuses.index("正在连接") < statuses.index("已连接") < statuses.index("已断开（授权仍有效）")
                assert bridge.active
                assert host.context.collection.snapshot(edited_key).translation == after
                assert preview.selected_row_entry_keys() == current_keys

            bridge.disconnect()
            assert not bridge.active and bridge.status == "已断开"
            _wait_until(app, lambda: _retired(launch))
            assert run_script(app, _run_in_process, script, launch, "apply", timeout=25) == {"error": "BINDING_EXPIRED"}
            assert list(workspace.iterdir()) == [script]
            assert "token 是普通译文" not in caplog.text and "跨进程修改" not in caplog.text
        finally:
            bridge.close()
            if launch:
                try:
                    _wait_until(app, lambda: _retired(launch))
                except AssertionError:
                    revoke(launch)
                    raise
