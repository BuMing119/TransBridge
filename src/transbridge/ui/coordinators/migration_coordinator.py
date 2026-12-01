# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One detached preparation and guarded publication path for translation imports."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, replace
import logging
from pathlib import Path

from transbridge.application.io import FormatId, legacy_migration, migration_import
from transbridge.application.io.eet_source import probe_eet_format
from transbridge.application.io.migration_import import MigrationImportError
from transbridge.application.io.migration_snapshot import detached_entries
from transbridge.application.io.translation_import import changed_translation_states, prepare_translation_import
from transbridge.converter.translation_entry import STAGE_HIDDEN, TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence.project_store.format import ProjectStorageConflict
from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
from transbridge.ui.project_rows import ProjectRowsCollection
from transbridge.ui.source_input_state import SourceInputScope, ensure_source_input
from transbridge.ui.text_encoding import context_text_encodings
from transbridge.ui.workers import ApiWorker

logger = logging.getLogger(__name__)
_TARGET_CHANGED = (
    "MIGRATION_TARGET_CHANGED: 工程或翻译版本已变化，请在工作台刷新后重新导入。若提示仍在，请重新打开工程。"
)


@dataclass(frozen=True)
class MigrationTarget:
    slot: object
    collection: TranslationEntryCollection | ProjectRowsCollection
    revision: object
    entries: Iterable[TranslationEntry]
    paths: tuple
    strings_lookup: object
    source_snapshot: object

    @classmethod
    def capture(cls, slot):
        collection = slot.collection
        return cls(
            slot,
            collection,
            collection.collection_revision,
            iter(collection) if isinstance(collection, ProjectRowsCollection) else detached_entries(collection),
            _paths(slot),
            getattr(slot, "strings_lookup", None),
            getattr(slot, "source_snapshot", None),
        )

    def read_entries(self):
        if isinstance(self.collection, ProjectRowsCollection):
            try:
                return detached_entries(self.entries)
            except ProjectStorageConflict as exc:
                raise RuntimeError(_TARGET_CHANGED) from exc
        return self.entries

    def is_current(self, context):
        if not (
            any(slot is self.slot for slot in context.slots.values())
            and self.slot.collection is self.collection
            and self.collection.collection_revision == self.revision
            and _paths(self.slot) == self.paths
            and getattr(self.slot, "strings_lookup", None) is self.strings_lookup
            and getattr(self.slot, "source_snapshot", None) is self.source_snapshot
        ):
            return False
        if isinstance(self.collection, ProjectRowsCollection):
            token = self.collection.token
            return self.collection.reader.store.read_token(token.variant_id) == token
        return tuple(self.collection) == self.entries


def _paths(slot):
    return tuple(
        getattr(slot, field, None) for field in ("esp_path", "eet_path", "xt_path", "strings_path", "strings_lang")
    )


def run_migration(host, slot, config, *, source_keys=None, on_finished=None) -> None:
    context = host.context
    keys = (
        tuple(context.slots)
        if bool(config.strings_apply_all and config.strings_dir)
        else tuple(key for key, value in context.slots.items() if value is slot)
    )
    scope = SourceInputScope(context, keys if source_keys is None else source_keys)

    def resume():
        if context.active_slot is None or all(context.active_slot is not scoped for scoped in scope.slots.values()):
            if on_finished is not None:
                on_finished(0)
            return
        run_migration(host, context.active_slot, config, source_keys=scope.source_keys, on_finished=on_finished)

    def input_finished(ready):
        if not ready and on_finished is not None:
            on_finished(0)

    if not ensure_source_input(
        context,
        "originals",
        source_keys=tuple(scope.slots),
        resume=resume,
        parent=host,
        on_finished=input_finished,
    ):
        return
    cfg = deepcopy(config)
    runtime_context = context.runtime_context
    authoritative = context.uses_authoritative_projection
    authority = _authority(context)
    active_slot = context.active_slot
    apply_all = bool(cfg.strings_apply_all and cfg.strings_dir)
    slots = tuple(scope.slots.values()) if apply_all else (slot,)
    targets = tuple(MigrationTarget.capture(value) for value in slots)
    sources = tuple(
        (path, hint)
        for path, hint in (
            (getattr(cfg, "json_path", None), getattr(cfg, "json_format_id", None)),
            (getattr(cfg, "sst_path", None), getattr(cfg, "sst_format_id", None)),
            (cfg.tp_path, "plugin.sse"),
        )
        if path
    )
    single_source = getattr(cfg, "import_source_path", None)
    host.workbench.show_step2_progress(0, "正在导入译文…" if single_source else "验证迁移源中…")

    def prepare():
        read_options = context_text_encodings(context).read_options()
        prepared = []
        states = {}
        labels = []
        skipped = 0
        binary_eet = bool(cfg.eet_path and probe_eet_format(cfg.eet_path) is FormatId.BINARY_EET)
        for target in targets:
            entries = target.read_entries()
            candidate = TranslationEntryCollection(entries)
            esp_path, eet_path, xt_path, strings_path, _language = target.paths
            eet_source = cfg.eet_path if target.slot is slot and eet_path is None else None
            xt_source = cfg.xt_path if target.slot is slot and xt_path is None else None
            strings_source = cfg.strings_dir if strings_path is None else None
            if single_source:
                legacy = prepare_translation_import(
                    single_source,
                    candidate,
                    format_hint=cfg.import_format_hint,
                    replace_existing=cfg.replace_existing,
                    plugin_stem=Path(esp_path).stem if esp_path else "",
                    strings_lang=cfg.strings_lang,
                    context=runtime_context,
                    target_snapshot=target.source_snapshot,
                    **read_options,
                )
            elif (eet_source and not binary_eet) or xt_source or strings_source:
                legacy = legacy_migration.prepare_legacy_migration(
                    candidate,
                    eet_path=None if binary_eet else eet_source,
                    xt_path=xt_source,
                    strings_dir=strings_source,
                    plugin_stem=Path(esp_path).stem if esp_path else "",
                    strings_lang=cfg.strings_lang,
                    context=runtime_context,
                    **read_options,
                )
            else:
                legacy = legacy_migration.LegacyMigrationDraft(candidate)
            candidate = legacy.collection
            structured_sources = sources + (((cfg.eet_path, FormatId.BINARY_EET),) if binary_eet else ())
            if target.slot is slot and structured_sources:
                candidate, formats, unmatched = _prepare_structured(
                    structured_sources, candidate, runtime_context, read_options
                )
                labels.extend(formats)
                skipped += unmatched
            changes = changed_translation_states(entries, candidate)
            for key, state in changes.items():
                if key in states and states[key] != state:
                    raise MigrationImportError(
                        "MIGRATION_ENTRY_KEY_CONFLICT", f"多个来源的迁移结果冲突：{key.local_key}"
                    )
                states[key] = state
            prepared.append((target, candidate, changes, eet_source, xt_source, strings_source, legacy))
        return states, prepared, labels, skipped

    def publish(result):
        states, prepared, labels, skipped = result
        if (
            host.context is not context
            or context.active_slot is not active_slot
            or context.uses_authoritative_projection != authoritative
            or _authority(context) != authority
            or not all(target.is_current(context) for target in targets)
            or (apply_all and tuple(context.slots.values()) != slots)
        ):
            failed(_TARGET_CHANGED)
            return
        if authoritative and states:
            if authority[0] is None:
                failed("ACTIVE_VARIANT_REQUIRED: 导入草稿没有绑定活动工程版本。")
                return
            (project_id, variant_id), project_revision, variant_revision = authority
            committed = context.project_commands.replace_entry_states(
                states,
                runtime_context,
                expected_project_revision=project_revision,
                expected_variant_revision=variant_revision,
                expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
            )
            if not committed.is_success:
                diagnostic = committed.diagnostics[0]
                failed(f"{diagnostic.code}: {diagnostic.message}")
                return
        updated = 0
        for target, candidate, changes, eet_source, xt_source, strings_source, legacy in prepared:
            if legacy.strings_lookup is not None:
                target.slot.strings_lookup = legacy.strings_lookup
            if changes:
                updated += 1
                if not authoritative:
                    target.slot.collection = candidate
            if legacy.applied_count:
                if eet_source:
                    target.slot.eet_path = eet_source
                if xt_source:
                    target.slot.xt_path = xt_source
                if strings_source:
                    target.slot.strings_path = strings_source
                    target.slot.strings_lang = cfg.strings_lang
            if changes and getattr(cfg, "sst_path", None) and target.slot is slot:
                target.slot.sst_path = cfg.sst_path
            if changes and eet_source and target.slot.eet_path is None:
                target.slot.eet_path = eet_source
        host.workbench.hide_step2_progress()
        formats = f"（{' + '.join(labels)}）" if labels else ""
        scope = f"共 {updated} 个集合，" if apply_all and updated > 1 else ""
        suffix = f"；{skipped} 条无法唯一匹配已跳过" if skipped else ""
        if single_source:
            host.show_message("译文导入完成。" if states else "没有可更新的译文，请检查来源或已有译文处理方式。")
        else:
            host.show_message(f"迁移完成{formats}，{scope}新增 {len(states)} 条译文{suffix}")
        if not authoritative:
            context.collection_changed.emit(slot.collection)
        if on_finished is not None:
            on_finished(
                sum(stage != STAGE_HIDDEN and bool(translation.strip()) for translation, stage in states.values())
            )

    def failed(message):
        host.workbench.hide_step2_progress()
        host.show_message(f"{'导入失败' if single_source else '迁移失败'}：{message}")
        if on_finished is not None:
            on_finished(0)

    def completed(result):
        try:
            publish(result)
        except Exception as exc:
            logger.exception("Migration draft publication failed")
            failed(str(exc))

    worker = ApiWorker(prepare)
    worker.result.connect(completed)
    worker.error.connect(failed)
    host.workers.append(worker)
    worker.start()


def _authority(context):
    return (
        getattr(context, "active_version_identity", None),
        getattr(context, "project_revision", None),
        getattr(context, "variant_revision", None),
    )


def _prepare_structured(sources, target, context, read_options):
    proposals = {}
    formats = []
    skipped = 0
    for path, hint in sources:
        draft = migration_import.prepare_migration_import(
            path, target, format_hint=hint, context=context, **read_options
        )
        formats.append(draft.format_id.value)
        skipped += draft.skipped_unmatched + draft.skipped_conflicts
        for key, state in draft.states:
            if key in proposals and proposals[key] != state:
                raise MigrationImportError("MIGRATION_ENTRY_KEY_CONFLICT", f"多个迁移源提供了不同译文：{key.local_key}")
            proposals[key] = state
    return (
        TranslationEntryCollection(
            replace(
                entry,
                translation=proposals[entry.identity][0],
                stage=proposals[entry.identity][1],
                revision=entry.revision.next(),
            )
            if entry.identity in proposals and not entry.translation and entry.stage == 0
            else entry
            for entry in target
        ),
        formats,
        skipped,
    )
