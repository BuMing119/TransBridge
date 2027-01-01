# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read only saved Nexus associations and the subset of translations being compared."""

from contextlib import closing
import hashlib
import sqlite3

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.progress import SourceEvidence, TrackedProject
from transbridge.application.projects.nexus_binding import binding_sources, project_nexus_binding
from transbridge.application.projects.source_content import source_content_identity
from transbridge.application.terminology.errors import TerminologyError
from transbridge.application.terminology_profiles.models import ProfileSummary
from transbridge.persistence.terminology.connection import TerminologyStorageError
from transbridge.persistence.terminology.paths import TerminologyPaths
from transbridge.persistence.terminology.project_selection import ProjectTerminologySelection, decode_selection
from transbridge.persistence.terminology.repository import SqliteTerminologyRepository
from transbridge.persistence.v2.ids import ProjectId, ProjectRef, VariantId
from transbridge.persistence.v2.models import PersistenceV2Error

from .connection import project_connection
from .entry_codec import DEFAULT_STATE_JOIN, VISIBLE_STATE, encode_json
from .format import ProjectStoreError
from .reads import require_variant
from .records import WorkspaceProjects, read_project
from .translation_progress import read_translation_progress

_READ_ERRORS = (ValueError, KeyError, TypeError, ProjectStoreError, PersistenceV2Error, sqlite3.Error, OSError)
_PROFILE_ERRORS = (*_READ_ERRORS, TerminologyError, TerminologyStorageError)


def _schemes(root: str, project_id: str) -> tuple[ProfileSummary, ...]:
    if not TerminologyPaths(root).database(project_id).is_file():
        return ()
    with closing(SqliteTerminologyRepository.open(root, project_id, writable=False)) as repository:
        return tuple(
            profile
            for profile in repository.localization_profiles.list_profile_summaries(project_id)
            if profile.latest_published_revision is not None
        )


def read_scheme_revision(
    projects: WorkspaceProjects, project_id: str, translation_version: str, scheme_id: str | None
) -> str:
    """Revalidate the pinned revision or an alternate published scheme, even for an unbound project."""
    try:
        profiles = ProjectTerminologySelection(projects.root)
        selected = profiles.selection(project_id, translation_version, require_variant=True)
        if not scheme_id:
            if selected:
                raise NexusError("当前翻译版本已选用译名方案，请核对导出时的方案。")
            return ""
        if selected and selected.profile_id == scheme_id:
            revision = selected.revision
        else:
            revision = next(
                (s.latest_published_revision for s in _schemes(projects.root, project_id) if s.profile_id == scheme_id),
                None,
            )
        if revision is None or profiles.published_revision(project_id, scheme_id, int(revision)) is None:
            raise NexusError("找不到已发布的译名方案，请重新导出。")
        return str(revision)
    except _PROFILE_ERRORS as exc:
        raise NexusError("无法读取译名方案，请打开工程检查。") from exc


def read_tracking(projects: WorkspaceProjects, project_id: str) -> TrackedProject | None:
    try:
        identity = ProjectId(project_id)
        with project_connection(projects.store_for(identity).path) as connection:
            project = read_project(connection, ProjectRef(identity))
            binding = project_nexus_binding(project)
            if not binding:
                return None
            data = project.envelope.data
            variant_id = data["active_variant_id"]
            variant = require_variant(connection, VariantId(variant_id))
            selected = decode_selection(variant["terminology_selection"], project_id, variant_id)
            sources = tuple((source["source_id"], source.get("display_name") or "") for source in binding_sources(data))
            statistics = read_translation_progress(connection, VariantId(variant_id))
        needs_schemes = selected is not None or any(target.scheme_id for target in binding.targets)
        schemes = _schemes(projects.root, project_id) if needs_schemes else ()
        return TrackedProject(
            project_id,
            data["name"],
            project.envelope.revision,
            variant_id,
            binding,
            sources,
            selected.profile_id if selected else None,
            str(selected.revision) if selected else "",
            scheme_revisions=tuple((s.profile_id, str(s.latest_published_revision)) for s in schemes),
            variant_revision=variant["revision"],
            variant_name=data["variant_names"][variant_id],
            scheme_names=tuple((s.profile_id, s.name) for s in schemes),
            statistics=statistics,
        )
    except _PROFILE_ERRORS as exc:
        raise NexusError("无法读取关联的文件或译名方案，请打开工程检查。") from exc


def _translation_digest(connection: sqlite3.Connection, variant_id: str, source: dict, adaptations: list) -> str:
    namespace = source_content_identity(source)
    row = connection.execute(
        """SELECT s.id, s.fingerprint FROM project_source ps JOIN source s ON s.id=ps.source_id
        WHERE ps.namespace=?""",
        (namespace,),
    ).fetchone()
    if row is None or row["fingerprint"] != source["fingerprint"]:
        raise NexusError("原版文件与工程记录不一致，请检查后重新导出。")
    # Project/variant revisions include unrelated edits. A bounded digest permits
    # later equality checks without retaining the user's translations in history.
    digest = hashlib.sha256(encode_json([namespace, row["fingerprint"], sorted(adaptations)]).encode())
    entries = connection.execute(
        f"""SELECT e.ordinal, COALESCE(vs.translation, ds.translation, '') FROM source_entry e
        LEFT JOIN entry_state vs ON vs.entry_id=e.id AND vs.variant_id=?
        {DEFAULT_STATE_JOIN}
        WHERE e.source_id=? AND {VISIBLE_STATE} ORDER BY e.ordinal""",
        (variant_id, row["id"]),
    )
    for ordinal, translation in entries:
        digest.update(encode_json([ordinal, translation]).encode())
    return digest.hexdigest()


def source_evidence(
    projects: WorkspaceProjects,
    project_id: str,
    translation_version: str,
    source_ids: tuple[str, ...],
    *,
    expected_revision: int | None,
    expected_variant_revision: int | None,
) -> SourceEvidence:
    if len(set(source_ids)) != len(source_ids):
        raise NexusError("同一个文件选了两次，请重新选择。")
    try:
        identity = ProjectId(project_id)
        with project_connection(projects.store_for(identity).path) as connection:
            project = read_project(connection, ProjectRef(identity))
            if expected_revision is not None and project.envelope.revision != expected_revision:
                raise NexusError("工程有变化，请重新检查导出的文件。")
            variant = require_variant(connection, VariantId(translation_version))
            if expected_variant_revision is not None and variant["revision"] != expected_variant_revision:
                raise NexusError("翻译版本有变化，请重新检查导出的文件。")
            binding = project_nexus_binding(project)
            sources = {source["source_id"]: source for source in binding_sources(project.envelope.data)}
            adaptations = {source_id: [] for source_id in source_ids}
            if binding:
                for track in binding.tracks:
                    for item in track.evidence:
                        if item.source_id in adaptations:
                            adaptations[item.source_id].append((track.mod_id, track.file_id, item.version_id))
            return tuple(
                (sid, _translation_digest(connection, translation_version, sources[sid], adaptations[sid]))
                for sid in source_ids
            )
    except _READ_ERRORS as exc:
        raise NexusError("找不到对应的文件，请检查工程和翻译版本。") from exc
