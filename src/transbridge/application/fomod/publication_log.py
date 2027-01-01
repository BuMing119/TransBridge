# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""FOMOD package evidence, kept outside the workspace that is packed."""

from functools import wraps
from itertools import batched
from pathlib import Path

from transbridge.application.local_logs import bind_group, current_group, start_group


def observe_publication(publish):
    @wraps(publish)
    def observe(publisher, spec, build_dir, **options):
        group = start_group("export", "发布 FOMOD", name=Path(spec.output_archive).stem, run_id=spec.run_id)
        status = "failed"
        try:
            group.event(
                "archive",
                source=spec.new_archive,
                previous=spec.old_archive,
                build=str(build_dir),
                target=spec.output_archive,
                format=spec.output_format,
                locale=spec.target_locale,
            )
            with bind_group(group):
                result = publish(publisher, spec, build_dir, **options)
            status = result.outcome.value
            group.event(
                "publication",
                target=result.target,
                published=result.published,
                outcome=status,
                code=result.code,
                manifest=result.manifest_path,
                retained_staging=result.staged_path,
                backup=result.backup_path,
                codes=[item.code for item in result.diagnostics],
            )
            return result
        except Exception as exc:
            group.event("archive_error", error=type(exc).__name__)
            raise
        finally:
            group.close(status)

    return observe


def record_members(members):
    group = current_group()
    if group.enabled:
        for batch in batched(members, 256):
            group.event("validated_members", paths=[item.name for item in batch])
