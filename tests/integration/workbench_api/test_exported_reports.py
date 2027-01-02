# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read public Excel catalog pages through the SDK and the desktop task queue."""

from datetime import datetime
import os

import pytest

from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb

pytestmark = pytest.mark.integration
_ACTION = "translation.exported_reports"


def test_exported_reports_page_across_plugins_without_exposing_task_data(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch) as (app, host, _, bridge, loopback):
        root = tmp_path / "private-account"
        monkeypatch.setattr("transbridge.ai_translator.report_history.get_data_dir", lambda: str(root))
        old = "Legacy_translate_report_20240102_123456.xlsx"
        mixed = "mixed-report-fedcba9876543210.xlsx"
        for plugin, name, day in (("First", old, 10), ("Second", mixed, 8), ("First", "other.xlsx", 4)):
            directory = root / "ai_translator" / plugin / "reports"
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / name
            path.write_bytes(b"private translation")
            modified = datetime(2024, 1, day, 12).timestamp()
            os.utime(path, (modified, modified))
        other_task = root / "task-store" / "artifacts" / "another-session" / "reports"
        other_task.mkdir(parents=True)
        (other_task / "private.xlsx").touch()
        launch = bridge.start()

        def inspect():
            with loopback.connect(launch) as client:
                tasks = client.ops.tasks
                assert not tasks.actions()[_ACTION].write

                def read(**params):
                    return tasks.start(_ACTION, params, operation_id=tb.new_operation_id()).wait().result

                first = read(limit=1)
                last = read(offset=first.next_offset)
                assert first.total == last.total == 3 and last.next_offset is None
                files = first.files + last.files
                assert [(row.name, row.mode, row.esp_stem) for row in files] == [
                    (mixed, "混合", "Second"),
                    ("other.xlsx", "?", "First"),
                    (old, "翻译", "Legacy"),
                ]
                assert files[-1].timestamp == "2024-01-02T12:34:56"
                assert all(row.size == len(b"private translation") for row in files)
                assert all(set(row) == {"name", "mode", "esp_stem", "timestamp", "size"} for row in files)
                assert set(first) == {"files", "total", "next_offset"}
                assert all(secret not in str(files) for secret in ("private-account", "private translation", launch))
                assert not read(offset=3).files
                for params in ({"offset": -1}, {"limit": 101}, {"limit": True}, {"path": "other"}):
                    with pytest.raises(tb.WorkbenchError):
                        read(**params)

        run_script(app, inspect)
        assert not host.context.dirty
