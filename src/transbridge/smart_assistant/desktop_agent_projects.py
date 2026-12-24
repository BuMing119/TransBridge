# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind desktop investigations to the project and source saved on the original input."""

from dataclasses import dataclass
from functools import cached_property
import logging

from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.assistant_requests.models import RequestStatus
from transbridge.application.contracts import DomainError
from transbridge.application.terminology.effective import EffectiveSnapshotStatus
from transbridge.application.translation.terminology_run_snapshot import TerminologyRunSnapshotError

from .tools.workbench_rows import workbench_source_identity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DesktopProject:
    """Only plain source metadata and an independently versioned collection leave the GUI."""

    active_version_identity: tuple[str, str]
    owner_id: str | None
    active_key: str
    active_slot: object
    collection: object
    source_identity: dict
    collection_revision: object
    project_revision: int | None
    variant_revision: int | None
    effective_terminology_factory: object | None

    def current(self):
        # A page reader additionally checks its original on-disk token at each read.
        return (
            self.active_slot.collection is self.collection
            and self.collection.collection_revision == self.collection_revision
            and workbench_source_identity(self) == self.source_identity
        )

    @cached_property
    def _tools(self):
        # A session restore can contain many requests on the same captured version.
        from transbridge.ai_translator.project_terminology_runtime import freeze_project_terminology

        try:
            snapshot = freeze_project_terminology(self).run_snapshot
        except (TerminologyRunSnapshotError, DomainError, OSError) as exc:
            logger.warning("无法核验工程术语，本次调查仅允许读取已选词条和关联对话 (%s)", type(exc).__name__)
            snapshot = None
        if snapshot is None or snapshot.ref.status != EffectiveSnapshotStatus.READY:
            return None, QUERY_NAMES - {"lookup_terminology"}
        return snapshot, QUERY_NAMES

    def resolve_tools(self):
        return self._tools


def capture_desktop_project(workbench) -> DesktopProject | None:
    """GUI-thread capture. Never consult current selection or open the project database here."""
    if any(
        getattr(workbench, flag, False) for flag in ("project_opening", "project_installing", "project_view_failed")
    ):
        return None
    identity = getattr(workbench, "active_version_identity", None)
    slot = getattr(workbench, "active_slot", None)
    key = getattr(workbench, "active_key", None)
    collection = getattr(slot, "collection", None)
    if not identity or not key or collection is None or collection is not getattr(workbench, "collection", None):
        return None
    revision = getattr(collection, "collection_revision", None)
    if revision is None:
        return None
    token = getattr(collection, "token", None)
    if token is not None:
        project = getattr(getattr(token, "project_id", None), "value", None)
        variant = getattr(getattr(token, "variant_id", None), "value", None)
        if (project, variant) != identity:
            return None
    return DesktopProject(
        active_version_identity=identity,
        owner_id=getattr(getattr(workbench, "runtime_context", None), "owner_id", None),
        active_key=key,
        active_slot=slot,
        collection=collection,
        source_identity=workbench_source_identity(workbench),
        collection_revision=revision,
        project_revision=getattr(workbench, "project_revision", None),
        variant_revision=getattr(workbench, "variant_revision", None),
        effective_terminology_factory=getattr(workbench, "effective_terminology_factory", None),
    )


def prepare_desktop_project(runtime, context, request, workbench, *, state=None) -> bool:
    """Worker operation. An unavailable investigation must not block ordinary assistant requests."""
    if not getattr(runtime, "desktop", False) or runtime.projects is None:
        return False
    if request.status not in (RequestStatus.OPEN, RequestStatus.COMPLETED):
        return False
    if not runtime.enabled or request.terminal:
        if not any(d.delegation and d.execution.request_revision == request.revision for d in request.dispatches):
            return False
    if not isinstance(workbench, DesktopProject):
        workbench = capture_desktop_project(workbench)
    if (
        workbench is None
        or workbench.active_version_identity != (context.project_id, context.variant_id)
        or (workbench.owner_id is not None and context.owner_id != workbench.owner_id)
        or not workbench.current()
    ):
        return False
    try:
        return runtime.projects.ensure_authorized(
            context,
            request,
            workbench=workbench,
            current=workbench.current,
            resolve_tools=workbench.resolve_tools,
            state=state,
        )
    except (ValueError, PermissionError, LookupError) as exc:
        logger.info("原调查选区无法授权，保留普通助手处理流程 (%s)", type(exc).__name__)
        return False
