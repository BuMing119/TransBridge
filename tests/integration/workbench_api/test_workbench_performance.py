"""Synthetic SDK timings with loopback transport or a separate Windows named-pipe client."""

from collections import Counter
import gc
import json
import os
import sqlite3
import subprocess
import sys
from threading import current_thread, get_ident
from time import perf_counter

from PyQt6.QtCore import QTimer
import pytest

from tests.integration.gui.test_project_paged_workbench import (
    _CONTEXT,
    _application,
    _begin_open,
    _services,
    _wait_until,
    _workbench,
)
from tests.integration.workbench_api import sdk_benchmark
from tests.integration.workbench_api.test_desktop_connection import _require_logon_credentials, _retired
from tests.integration.workbench_api.test_workbench_scripts import Loopback, run_script
from tests.performance import measure
from tests.plugin_fixtures import write_plugin
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.infra.workbench_ipc.discovery import revoke
from transbridge.persistence.project_store import reads
from transbridge.persistence.project_store.paths import project_path
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch

pytestmark = [pytest.mark.integration, pytest.mark.slow]


def _registered_project(root, total):
    source = write_plugin(
        root / "Synthetic.esp",
        [(0x800 + i, f"Item{i:06}", f"Synthetic original {i:06}") for i in range(total)],
    )
    services = _services(root)
    try:
        result = services.gui_project_commands.create_project(
            ProjectProvisioningRequest("SDK performance", source=ProjectSourceRequest(str(source))), _CONTEXT
        )
        assert result.is_success, result.diagnostics
        return project_path(root, services.project_lifecycle.active.project_ref.identity)
    finally:
        services.close()


def _observe_reads(monkeypatch):
    """Count work after the existing resident table is ready, excluding project preload."""
    counts = Counter()
    gui_thread = get_ident()
    decode = reads.decode_entry
    connect = sqlite3.connect

    def decode_entry(row):
        counts["decoded"] += 1
        if get_ident() == gui_thread:
            counts["gui_decoded"] += 1
        return decode(row)

    def trace(statement):
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            counts["queries"] += 1

    def open_measured(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(reads, "decode_entry", decode_entry)
    monkeypatch.setattr(sqlite3, "connect", open_measured)
    return counts


def _observe_gui_calls(monkeypatch):
    dispatch = GuiDispatch.call
    durations = []

    def call(self, callback, check):
        def timed():
            started = perf_counter()
            try:
                return callback()
            finally:
                durations.append((perf_counter() - started) * 1000)

        return dispatch(self, timed, check)

    monkeypatch.setattr(GuiDispatch, "call", call)
    return durations


def _isolated_sdk(launch_id, total, phase):
    command = [sys.executable, "-I", "-m", "transbridge.sdk", "--launch", launch_id]
    result = subprocess.run(
        [*command, sdk_benchmark.__file__, str(total), phase],
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _exercise_sdk(loopback, launch_id, total, counts):
    def connect():
        return loopback.connect(launch_id)

    if loopback is None:
        metrics = _isolated_sdk(launch_id, total, "probe")
    else:
        metrics = sdk_benchmark.probe(connect, total, counts)
    metrics["snapshot_ms"] = measure.summarize(metrics["snapshot_ms"], unit="ms")
    metrics["early_read"] = dict(counts)
    assert counts["decoded"] < total
    counts.clear()
    if loopback is None:
        metrics.update(_isolated_sdk(launch_id, total, "scan"))
    else:
        metrics.update(sdk_benchmark.scan(connect, total))
    metrics["scan_read"] = dict(counts)
    assert counts["decoded"] <= total
    assert 0 < counts["queries"] < total
    return metrics


@pytest.mark.parametrize(
    ("total", "named_pipe"),
    [
        (10_000, False),
        (100_000, False),
        pytest.param(
            100_000,
            True,
            id="named-pipe",
            marks=pytest.mark.skipif(
                os.name != "nt" or os.getenv("TRANSBRIDGE_WORKBENCH_PIPE_BENCHMARK") != "1",
                reason="Set TRANSBRIDGE_WORKBENCH_PIPE_BENCHMARK=1 to measure the Windows SDK process.",
            ),
        ),
    ],
)
def test_offscreen_selection_and_streaming_cost(tmp_path, monkeypatch, total, named_pipe):
    """Report machine-dependent timings separately from deterministic read bounds."""
    if named_pipe:
        _require_logon_credentials()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = _application(monkeypatch)
    database = _registered_project(tmp_path, total)
    with _workbench(tmp_path, app) as (host, coordinator, _services):
        started = perf_counter()
        failures = _begin_open(host, coordinator, database)
        _wait_until(app, lambda: host.project_open_worker is None, timeout=30)
        assert not failures, failures
        preview = host.workbench.preview
        surface = preview.workbench_surface
        opened = perf_counter()
        _wait_until(app, lambda: surface.paging.query_ready and surface.paging.statistics is not None, timeout=90)
        loaded = perf_counter()
        table = surface.table
        indexes = sdk_benchmark.selected_indexes(total)
        table.select_rows(indexes, replace=True)
        app.processEvents()
        assert table.viewport_rows()[1] < indexes[1]
        loopback = None if named_pipe else Loopback()
        bridge = WorkbenchBridge(host.context, preview, host.workbench, transport_factory=loopback)
        counts = _observe_reads(monkeypatch)
        durations = _observe_gui_calls(monkeypatch)
        heartbeats = []
        rss = []
        process = measure.psutil.Process() if measure.psutil is not None else None
        gc_started = {}
        gc_pauses = []

        def observe_gc(phase, info):
            if phase == "start":
                gc_started[get_ident()] = perf_counter()
            elif (start := gc_started.pop(get_ident(), None)) is not None:
                gc_pauses.append((start, perf_counter(), info["generation"], current_thread().name, counts["decoded"]))

        def heartbeat():
            heartbeats.append(perf_counter())
            if process is not None:
                rss.append(process.memory_info().rss)

        timer = QTimer()
        timer.timeout.connect(heartbeat)
        gc.callbacks.append(observe_gc)
        launch_id = None
        try:
            heartbeat()
            timer.start(5)
            launch = perf_counter()
            launch_id = bridge.start(scope="source", control=False, references=False, propose=False)
            launch_ms = (perf_counter() - launch) * 1000
            _wait_until(app, lambda: bridge.status == "等待连接" or not bridge.active)
            assert bridge.active, bridge.status
            metrics = run_script(app, _exercise_sdk, loopback, launch_id, total, counts, timeout=250)
            heartbeat()
        finally:
            gc.callbacks.remove(observe_gc)
            timer.stop()
            bridge.close()
            if named_pipe and launch_id:
                try:
                    _wait_until(app, lambda: _retired(launch_id))
                except AssertionError:
                    revoke(launch_id)
                    raise
        assert len(heartbeats) > 2
        gaps = [(end - start) * 1000 for start, end in zip(heartbeats, heartbeats[1:])]
        longest = gaps.index(max(gaps))
        gc_in_gap = sum(
            min(end, heartbeats[longest + 1]) - max(start, heartbeats[longest])
            for start, end, *_ in gc_pauses
            if end > heartbeats[longest] and start < heartbeats[longest + 1]
        )
        metrics.update(
            rows=total,
            transport="named_pipe" if named_pipe else "loopback",
            project_open_s=opened - started,
            preload_s=loaded - opened,
            launch_ms=launch_ms,
            gui_callback_ms=measure.summarize(durations, unit="ms"),
            heartbeat_gap_ms=measure.summarize(gaps, unit="ms"),
            gc_in_max_gap_ms=gc_in_gap * 1000,
            long_collections=[
                {"ms": (end - start) * 1000, "generation": gen, "thread": thread, "rows_read": rows}
                for start, end, gen, thread, rows in gc_pauses
                if end - start >= 0.05
            ],
            sampled_peak_rss_bytes=max(rss) if rss else None,
            sampled_extra_rss_bytes=max(rss) - rss[0] if rss else None,
        )
        print(json.dumps(metrics, sort_keys=True))
        assert not metrics["early_read"].get("gui_decoded")
        assert not metrics["scan_read"].get("gui_decoded")
