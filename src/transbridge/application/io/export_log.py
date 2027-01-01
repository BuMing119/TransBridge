# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One local evidence group per export attempt, including preflight-only stops."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from inspect import signature
from pathlib import Path

from transbridge.application.entry_log import record_entries
from transbridge.application.local_logs import LogGroup, start_group


@dataclass
class _Attempt:
    group: LogGroup
    unconfirmed: set[str] = field(default_factory=set)


_checking = ContextVar("checking_export", default=False)
_attempt: ContextVar[_Attempt | None] = ContextVar("export_attempt", default=None)


def observe_checks(check):
    """Wait for the outermost preflight, including cross-file conflicts."""

    @wraps(check)
    def observe(*args, **kwargs):
        if _checking.get():
            return check(*args, **kwargs)
        token = _checking.set(True)
        try:
            result = check(*args, **kwargs)
        except Exception as exc:
            group = start_group("export", "导出检查")
            group.event("preflight_error", error=type(exc).__name__)
            if group.enabled:
                try:
                    inputs = signature(check).bind(*args, **kwargs).arguments
                    draft = inputs.get("draft", inputs.get("value"))
                    for item in getattr(draft, "drafts", getattr(draft, "sources", (draft,))):
                        group.event("file", source=item.source_snapshot.source.uri, target=item.target_path)
                except (TypeError, AttributeError, ValueError):
                    group.mark_incomplete()
            group.close("failed")
            raise
        finally:
            _checking.reset(token)
        checks = result if isinstance(result, tuple) else (result,)
        if not any(getattr(item, "ready", False) for item in checks):
            group = _open_group(checks, "导出检查")
            group.close("blocked")
        return result

    return observe


def run_export(context, checks, execute):
    # Batch and transfer members execute synchronously inside the owning attempt.
    if _attempt.get() is not None:
        return execute(context)
    group = _open_group(checks, "导出", context.ref.run_id)
    token = _attempt.set(_Attempt(group))
    status = "failed"
    try:
        group.event("attempt", previous_run_id=getattr(context, "previous_run_id", None))
        result = execute(context)
        status = result.outcome.value
        group.event(
            "result",
            outcome=status,
            codes=[item.code for item in result.diagnostics],
            artifacts=list(result.artifact_refs),
        )
        return result
    except Exception as exc:
        group.event("execution_error", error=type(exc).__name__)
        raise
    finally:
        _attempt.reset(token)
        group.close(status)


def export_event(kind, **fields):
    if attempt := _attempt.get():
        attempt.group.event(kind, **fields)


def record_replace_error(target, canonical, error):
    if attempt := _attempt.get():
        attempt.unconfirmed.update((target, canonical))
        attempt.group.event("replace_error", target=canonical, error=type(error).__name__)


def record_publication(result):
    attempt = _attempt.get()
    if attempt is None:
        return
    # A filesystem exception can arrive after the rename has already happened.
    # Preserve the formal receipt separately from what it proves about the file.
    published = None if result.target_path in attempt.unconfirmed else result.published
    durability = None
    if published is not False:
        durability = "confirmed" if published and result.code != "DIRECTORY_FSYNC_FAILED" else "unknown"
    attempt.group.event(
        "publication",
        target=result.target_path,
        published=published,
        outcome=result.outcome.value,
        code=result.code,
        backup=result.backup_path,
        retained_staging=result.retained_staging_path,
        durability=durability,
    )


def record_overwrite_stop(preflight, *, target_changed):
    """A rejected or stale overwrite has no runtime job or publication receipt."""
    group = start_group("export", "确认替换")
    group.event(
        "overwrite",
        reason="target_changed" if target_changed else "declined",
        outputs=[{"path": path, "exists": fingerprint.exists} for path, fingerprint in preflight.target_fingerprints],
        request_digest=preflight.request_digest,
        submitted=False,
    )
    group.close("blocked" if target_changed else "cancelled")


def _open_group(checks, operation, run_id=""):
    first = getattr(checks[0], "draft", None) if checks else None
    if hasattr(first, "sources"):
        first = first.sources[0]
    snapshot = getattr(first, "source_snapshot", None)
    # Do not detach a query string from its URL before the shared credential projection runs.
    name = Path(snapshot.source.uri).stem if snapshot and "://" not in snapshot.source.uri else ""
    group = start_group("export", operation, name=name, run_id=run_id)
    if group.enabled:
        for checked in checks:
            try:
                _record_input(group, checked)
            except Exception as exc:
                group.mark_incomplete()
                group.event("incomplete", section="input", error=type(exc).__name__)
    return group


def _record_input(group, checked):
    if not hasattr(checked, "draft"):
        group.event("file", source=checked.source_path, target=checked.target_path, blocked=[checked.code])
        return
    if hasattr(checked, "requests"):
        for index, request in enumerate(checked.requests):
            source = checked.draft.sources[index]
            _record_file(
                group,
                source,
                request.format_id,
                request.entries,
                checked.source_checks[index] if checked.source_checks else checked.checks,
                ((source.target_path, checked.fingerprints[index]),),
                getattr(source.entry_projection, "metadata", ()),
            )
        return
    native = checked
    if hasattr(checked, "write_preflight"):
        group.event(
            "transfer",
            source=checked.draft.source_snapshot.source.uri,
            template=checked.draft.plugin_path,
            target=checked.draft.target_path,
            issues=[{"code": item.code, "key": item.key, "original": item.original} for item in checked.report.issues],
        )
        native = checked.write_preflight
    draft = native.draft if native is not None else checked.draft.write
    _record_file(
        group,
        draft,
        draft.format_id,
        (native.projected_entries or draft.entries) if native else (),
        checked.checks,
        checked.artifact_fingerprints,
        native.projection_metadata if native else (),
        blocked_keys=native.blocked_entry_keys if native else (),
    )


def _record_file(group, draft, format_id, entries, checks, artifacts, metadata, *, blocked_keys=()):
    group.event(
        "file",
        source=draft.source_snapshot.source.uri,
        reference_path=draft.reference_path,
        source_format=draft.source_snapshot.format_id.value,
        target=draft.target_path,
        outputs=[{"path": path, "exists": fingerprint.exists} for path, fingerprint in artifacts],
        format=format_id.value,
        project_id=draft.context.project_id,
        variant_id=draft.context.variant_id,
        variant_revision=draft.variant_revision,
        request_run_id=draft.context.run_id,
        profile={
            k: v
            for k, v in metadata
            if k
            in {
                "terminology_profile_id",
                "terminology_profile_name",
                "terminology_profile_revision",
                "terminology_profile",
            }
        },
        backup_policy=draft.backup_policy.value,
        conflict_policy=draft.conflict_policy.value,
        passed=[item.code for item in checks if item.passed],
        blocked=[item.code for item in checks if not item.passed and not item.warning],
        warnings=[item.code for item in checks if not item.passed and item.warning],
        blocked_keys=list(blocked_keys),
    )
    record_entries(group, entries, target=draft.target_path, source=draft.source_snapshot.source.uri)
