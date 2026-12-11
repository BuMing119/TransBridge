# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections import OrderedDict

from PyQt6.QtCore import QObject

from ..theme_service import ThemeService, ThemeSnapshot
from .domain_brushes import DomainBrushes
from .subscription import ThemeCallback, ThemeSubscription


class ThemeView:
    """Read-only component-facing projection over the process ThemeService."""

    def __init__(
        self,
        service: ThemeService,
        *,
        domain_brush_cache: OrderedDict[str, DomainBrushes] | None = None,
    ) -> None:
        self._service = service
        self._subscriptions: set[ThemeSubscription] = set()
        self._owns_domain_brush_cache = domain_brush_cache is None
        self._domain_brush_cache = OrderedDict() if domain_brush_cache is None else domain_brush_cache
        self._diagnostics: set[str] = set()
        self._closed = False

    def snapshot(self) -> ThemeSnapshot:
        return self._service.snapshot()

    def subscribe(self, owner: QObject, callback: ThemeCallback) -> ThemeSubscription:
        if self._closed:
            raise RuntimeError("theme_view_closed")
        if not isinstance(owner, QObject):
            raise TypeError("theme subscription owner must be a QObject")
        if not callable(callback):
            raise TypeError("theme subscription callback must be callable")
        subscription = ThemeSubscription(self._service, owner, callback, self._forget, self._record_diagnostic)
        self._subscriptions.add(subscription)
        return subscription

    def domain_brushes(self, snapshot: ThemeSnapshot | None = None) -> DomainBrushes:
        """Return one bounded, revision-keyed domain brush compilation for this view tree."""

        current = self.snapshot() if snapshot is None else snapshot
        cached = self._domain_brush_cache.get(current.fingerprint)
        if cached is not None:
            self._domain_brush_cache.move_to_end(current.fingerprint)
            return cached
        compiled = DomainBrushes(current)
        self._domain_brush_cache[current.fingerprint] = compiled
        self._domain_brush_cache.move_to_end(current.fingerprint)
        while len(self._domain_brush_cache) > 4:
            self._domain_brush_cache.popitem(last=False)
        return compiled

    @property
    def active_subscription_count(self) -> int:
        return len(self._subscriptions)

    @property
    def diagnostics(self) -> tuple[str, ...]:
        return tuple(sorted(self._diagnostics))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for subscription in tuple(self._subscriptions):
            subscription.close()
        if self._owns_domain_brush_cache:
            self._domain_brush_cache.clear()

    def _forget(self, subscription: ThemeSubscription) -> None:
        self._subscriptions.discard(subscription)

    def _record_diagnostic(self, code: str) -> None:
        self._diagnostics.add(code)
