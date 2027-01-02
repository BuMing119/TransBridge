# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read a consistent workbench summary while the current source is being edited."""

from typing import NamedTuple

from transbridge.application.mod_tasks.types import TaskError
from transbridge.persistence.project_store.format import ProjectStorageConflict


class SourceVersion(NamedTuple):
    variant_revision: int
    collection: object
    collection_revision: object

    @classmethod
    def capture(cls, ctx):
        return cls(ctx.variant_revision, ctx.collection, getattr(ctx.collection, "collection_revision", None))


def read_stable_scope(run, read):
    """Recount only. The run pins the visit and row keys, including an empty selection."""

    def snapshot(ctx):
        return ctx.active_slot, SourceVersion.capture(ctx), ctx.label_library, ctx.translation_scope

    source, revision, labels, scope = run.ui(snapshot)
    for _ in range(3):
        conflict = None
        try:
            result = read(revision.collection, labels)
        except ProjectStorageConflict as exc:
            conflict = exc
        current, latest, library, filters = run.ui(snapshot)
        if current is not source:
            raise TaskError("SOURCE_CHANGED", "当前来源已改变，已停止读取。")
        if conflict is None and (latest, library, filters) == (revision, labels, scope):
            return result
        revision, labels, scope = latest, library, filters
    raise TaskError("READ_STALE", "词条或标签持续变化，未返回过期的统计。") from conflict
