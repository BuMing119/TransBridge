"""Validity checks for the measured FR24 workload and the Windows acceptance report."""

from .benchmark_cases import THRESHOLDS_V1


def check_native_measurements(result: dict, *, expected_entries: int) -> None:
    assert result["authority"] == "windows-visible", "native run returned a partial profile"
    profile = result["profile"]
    assert profile["platform_plugin"] == "windows", profile
    assert profile["entry_count"] == expected_entries, f"entry_count: {profile['entry_count']}"
    for field in ("rss_warmed_bytes", "rss_after_bytes"):
        assert result["lifecycle"][field] > 0, f"missing RSS measurement: {field}"
    longest = result["hot_switch"]["heartbeat_max_ms"]
    # NFR1.4 also caps the longest gap, even if a single stall falls outside P95.
    assert longest <= THRESHOLDS_V1.ui_heartbeat_p95_ms, f"heartbeat_max_ms: {longest:.1f}"


def check_theme_switch(result, preference, *, table, theme_view) -> None:
    # Failed or unchanged requests can return the previous non-empty snapshot.
    assert result.status.value == "applied", (result.status, result.diagnostics)
    assert result.snapshot is not None
    assert result.snapshot.effective_scheme.value == preference.mode.value
    assert table.theme_revision == result.snapshot.revision, "workbench missed theme revision"
    assert not theme_view.diagnostics, theme_view.diagnostics
