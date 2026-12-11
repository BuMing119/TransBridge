# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from pathlib import Path

from transbridge.application.history_search import (
    HistoryDiagnostic,
    HistoryEntryKind,
    HistorySourceRef,
    HistorySourceType,
    ProviderResult,
    SourceRecord,
)
from transbridge.application.projects import variant_catalog
from transbridge.persistence.terminology import SqliteTerminologyRepository, TerminologyPaths
from transbridge.persistence.v2.ids import ProjectId, ProjectRef

from .source_scope import project_locales, raise_if_cancelled


class TerminologyHistoryProvider:
    name = "Terminology"

    def __init__(self, persistence_root: str | Path, catalog, projects) -> None:
        self._root = Path(persistence_root).resolve(strict=False)
        self._catalog = catalog
        self._projects = projects
        self._paths = TerminologyPaths(self._root)

    def collect(self, cancellation) -> ProviderResult:
        records: list[SourceRecord] = []
        diagnostics: list[HistoryDiagnostic] = []
        for catalog_entry in self._catalog.list_projects().projects:
            raise_if_cancelled(cancellation)
            database = self._paths.database(catalog_entry.project_id)
            if not database.is_file():
                continue
            repository = None
            try:
                project_ref = ProjectRef(ProjectId(catalog_entry.project_id))
                project = self._projects.read_snapshot(project_ref)
                locales = project_locales(project.envelope.data)
                repository = SqliteTerminologyRepository.open(str(self._root), catalog_entry.project_id, writable=False)
                names = {item.variant_id: item.name for item in variant_catalog(project)}
                for variant_id, variant_name in names.items():
                    raise_if_cancelled(cancellation)
                    version = repository.effective_version(catalog_entry.project_id, variant_id)
                    if version is None:
                        continue
                    for decision in version.decisions:
                        if not decision.is_effective:
                            continue
                        scope = f"project:{catalog_entry.project_id}:{decision.scope.canonical_key}"
                        records.append(
                            SourceRecord(
                                HistoryEntryKind.TERM,
                                decision.original,
                                decision.translation,
                                HistorySourceRef(
                                    HistorySourceType.TERMINOLOGY,
                                    f"{version.ref.version_id}:{decision.term_id}",
                                    f"术语 {catalog_entry.name} / {variant_name}",
                                    project_id=catalog_entry.project_id,
                                    project_name=catalog_entry.name,
                                    variant_id=variant_id,
                                    variant_name=variant_name,
                                    plugin_id=decision.scope.plugin_id,
                                    details=(
                                        ("version", version.ref.version_id),
                                        ("scope", decision.scope.canonical_key),
                                    ),
                                ),
                                source_locale=locales[0],
                                target_locale=locales[1],
                                scope_key=scope,
                                status=decision.status.value,
                            )
                        )
            except Exception as exc:  # noqa: BLE001 - isolate one terminology database
                diagnostics.append(
                    HistoryDiagnostic("HISTORY_TERMINOLOGY_READ_FAILED", f"术语库读取失败：{exc}", catalog_entry.name)
                )
            finally:
                if repository is not None:
                    repository.close()
        return ProviderResult(tuple(records), tuple(diagnostics))
