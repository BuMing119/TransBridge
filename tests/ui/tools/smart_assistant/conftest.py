# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Keep exceptions raised by Qt callbacks attributable to the running test."""

import sys
import traceback

from PyQt6 import sip
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication
import pytest

_CALLBACKS = pytest.StashKey()


@pytest.fixture(autouse=True)
def release_assistant_windows(own_window):
    # A test can create free-standing cards as well as a panel. Only take
    # ownership of new Python-owned roots, never Qt internals or shared windows.
    existing = QApplication.topLevelWidgets()
    yield
    for window in QApplication.topLevelWidgets():
        if sip.isdeleted(window) or window in existing or window.parent() is not None:
            continue
        if sip.ispyowned(window):
            own_window(window)
        else:
            # deleteLater() transfers ownership to Qt. Deliver only an
            # already posted deletion for this root, without running timers.
            QApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    # With Python's default hook PyQt can abort the process from a slot
    # before pytest releases its output capture.
    failures = []

    def record(kind, error, tb):
        failures.append("".join(traceback.format_exception(kind, error, tb)))

    item.stash[_CALLBACKS] = sys.excepthook, failures
    sys.excepthook = record


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    # Keep recording until the outermost fixture (including monkeypatch) is done.
    previous, failures = item.stash[_CALLBACKS]
    try:
        result = yield
    except BaseException:
        if failures:
            item.add_report_section("teardown", "Qt callback exceptions", "\n".join(failures))
        raise
    finally:
        sys.excepthook = previous
        del item.stash[_CALLBACKS]
    if failures:
        pytest.fail("Unhandled Qt callback exception(s)\n" + "\n".join(failures), pytrace=False)
    return result
