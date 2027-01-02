# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Arbitrate a worker accepting a script and the window releasing idle listener slots."""

from threading import Lock
from time import monotonic


class Availability:
    def __init__(self):
        self._lock = Lock()
        self._busy = False
        self._visits = 0
        self._parked = False
        self._reserved_until = monotonic() + 60
        self._probe_only = True

    def connected(self):
        with self._lock:
            if self._parked:
                raise ConnectionAbortedError("Listener is suspended")
            self._visits += 1
            self._busy = True

    def disconnected(self):
        with self._lock:
            self._busy = False
            self._reserved_until = 0

    def used(self):
        with self._lock:
            self._probe_only = False

    def retire(self, *, failed=False):
        """Only reclaim abandoned probes. A claimed launch has no idle deadline."""
        with self._lock:
            if self._busy or self._visits > 1 or not self._probe_only:
                return False
            if not failed and (self._visits or monotonic() < self._reserved_until):
                return False
            self._parked = True
            return True

    @property
    def parked(self):
        with self._lock:
            return self._parked

    def park(self):
        with self._lock:
            if self._busy or self._parked or monotonic() < self._reserved_until:
                return False
            self._parked = True
            return True

    def wake(self):
        with self._lock:
            self._parked = False
            self._reserved_until = monotonic() + 5
