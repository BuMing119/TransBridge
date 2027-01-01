"""The fixed FR24 comparison includes every measured pair, even a slow block."""

import pytest

from .ui_window_sampling import WindowSample, compare_window_opens


@pytest.mark.parametrize(("offscreen", "groups", "rank"), [(False, 1, 19), (True, 3, 57)])
def test_window_open_profile_pools_all_pairs_and_excludes_only_warmups(offscreen, groups, rank):
    calls = []

    def measure(injected):
        group, index = divmod(len(calls) // 2, 22)
        calls.append(injected)
        duration = 999 if index < 2 else group * 20 + index - 1
        elapsed = duration + (100 if injected else 0)
        return WindowSample(elapsed, elapsed - 1, 1, duration, 0)

    result = compare_window_opens(measure, offscreen=offscreen, warmup=2, repetitions=20, progress=lambda _: None)
    assert len(calls) == 44 * groups
    assert calls[:4] == [False, True, True, False]
    if offscreen:
        assert calls[44:48] == [True, False, False, True]
    assert result["groups"] == [
        {"baseline_p95_s": 19 + 20 * index, "final_p95_s": 119 + 20 * index} for index in range(groups)
    ]
    assert result["baseline_samples_s"] == list(range(1, 20 * groups + 1))
    assert result["final_samples_s"] == list(range(101, 20 * groups + 101))
    assert result["baseline_p95_s"] == rank
    assert result["final_p95_s"] == 100 + rank
    assert result["final_construct_p95_s"] == 99 + rank
    assert result["final_show_p95_s"] == 1
    assert result["final_live_subscriptions_max"] == 20 * groups
    assert result["final_closed_subscriptions_max"] == 0
