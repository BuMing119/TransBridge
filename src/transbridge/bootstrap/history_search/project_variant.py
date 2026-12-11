# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.history_search import (
    HistoryDiagnostic,
    HistoryEntryKind,
    HistorySourceRef,
    HistorySourceType,
    ProviderResult,
    SourceRecord,
)
from transbridge.application.projects import variant_catalog
from transbridge.application.projects.source_content import authoritative_baseline_sources, source_content_identity
from transbridge.application.projects.source_registry import SourceRegistrySnapshot
from transbridge.persistence.project_store.format import ProjectStorageConflict
from transbridge.persistence.v2.ids import ProjectId, ProjectRef, VariantId

from .source_scope import project_locales, raise_if_cancelled


class ProjectVariantHistoryProvider:
    name = "Project/Variant"

    def __init__(self, catalog, projects) -> None:
        self._catalog = catalog
        self._projects = projects

    def collect(self, cancellation) -> ProviderResult:
        records: list[SourceRecord] = []
        diagnostics: list[HistoryDiagnostic] = []
        catalog = self._catalog.list_projects()
        diagnostics.extend(
            HistoryDiagnostic(item.code, item.message, "Project catalog") for item in catalog.diagnostics
        )
        for catalog_entry in catalog.projects:
            raise_if_cancelled(cancellation)
            if not catalog_entry.available:
                diagnostics.append(
                    HistoryDiagnostic(
                        "HISTORY_PROJECT_UNAVAILABLE",
                        catalog_entry.reason or "工程记录不可用。",
                        catalog_entry.name,
                    )
                )
                continue
            try:
                project_ref = ProjectRef(ProjectId(catalog_entry.project_id))
                project = self._projects.read_snapshot(project_ref)
                store = self._projects.store_for(project_ref.identity)
                registry = SourceRegistrySnapshot.from_project_data(project.envelope.data)
                baseline_ids = {
                    item["source_id"]
                    for item in authoritative_baseline_sources(
                        tuple(source.to_dict() for source in registry.sources),
                        tuple(relation.to_dict() for relation in registry.relations),
                    )
                }
                source_by_namespace = {
                    source_content_identity(source.to_dict()): source
                    for source in registry.sources
                    if source.enabled and source.source_id in baseline_ids
                }
                locales = project_locales(project.envelope.data)
                project_records = []
                for descriptor in variant_catalog(project):
                    raise_if_cancelled(cancellation)
                    variant_id = VariantId(descriptor.variant_id)
                    token = store.read_token(variant_id)
                    if token.project_revision != project.envelope.revision:
                        raise ProjectStorageConflict("project changed while reading its history")
                    for row in store.iter_entries(variant_id, token=token):
                        raise_if_cancelled(cancellation)
                        entry = row.state
                        translation = entry.translation.strip()
                        original = row.snapshot.original
                        if entry.tombstone or not translation or not original.strip():
                            continue
                        registration = source_by_namespace.get(entry.entry_key.namespace.value)
                        if registration is None:
                            continue
                        source_label = registration.display_name or registration.source_id
                        project_records.append(
                            SourceRecord(
                                HistoryEntryKind.TRANSLATION,
                                original,
                                entry.translation,
                                HistorySourceRef(
                                    HistorySourceType.PROJECT_VARIANT,
                                    f"{catalog_entry.project_id}:{descriptor.variant_id}:{entry.entry_key.serialize()}",
                                    f"{catalog_entry.name} / {descriptor.name} / {source_label}",
                                    project_id=catalog_entry.project_id,
                                    project_name=catalog_entry.name,
                                    variant_id=descriptor.variant_id,
                                    variant_name=descriptor.name,
                                    plugin_id=registration.plugin_scope or source_label,
                                    details=(("entry_key", entry.entry_key.serialize()),),
                                ),
                                source_locale=locales[0],
                                target_locale=locales[1],
                                status=entry.stage.name,
                            )
                        )
                records.extend(project_records)
            except Exception as exc:  # noqa: BLE001 - isolate one Project from all remaining sources
                diagnostics.append(
                    HistoryDiagnostic("HISTORY_PROJECT_READ_FAILED", f"工程读取失败：{exc}", catalog_entry.name)
                )
        return ProviderResult(tuple(records), tuple(diagnostics))
