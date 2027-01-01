"""Prevent partial or unmeasured FR24 runs from passing as native acceptance."""

import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from . import test_ui_foundation_performance as suite
from .ui_foundation_checks import check_native_measurements, check_theme_switch


def test_native_request_does_not_run_a_reduced_offscreen_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("TRANSBRIDGE_UI_FOUNDATION_AUTHORITATIVE", "1")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    with patch.object(suite, "_run_final_profile", side_effect=AssertionError("started reduced profile")):
        with pytest.raises(pytest.fail.Exception, match="QT_QPA_PLATFORM=windows"):
            suite.test_final_gui_foundation_profile_enforces_all_versioned_budgets(tmp_path)


def test_native_request_without_qt_fails_instead_of_skipping(monkeypatch, tmp_path):
    monkeypatch.setenv("TRANSBRIDGE_UI_FOUNDATION_AUTHORITATIVE", "1")
    monkeypatch.setenv("QT_QPA_PLATFORM", "windows")
    with patch.object(suite.importlib.util, "find_spec", return_value=None):
        with pytest.raises(pytest.fail.Exception, match="PyQt6"):
            suite.test_final_gui_foundation_profile_enforces_all_versioned_budgets(tmp_path)


@pytest.mark.parametrize("missing", ["entry_count", "rss_warmed_bytes", "rss_after_bytes", "heartbeat_max_ms"])
def test_native_profile_rejects_smoke_size_missing_memory_and_single_long_stall(missing):
    profile = {"entry_count": 10_000, "platform_plugin": "windows"}
    lifecycle = {"rss_warmed_bytes": 1000, "rss_after_bytes": 1100}
    timings = {"heartbeat_p95_ms": 80, "heartbeat_max_ms": 190}
    result = {"authority": "windows-visible", "profile": profile, "lifecycle": lifecycle, "hot_switch": timings}
    check_native_measurements(result, expected_entries=10_000)
    if missing == "entry_count":
        profile[missing] = 48
    elif missing == "heartbeat_max_ms":
        timings[missing] = 201
    else:
        lifecycle[missing] = 0
    with pytest.raises(AssertionError, match=missing):
        check_native_measurements(result, expected_entries=10_000)


def test_native_fixture_rejects_a_hidden_table_despite_a_full_model():
    from tests.ui.fixtures.ui_foundation_window_tree import RepresentativeWindowTree

    table = SimpleNamespace(rowCount=lambda: 10_000, isVisible=lambda: False)
    window = SimpleNamespace(
        isVisible=lambda: True,
        isMinimized=lambda: False,
        windowHandle=lambda: SimpleNamespace(isExposed=lambda: True),
        workbench=SimpleNamespace(preview=SimpleNamespace(_table=table)),
    )
    tree = RepresentativeWindowTree(SimpleNamespace(entry_count=10_000, platform_plugin="windows"), window, (), None)
    with pytest.raises(RuntimeError, match="table"):
        tree.check_visible()


def test_fixture_loads_all_rows_in_one_render_session():
    pytest.importorskip("PyQt6")
    # Keep QApplication, the global font and the test windows inside the child.
    code = """
from PyQt6.QtWidgets import QApplication
from tests.ui.fixtures.ui_foundation_window_tree import build_representative_window_tree
from transbridge.ui.workbench.translation_table import TranslationTable

app = QApplication([])
loads = []
render = TranslationTable.start_render

def record(table, session, *args, **kwargs):
    if session.entries:
        loads.append(len(session.entries))
    return render(table, session, *args, **kwargs)

TranslationTable.start_render = record
tree = build_representative_window_tree(entry_count=48)
try:
    tree.show()
    print(loads)
finally:
    tree.close()
"""
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=suite.REPO_ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "[48]"


@pytest.mark.parametrize(
    ("status", "scheme", "revision"),
    [("failed", "dark", 2), ("unchanged", "dark", 2), ("applied", "light", 2), ("applied", "dark", 1)],
)
def test_rejected_or_stale_theme_cannot_count_as_a_fast_switch(status, scheme, revision):
    snapshot = SimpleNamespace(effective_scheme=SimpleNamespace(value=scheme), revision=2)
    result = SimpleNamespace(status=SimpleNamespace(value=status), snapshot=snapshot, diagnostics=())
    with pytest.raises(AssertionError):
        check_theme_switch(
            result,
            SimpleNamespace(mode=SimpleNamespace(value="dark")),
            table=SimpleNamespace(theme_revision=revision),
            theme_view=SimpleNamespace(diagnostics=()),
        )
