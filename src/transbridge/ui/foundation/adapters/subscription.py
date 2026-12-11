# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
import weakref

from PyQt6.QtCore import QObject

from ..theme_service import ThemeService, ThemeSnapshot

ThemeCallback = Callable[[ThemeSnapshot], None]


class ThemeSubscription:
    """Idempotent signal connection handle owned by one QObject lifecycle."""

    def __init__(
        self,
        service: ThemeService,
        owner: QObject,
        callback: ThemeCallback,
        on_close: Callable[[ThemeSubscription], None],
        on_error: Callable[[str], None],
    ) -> None:
        self._service_ref = weakref.ref(service)
        self._owner_ref = weakref.ref(owner)
        self._on_close = on_close
        self._on_error = on_error
        self._closed = False
        bound_callback = getattr(callback, "__self__", None) is not None
        self._callback = None if bound_callback else callback
        self._callback_ref = weakref.WeakMethod(callback) if bound_callback else None

        def dispatch(_revision: int, snapshot: ThemeSnapshot) -> None:
            if self._closed or self._owner_ref() is None:
                self.close()
                return
            target = self._callback_ref() if self._callback_ref is not None else self._callback
            if target is None:
                self.close()
                return
            try:
                target(snapshot)
            except Exception:  # noqa: BLE001 - one subscriber must not stop the signal fanout
                self._on_error("theme_subscriber_failed")

        def owner_destroyed(_object=None) -> None:
            self.close()

        self._dispatch = dispatch
        self._owner_destroyed = owner_destroyed
        service.theme_changed.connect(dispatch)
        owner.destroyed.connect(owner_destroyed)

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        service = self._service_ref()
        if service is not None:
            try:
                service.theme_changed.disconnect(self._dispatch)
            except (TypeError, RuntimeError):
                pass
        owner = self._owner_ref()
        if owner is not None:
            try:
                owner.destroyed.disconnect(self._owner_destroyed)
            except (TypeError, RuntimeError):
                pass
        self._callback = None
        self._on_close(self)
