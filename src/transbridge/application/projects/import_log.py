# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Capture only sources and candidate changes involved in an import."""

from pathlib import Path

from transbridge.application.entry_log import record_entries
from transbridge.application.local_logs import start_group


def begin_import(operation, paths, authority, context, *, replace_existing=False):
    sources = [str(path) for path in paths if path]
    group = start_group(
        "project",
        operation,
        name=Path(sources[0]).stem if sources and "://" not in sources[0] else "",
        run_id=getattr(context, "run_id", None) or "",
    )
    group.event("import", sources=sources, replace_existing=replace_existing, **_target(authority))
    return group


def _target(authority):
    if not authority or not authority[0]:
        return {}
    (project_id, variant_id), project_revision, variant_revision = authority
    return {
        "project_id": project_id,
        "project_revision": project_revision,
        "variant_id": variant_id,
        "variant_revision": variant_revision,
    }


def record_source(group, path, hydration, authority):
    if not group.enabled:
        return
    group.event(
        "source",
        source=str(path),
        source_id=hydration.source_id,
        format=hydration.format_id.value,
        registered=authority is not None,
        **_target(authority),
    )
    record_entries(group, (row for row in hydration.entries if row.translation), source=str(path))


def record_candidates(group, target, candidate, changes):
    if not group.enabled:
        return
    descriptor = getattr(target.source_snapshot, "source", None)
    path = getattr(descriptor, "uri", None) or next((path for path in target.paths[:4] if path), "")
    group.event("candidate", target=str(path), count=len(changes))
    record_entries(group, (row for row in candidate if row.identity in changes), target=str(path))
