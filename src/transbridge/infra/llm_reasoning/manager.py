# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
import threading

from .capability import (
    ReasoningCapability,
    ReasoningCapabilityKey,
)
from .store import ReasoningCapabilityStore

logger = logging.getLogger(__name__)

FOREGROUND_PROBE_WAIT_SECONDS = 2.0


@dataclass(slots=True)
class _ProbeFlight:
    event: threading.Event
    result: ReasoningCapability | None = None


class ReasoningCapabilityManager:
    """Coordinates persistent cache access and one in-flight probe per key."""

    def __init__(self, store: ReasoningCapabilityStore | None = None) -> None:
        self._store = store or ReasoningCapabilityStore()
        self._lock = threading.Lock()
        self._flights: dict[str, _ProbeFlight] = {}

    def schedule(self, key: ReasoningCapabilityKey, detector: Callable[[], ReasoningCapability] | None) -> None:
        if detector is None or not key.model or self._store.get(key) is not None:
            return
        flight, owner = self._flight(key)
        if not owner:
            return
        cached = self._store.get(key)
        if cached is not None:
            self._finish_flight(key, flight, cached)
            return
        threading.Thread(
            target=self._run_probe,
            args=(key, detector, flight),
            name="llm-reasoning-probe",
            daemon=True,
        ).start()

    def resolve(
        self,
        key: ReasoningCapabilityKey,
        detector: Callable[[], ReasoningCapability] | None,
        *,
        wait_seconds: float = FOREGROUND_PROBE_WAIT_SECONDS,
    ) -> ReasoningCapability:
        cached = self._store.get(key)
        if cached is not None:
            return cached
        if detector is None or not key.model:
            return ReasoningCapability.indeterminate()
        flight, owner = self._flight(key)
        if owner:
            cached = self._store.get(key)
            if cached is not None:
                self._finish_flight(key, flight, cached)
            else:
                threading.Thread(
                    target=self._run_probe,
                    args=(key, detector, flight),
                    name="llm-reasoning-probe",
                    daemon=True,
                ).start()
        if not flight.event.wait(max(0.0, wait_seconds)):
            return ReasoningCapability.indeterminate()
        return flight.result or ReasoningCapability.indeterminate()

    def invalidate(self, key: ReasoningCapabilityKey) -> None:
        self._store.delete(key)

    def mark_indeterminate(self, key: ReasoningCapabilityKey) -> None:
        self._store.put(key, ReasoningCapability.indeterminate())

    def _flight(self, key: ReasoningCapabilityKey) -> tuple[_ProbeFlight, bool]:
        with self._lock:
            flight = self._flights.get(key.digest)
            if flight is not None:
                return flight, False
            flight = _ProbeFlight(threading.Event())
            self._flights[key.digest] = flight
            return flight, True

    def _run_probe(
        self,
        key: ReasoningCapabilityKey,
        detector: Callable[[], ReasoningCapability],
        flight: _ProbeFlight,
    ) -> None:
        try:
            try:
                result = detector()
            except Exception as exc:
                logger.warning(
                    "LLM 思考能力后台探测失败: protocol=%s, model=%s, error=%s",
                    key.protocol,
                    key.model,
                    type(exc).__name__,
                )
                result = ReasoningCapability.indeterminate()
            flight.result = result
            self._store.put(key, result)
        finally:
            self._finish_flight(key, flight, flight.result or ReasoningCapability.indeterminate())

    def _finish_flight(
        self,
        key: ReasoningCapabilityKey,
        flight: _ProbeFlight,
        result: ReasoningCapability,
    ) -> None:
        flight.result = result
        flight.event.set()
        with self._lock:
            if self._flights.get(key.digest) is flight:
                self._flights.pop(key.digest, None)


_default_manager: ReasoningCapabilityManager | None = None
_default_manager_lock = threading.Lock()


def get_default_reasoning_manager() -> ReasoningCapabilityManager:
    global _default_manager
    with _default_manager_lock:
        if _default_manager is None:
            _default_manager = ReasoningCapabilityManager()
        return _default_manager
