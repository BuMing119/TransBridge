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
from tests.integration.workbench_api.test_workbench_scripts import _edit, run_script
from transbridge.infra.workbench_ipc.discovery import revoke
from transbridge.sdk import _credentials, _discovery
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]

_SCRIPT = """
import json
from transbridge import sdk as tb

try:
    with tb.connect() as app:
        target = app.context.capture_selection(at="launch")
        rows = [(row.original, row.translation) for row in target.entries(page_size=1)]
        denied = None
        try:
            app.context.capture_selection()
        except tb.WorkbenchError as error:
            denied = error.code
        print(json.dumps({"rows": rows, "current": denied, "dirty": app.context.snapshot().dirty}))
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


def _read_in_process(script, launch):
    result = subprocess.run(
        [sys.executable, "-I", "-m", "transbridge.sdk", "--launch", launch, str(script)],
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


def test_isolated_sdk_reads_original_selection_until_explicit_disconnect(tmp_path, monkeypatch, caplog):
    _require_logon_credentials()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    workspace = tmp_path / "合成 工作区"
    workspace.mkdir()
    script = workspace / "读取 三条.py"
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
        bridge = WorkbenchBridge(host.context, preview, host.workbench)
        statuses = []
        bridge.status_changed.connect(statuses.append)
        launch = None
        try:
            launch = bridge.start(scope="selection", control=False, references=False, propose=False)
            _wait_until(app, lambda: bridge.status == "等待连接" or not bridge.active)
            assert bridge.active and bridge.status == "等待连接", bridge.status
            assert "已连接" not in statuses
            _edit(table, 0, "token 是普通译文")
            table.clearSelection()
            table.select_rows(range(10, 15))

            expected = {
                "rows": [["Original 000", "token 是普通译文"], ["Original 250", ""], ["Original 599", ""]],
                "current": "SCOPE_DENIED",
                "dirty": True,
            }
            for _ in range(2):
                statuses.clear()
                assert run_script(app, _read_in_process, script, launch, timeout=25) == expected
                _wait_until(app, lambda: "已断开（授权仍有效）" in statuses)
                assert statuses.index("正在连接") < statuses.index("已连接") < statuses.index("已断开（授权仍有效）")
                assert bridge.active
            assert len(preview.selected_row_entry_keys()) == 5

            bridge.disconnect()
            assert not bridge.active and bridge.status == "已断开"
            _wait_until(app, lambda: _retired(launch))
            assert run_script(app, _read_in_process, script, launch, timeout=25) == {"error": "BINDING_EXPIRED"}
            assert list(workspace.iterdir()) == [script]
            assert "token 是普通译文" not in caplog.text
        finally:
            bridge.close()
            if launch:
                try:
                    _wait_until(app, lambda: _retired(launch))
                except AssertionError:
                    revoke(launch)
                    raise
