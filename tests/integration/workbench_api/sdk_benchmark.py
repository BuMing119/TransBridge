"""Shared workload for in-process and isolated Python SDK measurements."""

import json
import sys
from time import perf_counter


def _timed(callback):
    started = perf_counter()
    value = callback()
    return value, (perf_counter() - started) * 1000


def selected_indexes(total):
    return 0, total // 2, total - 1


def probe(connect, total, counts=None):
    selected = tuple(f"Synthetic original {index:06}" for index in selected_indexes(total))
    client, connect_ms = _timed(connect)
    with client:

        def snapshot():
            state = client.context.snapshot()
            assert state.count == total and state.selected_count == len(selected)

        first = _timed(snapshot)[1]
        samples = [_timed(snapshot)[1] for _ in range(30)]
        if counts is not None:
            assert counts["decoded"] == 0
        started = perf_counter()
        selection = client.context.capture_selection(at="launch")
        assert tuple(row.original for row in selection.entries()) == selected
        selection_ms = (perf_counter() - started) * 1000
        if counts is not None:
            assert counts["decoded"] <= len(selected)

        started = perf_counter()
        with client.data.entries.scan(scope="source", fields=("original",)) as rows:
            assert next(rows).original == "Synthetic original 000000"
            cancelling = perf_counter()
        return {
            "connect_ms": connect_ms,
            "first_snapshot_ms": first,
            "snapshot_ms": samples,
            "selection_ms": selection_ms,
            "first_page_ms": (cancelling - started) * 1000,
            "cancel_ms": (perf_counter() - cancelling) * 1000,
        }


def scan(connect, total):
    client, reconnect_ms = _timed(connect)
    with client:
        started = perf_counter()
        seen = 0
        with client.data.entries.scan(scope="source", fields=("original", "translation"), page_size=200) as rows:
            for row in rows:
                assert row.original == f"Synthetic original {seen:06}"
                assert not row.translation
                seen += 1
        assert seen == total
        return {"reconnect_ms": reconnect_ms, "scan_s": perf_counter() - started}


if __name__ == "__main__":
    from transbridge import sdk

    size = int(sys.argv[1])
    metrics = {"probe": probe, "scan": scan}[sys.argv[2]](sdk.connect, size)
    print(json.dumps(metrics))
