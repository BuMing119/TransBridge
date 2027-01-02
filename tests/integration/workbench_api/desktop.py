# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Synthetic Qt workbench with the window's real task queue, replacing only the OS pipe."""

from contextlib import contextmanager
from types import SimpleNamespace

from tests.integration.workbench_api.test_workbench_scripts import _connected_workbench
from transbridge.application.tasks import TaskRuntime
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.bootstrap.runtime import UseCaseRegistry
from transbridge.config.text_encoding import TextEncodings
from transbridge.ui.coordinators.mod_tasks import ModTasks


@contextmanager
def desktop(tmp_path, monkeypatch, *, sample=False):
    with _connected_workbench(tmp_path, monkeypatch, sample=sample) as parts:
        _, host, _, bridge, _ = parts
        ctx = host.context
        ctx.dictionary_base_dir = tmp_path / "dictionary"
        services = UseCaseRegistry({
            "project_catalog": ctx.project_catalog,
            "text_encoding_defaults": SimpleNamespace(load=TextEncodings),
        })
        runtime = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock())
        host.workbench.app_runtime = SimpleNamespace(tasks=runtime, use_cases=services, settings={})
        ctx.mod_tasks = ModTasks(ctx, host.workbench)
        try:
            yield parts
        finally:
            bridge.disconnect()
            ctx.mod_tasks.close()
            runtime.close()
