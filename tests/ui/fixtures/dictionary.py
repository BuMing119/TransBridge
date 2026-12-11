"""Wait for dictionary workers while delivering their queued GUI signals."""

from time import monotonic

from PyQt6.QtTest import QTest


def wait_for_dictionary(panel):
    deadline = monotonic() + 5
    while panel.view.lookup_pending and monotonic() < deadline:
        QTest.qWait(5)
    assert not panel.view.lookup_pending
