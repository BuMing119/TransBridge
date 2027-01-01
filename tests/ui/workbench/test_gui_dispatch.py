# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Cross the queued Qt boundary with a window grant and a real worker thread."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from threading import Event, get_ident

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QWidget
import pytest

from transbridge.application.workbench_api.scopes import Grant
from transbridge.sdk.protocol import WorkbenchError
from transbridge.ui.coordinators.workbench_dispatch import GuiDispatch


@contextmanager
def _queued(dispatch, callback):
    grant = Grant(binding="window", scope="selection", launch=())
    admitted, waiting = Event(), Event()

    def check():
        grant.check()
        # A check while the event loop is still paused means the worker has reached its wait.
        if admitted.is_set():
            waiting.set()
        admitted.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(dispatch.call, callback, check)
        try:
            assert waiting.wait(3)
            assert not future.done()
            yield grant, future
        finally:
            grant.revoked.set()


def test_worker_executes_only_on_owner_thread(own_window):
    dispatch = GuiDispatch(own_window(QWidget()))
    with _queued(dispatch, get_ident) as (_, future):
        QCoreApplication.sendPostedEvents(dispatch, QEvent.Type.MetaCall)
        assert future.result(timeout=3) == get_ident()


@pytest.mark.parametrize("release_worker_first", [False, True])
def test_revoke_before_delivery_discards_work_even_if_the_worker_has_returned(own_window, release_worker_first):
    dispatch = GuiDispatch(own_window(QWidget()))
    applied = Event()
    with _queued(dispatch, applied.set) as (grant, future):
        grant.revoked.set()
        if not release_worker_first:
            QCoreApplication.sendPostedEvents(dispatch, QEvent.Type.MetaCall)
        with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
            future.result(timeout=3)
        QCoreApplication.sendPostedEvents(dispatch, QEvent.Type.MetaCall)
        assert not applied.is_set()


@pytest.mark.parametrize("revoke", [True, False])
def test_closing_window_releases_pending_work_without_an_event_loop(own_window, revoke):
    window = own_window(QWidget())
    dispatch = GuiDispatch(window)
    applied = Event()
    with _queued(dispatch, applied.set) as (grant, future):
        if revoke:
            grant.revoked.set()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
        with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
            future.result(timeout=3)
        with pytest.raises(WorkbenchError, match="BINDING_EXPIRED"):
            dispatch.call(applied.set, grant.check)
        assert not applied.is_set()


@pytest.mark.parametrize("failure", [ValueError("command failed"), TimeoutError("command timed out")])
def test_command_exception_reaches_worker_unchanged(own_window, failure):
    def fail():
        raise failure

    dispatch = GuiDispatch(own_window(QWidget()))
    with _queued(dispatch, fail) as (_, future):
        QCoreApplication.sendPostedEvents(dispatch, QEvent.Type.MetaCall)
        with pytest.raises(type(failure)) as caught:
            future.result(timeout=3)
        assert caught.value is failure
