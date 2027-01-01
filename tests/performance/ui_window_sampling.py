"""Interleaved FR24 window opens and nearest-rank percentiles, independent of Qt."""

from collections.abc import Callable, Sequence
from typing import NamedTuple


class WindowSample(NamedTuple):
    elapsed: float
    construct: float
    show: float
    live: int
    closed: int


def percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction + 0.999999) - 1))
    return ordered[index]


def compare_window_opens(
    measure: Callable[[bool], WindowSample],
    *,
    offscreen: bool,
    warmup: int,
    repetitions: int,
    progress: Callable[[str], None],
) -> dict:
    # Offscreen window opens vary with host load. The second-slowest of 20
    # timings is sensitive to brief spikes. Pool three fixed blocks there.
    # The 10k-row Windows profile still uses a single block.
    groups = 3 if offscreen else 1
    baseline: list[WindowSample] = []
    final: list[WindowSample] = []
    summaries = []
    for group in range(groups):
        for index in range(warmup + repetitions):
            if index % 5 == 0:
                progress(f"window_open group {group + 1}/{groups} pairs {index}/{warmup + repetitions}")
            # Alternate the first opener within and across blocks.
            for injected in (True, False) if (group + index) % 2 else (False, True):
                sample = measure(injected)
                if index >= warmup:
                    (final if injected else baseline).append(sample)
        summaries.append({
            "baseline_p95_s": percentile([s.elapsed for s in baseline[-repetitions:]], 0.95),
            "final_p95_s": percentile([s.elapsed for s in final[-repetitions:]], 0.95),
        })

    result = {
        "groups": summaries,
        "final_live_subscriptions_max": max(s.live for s in final),
        "final_closed_subscriptions_max": max(s.closed for s in final),
    }
    for label, series in (("baseline", baseline), ("final", final)):
        for phase, values in (
            ("", [s.elapsed for s in series]),
            ("_construct", [s.construct for s in series]),
            ("_show", [s.show for s in series]),
        ):
            result[f"{label}{phase}_samples_s"] = values
            result[f"{label}{phase}_p95_s"] = percentile(values, 0.95)
    return result
