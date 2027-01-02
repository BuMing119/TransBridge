# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Queries for one authenticated connection, using a fresh view at each call."""

from collections import deque
from time import monotonic, sleep

from transbridge.sdk.protocol import WorkbenchError

from .ports import WorkbenchPort
from .queries import Queries
from .read_wait import read_when_ready
from .scopes import Scopes


class LiveContext:
    def __init__(self, port: WorkbenchPort):
        self.port = port
        self.scopes = Scopes()
        self.queries = Queries()
        self._cursor = 0
        self._previous = {}
        self._events = deque(maxlen=64)
        self.analysis_revision = None
        self._observed = set()
        self._read_failed = False

    def disconnect(self):
        # Keep the launch's event sequence, never the previous script's row handles or edit evidence.
        self.queries.clear()
        self.scopes.release_captures()
        self.analysis_revision = None
        self._observed.clear()
        self._read_failed = False

    def check_results(self, refs):
        if self._read_failed or any(ref not in self._observed for ref in refs):
            raise WorkbenchError("READ_STALE", "读取结果不完整或来自不同版本。")

    def invalidate_read(self):
        self._read_failed = True
        self._observed.clear()

    def _record_page(self, revision, result):
        if revision != self.analysis_revision:
            self._observed.clear()
            self.analysis_revision = revision
        self._read_failed = False
        self._observed.update(row["ref"] for row in result["rows"])

    def _sample(self, check):
        current = self.port.observe(check)
        changed = tuple(name for name, value in current.items() if self._previous.get(name) != value)
        if changed:
            self._cursor += 1
            self._events.append((self._cursor, changed))
            self._previous = current
        return current

    def snapshot(self, check):
        return read_when_ready(lambda: self._snapshot(check), check, kind="snapshot")

    def _snapshot(self, check):
        current = self._sample(check)
        data = self.port.snapshot(check)
        self.port.verify(check, revision=current["content"], view=data["view_revision"])
        focus = data.pop("focus")
        data["focused_ref"] = None if focus is None else self.queries.ref(focus)
        data["cursor"] = self._cursor
        return data

    def changes(self, cursor: int, timeout_ms: int, check):
        deadline = monotonic() + timeout_ms / 1000
        while True:
            current = read_when_ready(lambda: self._sample(check), check, until=deadline)
            if cursor > self._cursor or cursor < self._cursor - len(self._events):
                raise WorkbenchError("EVENTS_LOST", "状态记录不完整，事件游标已失效。")
            if self._cursor != cursor or monotonic() >= deadline:
                changed = sorted({key for index, keys in self._events if index > cursor for key in keys})
                return {"cursor": self._cursor, "changes": changed, "view_revision": current["view"]}
            sleep(min(0.1, max(0, deadline - monotonic())))

    def capture(self, params, check):
        revision = read_when_ready(lambda: self.port.revision(check), check)
        expected = params.get("expected_view")
        scope = "filtered" if expected is not None else "launch" if params["at"] == "launch" else "selection"
        keys = self.port.keys(scope, check, expected_view=expected, wait_for_query=True)
        read_when_ready(lambda: self.port.verify(check, revision=revision, view=expected), check)
        return self.scopes.capture(keys, revision, for_edit=params.get("for_edit", False))

    def _scan(self, params, revision, editing, check):
        scope = params["scope"]
        edit_scope = None
        if scope == "source":
            keys = None
        elif scope in ("selection", "launch", "filtered"):
            keys = self.port.keys(scope, check, wait_for_query=True)
        else:
            capture = self.scopes.resolve(scope, revision)
            keys = capture.keys
            if capture.for_edit:
                edit_scope = scope
        return self.queries.scan(
            read_when_ready(lambda: self.port.reader(check), check),
            keys,
            revision,
            fields=params["fields"],
            page_size=params["page_size"],
            editing=editing,
            edit_scope=edit_scope,
        )

    def _reference(self, method, params, check):
        reader = self.port.references(check)
        if method == "terminology.lookup":
            return reader.lookup(params["term"])
        return reader.context(self.queries.resolve(params["ref"]))

    def read(self, method, params, check):
        if method == "entries.close":
            return self.queries.close(params["cursor"])
        revision = read_when_ready(lambda: self.port.revision(check), check)
        if method in ("terminology.lookup", "dialogue.context"):
            result = read_when_ready(lambda: self._reference(method, params, check), check, kind="reference")
        else:
            editing = read_when_ready(lambda: self.port.editing(check), check)
            if method == "entries.next":
                result = self.queries.next(params["cursor"], revision, editing=editing)
            elif method == "entries.read":
                reader = read_when_ready(lambda: self.port.reader(check), check)
                result = self.queries.read(reader, params["refs"], fields=params["fields"], editing=editing)
            elif method == "entries.scan":
                result = self._scan(params, revision, editing, check)
            else:
                raise WorkbenchError("UNKNOWN_METHOD")
        try:
            read_when_ready(lambda: self.port.verify(check, revision=revision), check)
        except WorkbenchError:
            if method in ("entries.scan", "entries.next"):
                self.queries.discard_page(result)
            raise
        if method.startswith("entries."):
            self._record_page(revision, result)
        return result
