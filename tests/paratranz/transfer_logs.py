"""Read a single isolated ParaTranz log group after the background queue drains."""

from contextlib import contextmanager
import json

from transbridge.application.local_logs import configure_logs, read_events, shutdown_logs


@contextmanager
def capture_transfer(root):
    configure_logs(root)
    try:
        yield
    finally:
        shutdown_logs()


def read_transfer(root):
    (summary,) = (root / "paratranz").glob("*/summary.log")
    data = json.loads(summary.read_text(encoding="utf-8"))
    assert data["complete"]
    return data, list(read_events(summary.parent))


def detail_rows(events, kind):
    return [row for event in events if event["kind"] == kind for row in event["rows"]]
