"""Round trip one source through the SDK and a synthetic ParaTranz server."""

from dataclasses import replace
import os
from types import SimpleNamespace

import pytest

from tests.integration.workbench_api.test_codex_workflow import desktop as desktop_fixture
from tests.integration.workbench_api.test_workbench_scripts import run_script
from tests.ui.operations.test_categorized_upload_bridge import _Remote
from transbridge import sdk as tb
from transbridge.paratranz import batch_download_snapshot, project_upload
from transbridge.paratranz.service import ParaTranzService

desktop = desktop_fixture
pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]


def test_transfer_from_main_window_reconnects_and_reads_saved_candidates(desktop, monkeypatch):
    app, window, transport = desktop
    remote = _Remote()
    window.context.config.user_id = 7
    monkeypatch.setattr(project_upload, "ProjectUploadGateway", remote.gateway)
    monkeypatch.setattr(batch_download_snapshot, "FilePublicationGateway", lambda _config: remote)
    monkeypatch.setattr(
        ParaTranzService,
        "from_config",
        lambda _config: SimpleNamespace(list_projects=lambda **_: [SimpleNamespace(project_id=42)], close=lambda: None),
    )

    def task(action, **params):
        # Each operation uses an independent script connection to the same launch.
        with transport.connect(transport.launch_id) as client:
            handle = client.ops.tasks.start(action, params, operation_id=tb.new_operation_id())
            completed = handle.wait(timeout=10)
            assert completed.status == "completed", completed
            return completed

    def publish():
        compared = task("paratranz.compare_files", project_id=42, mode="orig_only")
        (file,) = compared.result.files
        assert not remote.writes
        uploaded = task("paratranz.upload", preview_task_id=compared.id, file_keys=[file.file_key], confirmed=True)
        assert uploaded.result.success_count == 1

    run_script(app, publish)
    (file,) = remote.files.values()
    first, *rest = file.entries
    translated = replace(first, translation="工作台下载测试", stage=1)
    remote.files[file.file_id] = replace(file, entries=(translated, *rest))

    def download():
        plan = task("paratranz.preview_download", project_id=42)
        persisted = task("paratranz.download", preview_task_id=plan.id, confirmed=True)
        assert persisted.result.updated_count == 1 and not persisted.result.partial
        saved = task("translation.results", result_id=persisted.result.result_id)
        assert saved.result.mode == "download" and saved.result.rows[0].text == "工作台下载测试"
        assert any(row.result_id == saved.result.result_id for row in task("translation.history").result.rows)
        return saved.result.result_id

    result_id = run_script(app, download)
    entry = next(iter(window.context.collection))
    assert entry.translation == "工作台下载测试"
    success = window.context.project_commands.update_entry(
        entry.identity, window.context.runtime_context, translation="用户后续手改", stage=1
    )
    assert success.is_success
    reads = list(remote.reads)
    run_script(app, lambda: task("translation.merge", result_id=result_id))
    assert window.context.collection.get(entry.identity).translation == "用户后续手改"
    assert remote.reads == reads
    assert len(remote.writes) == 1 and window.tool_windows.assistant_panel is None
