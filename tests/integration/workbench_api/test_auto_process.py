"""Start a real offline Windows GUI from two fresh SDK interpreters, then close and reconnect."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

import pytest

from tests.integration.workbench_api.test_desktop_connection import _require_logon_credentials
from transbridge.ui.coordinators import agent_setup, agent_workspace

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop connection")]


def _stop(root):
    (root / "stop").touch()
    deadline = monotonic() + 10
    while monotonic() < deadline:
        started = {path.name.split("-")[-1] for path in root.glob("started-*")}
        if started and all((root / f"exit-{pid}").exists() for pid in started):
            if not any((root / "local/TransBridge").glob("workbench-*/*/endpoint.json")):
                return
        sleep(0.05)
    stacks = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in root.glob("shutdown-*.log"))
    pytest.fail(f"The isolated workbench did not exit and retire its endpoints\n{stacks}")


def test_two_fresh_chats_cold_start_one_gui_then_reconnect_after_exit(tmp_path, monkeypatch):
    _require_logon_credentials()
    root = tmp_path / "隔离的 TB"
    (root / "local").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(root / "local"))
    monkeypatch.setattr(agent_workspace, "documents_directory", lambda: root / "Documents")
    handoff = agent_setup.prepare_workspace()
    namespace = uuid4().hex
    probe = Path(__file__).with_name("_auto_process.py")
    guide = (handoff.directory / "guides" / "CONNECT.md").read_text(encoding="utf-8")
    assert "-I -m transbridge.sdk --auto" in guide
    assert "guides/CONNECT.md" in (handoff.directory / "AGENTS.md").read_text(encoding="utf-8")

    def invoke(*args, expected=0):
        result = subprocess.run(
            [sys.executable, "-I", probe, root, namespace, *args],
            cwd=handoff.directory,
            capture_output=True,
            timeout=45,
        )
        failure = root / "failure.txt"
        if failure.exists():
            pytest.fail(failure.read_text(encoding="utf-8"))
        assert result.returncode == expected, (result.stdout, result.stderr)
        return json.loads(result.stdout)

    assert invoke("--windows") == {"windows": []}
    assert not list(root.glob("started-*"))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(lambda _: invoke("--auto"), range(2))
        assert first["window_id"] == second["window_id"]
        assert first["launch_id"] != second["launch_id"]
        assert first["project_id"] is None and second["selected_count"] == 0
        assert len(list(root.glob("started-*"))) == 1
        windows = invoke("--windows")["windows"]
        assert len(windows) == 1 and windows[0]["window_id"] == first["window_id"]
        assert "ticket" not in windows[0] and "launch_id" not in windows[0]
        for session in (first, second):
            result = invoke("--launch", session["launch_id"], "guides/sdk-1/check.py")
            assert result["project_id"] is None
    finally:
        if list(root.glob("started-*")):
            _stop(root)
    assert invoke("--windows") == {"windows": []}
    assert invoke("--auto", "--window", first["window_id"], expected=1)["error"] == "WINDOW_NOT_FOUND"
    (root / "stop").unlink()
    try:
        third = invoke("--auto")
        assert third["window_id"] != first["window_id"]
        assert third["launch_id"] not in (first["launch_id"], second["launch_id"])
        assert len(list(root.glob("started-*"))) == 2
    finally:
        _stop(root)
