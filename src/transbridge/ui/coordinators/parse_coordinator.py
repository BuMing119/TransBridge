# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from dataclasses import replace
from pathlib import Path

from PyQt6.QtWidgets import QMessageBox

from transbridge.application.io.open_translation_file import (
    apply_open_file_dictionary as _apply_dictionary_to_collection,
)
from transbridge.application.projects.dictionary_apply import automatic_dictionary_library
from transbridge.converter.translation_entry_collection import TranslationEntryCollection

from ..context import CollectionSlot
from ..source_hydration import reading_entries_from_hydration, source_slot_key
from ..text_encoding import context_text_encodings
from ..workbench.translation_references import TranslationReferences
from ..workers import ApiWorker
from .parse_migration import prepare_parse_migrations


class ParseCoordinator:
    """Own one application-shell interaction slice."""

    def __init__(self, host) -> None:
        self._host = host
        self._owned_dialogs: set[object] = set()
        self.references = TranslationReferences()

    def parse_plugin(self):
        """Compatibility action name; the shell now opens the unified file window."""
        from .open_file_coordinator import OpenFileCoordinator

        if not hasattr(self, "_open_files"):
            self._open_files = OpenFileCoordinator(self._host, self)
        return self._open_files.open()

    def apply_migration(
        self,
        source_path: str | None = None,
        drop_kind: str | None = None,
        format_id: str | None = None,
    ):
        """Open a non-blocking migration draft for the current collection."""
        slot = self._host.context.active_slot
        if not slot:
            self._host.show_message("请先加载集合")
            return
        authority = self._capture_authoritative_target()
        original_collection = slot.collection

        from ..workbench.translation_import_dialog import TranslationImportDialog

        dlg = TranslationImportDialog(slot, parent=self._host)
        identity = self.references.identity(self._host.context)
        if source_path is None:
            self.references.prefill(identity, dlg)
        if source_path is not None and not dlg.prefill_migration_source(source_path, drop_kind or "", format_id):
            self._host.show_message("DROP_MIGRATION_ADAPTER_UNAVAILABLE: 已识别该来源，但当前工程尚无对应迁移适配器。")
            return

        def submit() -> None:
            if (
                self._host.context.active_slot is not slot
                or slot.collection is not original_collection
                or not self._can_publish_authoritative_source(authority)
            ):
                self._host.show_message("MIGRATION_TARGET_CHANGED: 当前工程版本或翻译内容已变化，请重新打开导入窗口。")
                return
            cfg = dlg.get_config()
            json_path = getattr(cfg, "json_path", None)
            sst_path = getattr(cfg, "sst_path", None)
            if not any([
                getattr(cfg, "import_source_path", None),
                cfg.eet_path,
                cfg.xt_path,
                cfg.tp_path,
                cfg.strings_dir,
                json_path,
                sst_path,
            ]):
                self._host.show_message("请先选择译文文件")
                return
            if (json_path or sst_path or cfg.tp_path) and any([cfg.eet_path, cfg.xt_path, cfg.strings_dir]):
                self._host.show_message(
                    "MIGRATION_MIXED_LEGACY_UNSUPPORTED: 插件/JSON/SST 导入请与 EET/XT/Strings 来源分开执行。"
                )
                return
            self.references.select(
                identity, getattr(cfg, "import_source_path", None), getattr(cfg, "import_format_hint", None)
            )
            self._run_migrate(slot, cfg)

        self._owned_dialogs.add(dlg)
        dlg.setModal(False)
        dlg.accepted.connect(submit)
        dlg.finished.connect(lambda _result, owned=dlg: self._owned_dialogs.discard(owned))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _run_parse_esp(self, cfg):
        from transbridge.parser.plugin_parser import PluginParser

        esp_path = cfg.esp_paths[0]
        authority = self._capture_authoritative_target()
        publication = [authority]
        try:
            encodings = context_text_encodings(self._host.context)
            read_options = encodings.read_options()
            library = automatic_dictionary_library(
                self._host.context, encodings=encodings, variant_identity=None if authority is None else authority[0]
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._host.show_message(f"无法读取项目文本编码：{exc}", error=True)
            return
        self._host.workbench.show_step2_progress(0, "解析中…")
        self._host.workbench.set_step2_parsing(True)

        def _do():
            parser = PluginParser()
            entries = parser.parse_plugin(Path(esp_path), raise_on_error=True, **read_options)
            collection = TranslationEntryCollection(entries)
            migration = prepare_parse_migrations(
                collection,
                cfg,
                plugin_path=esp_path,
                context=self._host.context.runtime_context,
                **read_options,
            )
            collection, filled = _apply_dictionary_to_collection(
                migration.collection, library, Path(esp_path).stem, plugin_scope=Path(esp_path).name
            )
            migrate_count = migration.applied_count + filled
            collection, hydration = self._commit_authoritative_source(
                esp_path,
                collection,
                format_id="plugin.sse",
                expected_authority=authority,
                committed_authority=publication,
            )
            return (
                collection,
                migrate_count,
                parser.get_plugin(),
                parser.get_strings_lookup(),
                hydration,
                migration,
                reading_entries_from_hydration(hydration),
            )

        def _on_done(result):
            collection, migrate_count, plugin, strings_lookup, hydration, migration, reading_entries = result
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)
            label = Path(esp_path).stem
            slot = CollectionSlot(
                label=label,
                collection=collection,
                esp_path=esp_path,
                eet_path=cfg.eet_path if "eet_path" in migration.completed_sources else None,
                xt_path=cfg.xt_path if "xt_path" in migration.completed_sources else None,
                strings_path=cfg.strings_dir if "strings_dir" in migration.completed_sources else None,
                strings_lang=cfg.strings_lang,
                migrate_count=migrate_count,
                plugin=plugin,
                strings_lookup=strings_lookup,
                source_snapshot=None if hydration is None else hydration.source_snapshot,
                format_id=None if hydration is None else hydration.format_id,
                reading_source_entries=reading_entries,
            )
            self._finish_parse(
                source_slot_key(hydration) if hydration is not None else esp_path,
                slot,
                collection,
                expected_authority=publication[0],
                migration_failures=migration.failures,
            )

        def _on_error(msg: str):
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)
            self._host.show_message(
                f"解析失败：{esp_path}\n{msg}",
                error=True,
                retry=self.parse_plugin,
                retry_label="重新选择文件…",
            )

        w = ApiWorker(_do)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._host.workers.append(w)

    def _run_batch_parse_esp(self, cfg):
        from transbridge.parser.plugin_parser import PluginParser

        esp_paths = cfg.esp_paths
        total = len(esp_paths)
        batch_identity = self._host.context.active_version_identity
        publication = [self._capture_authoritative_target(expected_identity=batch_identity)]
        try:
            encodings = context_text_encodings(self._host.context)
            library = automatic_dictionary_library(
                self._host.context,
                encodings=encodings,
                variant_identity=None if publication[0] is None else batch_identity,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._host.show_message(f"无法读取项目文本编码：{exc}", error=True)
            return
        self._host.workbench.show_step2_progress(total, f"批量解析中 (0/{total})…")
        self._host.workbench.set_step2_parsing(True)

        results = []
        failures = []
        migration_failures = []
        current = [0]

        def _parse_next():
            if current[0] >= total:
                _finish_batch()
                return
            esp_path = esp_paths[current[0]]
            try:
                if current[0] and not self._can_publish_authoritative_source(publication[0]):
                    raise RuntimeError("解析期间活动工程版本或修订已变化。")
                authority = self._capture_authoritative_target(expected_identity=batch_identity)
            except RuntimeError as exc:
                failures.append(str(exc))
                results.extend((path, None, None) for path in esp_paths[current[0] :])
                _finish_batch()
                return
            self._host.workbench.update_step2_progress(current[0], total, f"批量解析中 ({current[0] + 1}/{total})…")

            def _do():
                parser = PluginParser()
                entries = parser.parse_plugin(
                    Path(esp_path),
                    raise_on_error=True,
                    **encodings.read_options(),
                )
                collection = TranslationEntryCollection(entries)
                migration = prepare_parse_migrations(
                    collection,
                    cfg,
                    plugin_path=esp_path,
                    context=self._host.context.runtime_context,
                    **encodings.read_options(),
                )
                collection, filled = _apply_dictionary_to_collection(
                    migration.collection, library, Path(esp_path).stem, plugin_scope=Path(esp_path).name
                )
                migrate_count = migration.applied_count + filled
                collection, hydration = self._commit_authoritative_source(
                    esp_path,
                    collection,
                    format_id="plugin.sse",
                    expected_authority=authority,
                    committed_authority=publication,
                )
                return (
                    collection,
                    migrate_count,
                    parser.get_plugin(),
                    parser.get_strings_lookup(),
                    hydration,
                    migration,
                    reading_entries_from_hydration(hydration),
                )

            def _on_one_done(result):
                collection, migrate_count, plugin, strings_lookup, hydration, migration, reading_entries = result
                label = Path(esp_path).stem
                slot = CollectionSlot(
                    label=label,
                    collection=collection,
                    esp_path=esp_path,
                    eet_path=cfg.eet_path if "eet_path" in migration.completed_sources else None,
                    xt_path=cfg.xt_path if "xt_path" in migration.completed_sources else None,
                    strings_path=cfg.strings_dir if "strings_dir" in migration.completed_sources else None,
                    strings_lang=cfg.strings_lang,
                    migrate_count=migrate_count,
                    plugin=plugin,
                    strings_lookup=strings_lookup,
                    source_snapshot=None if hydration is None else hydration.source_snapshot,
                    format_id=None if hydration is None else hydration.format_id,
                    reading_source_entries=reading_entries,
                )
                key = source_slot_key(hydration) if hydration is not None else esp_path
                results.append((key, slot, collection))
                if migration.failures:
                    migration_failures.append((key, slot, migration.failures))
                current[0] += 1
                _parse_next()

            def _on_one_error(msg: str):
                failures.append(f"{esp_path}: {msg}")
                results.append((esp_paths[current[0]], None, None))
                current[0] += 1
                _parse_next()

            w = ApiWorker(_do)
            w.result.connect(_on_one_done)
            w.error.connect(_on_one_error)
            w.start()
            self._host.workers.append(w)

        def _finish_batch():
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)
            if not self._can_publish_authoritative_source(publication[0]):
                self._host.show_message("解析期间活动工程版本或修订已变化，未发布过期集合，请重新加载当前版本。")
                return
            success_count = sum(1 for _, slot, _ in results if slot is not None)
            fail_count = total - success_count
            for slot_key, slot, collection in results:
                if slot:
                    self._host.context.add_slot(slot_key, slot)
            if results:
                for slot_key, slot, _ in reversed(results):
                    if slot:
                        self._host.context.activate_slot(slot_key)
                        break
            msg = f"批量解析完成：成功 {success_count} 个"
            if fail_count > 0:
                msg += f"，失败 {fail_count} 个"
            if migration_failures:
                msg += f"；{len(migration_failures)} 个集合的迁移部分失败，已保留成功导入"
                failures.extend(f"{path}\n" + "\n".join(details) for path, _slot, details in migration_failures)
            if fail_count:
                self._host.show_message(
                    msg + "\n" + "\n".join(failures),
                    error=True,
                    retry=self.parse_plugin,
                    retry_label="重新选择文件…",
                )
            elif migration_failures:
                key, slot, _details = migration_failures[0]
                self._host.show_message(
                    msg + "\n" + "\n".join(failures),
                    error=True,
                    retry=lambda: self._retry_parse_migration(key, slot),
                    retry_label=f"重试「{slot.label}」的迁移…",
                )
            else:
                self._host.show_message(msg)

        _parse_next()

    def _run_parse_eet(self, cfg):
        eet_path = cfg.eet_path
        authority = self._capture_authoritative_target()
        publication = [authority]
        self._host.workbench.show_step2_progress(0, "解析 ESP-ESM Translator 文件中…")
        self._host.workbench.set_step2_parsing(True)

        def _do():
            from transbridge.ui.eet_source import parse_eet_collection

            collection, parsed = parse_eet_collection(eet_path, self._host.context.runtime_context)
            migration = prepare_parse_migrations(
                collection,
                cfg,
                context=self._host.context.runtime_context,
                **context_text_encodings(self._host.context).read_options(),
            )
            collection = migration.collection
            collection, hydration = self._commit_authoritative_source(
                eet_path,
                collection,
                format_id=parsed.format_id.value,
                expected_authority=authority,
                committed_authority=publication,
            )
            return collection, migration.applied_count, hydration, migration, parsed

        def _on_done(result):
            collection, migrate_count, hydration, migration, parsed = result
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)
            label = Path(eet_path).stem
            slot = CollectionSlot(
                label=label,
                collection=collection,
                eet_path=eet_path,
                xt_path=cfg.xt_path if "xt_path" in migration.completed_sources else None,
                migrate_count=migrate_count,
                source_snapshot=parsed.source_snapshot if hydration is None else hydration.source_snapshot,
                format_id=parsed.format_id if hydration is None else hydration.format_id,
            )
            self._finish_parse(
                source_slot_key(hydration) if hydration is not None else eet_path,
                slot,
                collection,
                expected_authority=publication[0],
                migration_failures=migration.failures,
            )

        def _on_error(msg: str):
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)
            self._host.show_message(
                f"解析失败：{eet_path}\n{msg}",
                error=True,
                retry=self.parse_plugin,
                retry_label="重新选择文件…",
            )

        w = ApiWorker(_do)
        w.result.connect(_on_done)
        w.error.connect(_on_error)
        w.start()
        self._host.workers.append(w)

    def _finish_parse(
        self, key: str, slot: CollectionSlot, collection, *, expected_authority=None, migration_failures=()
    ):
        if not self._can_publish_authoritative_source(expected_authority):
            self._host.show_message("解析期间活动工程版本或修订已变化，未发布过期集合，请重新加载当前版本。")
            return
        if key in self._host.context.slots:
            ret = QMessageBox.question(
                self._host,
                "集合已存在",
                f"集合「{slot.label}」已存在，是否覆盖？\n选择「否」将保留原有集合。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                self._host.show_message("已取消，保留原有集合")
                return
            # The modal confirmation can process a queued Variant change.
            if not self._can_publish_authoritative_source(expected_authority):
                self._host.show_message("确认期间活动工程版本或修订已变化，未发布过期集合。")
                return
        self._host.context.add_slot(key, slot)
        message = f"解析完成，共 {len(collection)} 条词条"
        if migration_failures:
            self._host.show_message(
                message + "；迁移部分失败，已保留成功导入\n" + "\n".join(migration_failures),
                error=True,
                retry=lambda: self._retry_parse_migration(key, slot),
                retry_label="重试迁移…",
            )
        else:
            self._host.show_message(message)

    def _retry_parse_migration(self, key: str, slot: CollectionSlot) -> None:
        if self._host.context.slots.get(key) is not slot:
            self._host.show_message("原集合已变化，请选择需要重试的集合后应用迁移源。", error=True)
            return
        self._host.context.activate_slot(key)
        self.apply_migration()

    def _commit_authoritative_source(
        self,
        path: str,
        collection: TranslationEntryCollection,
        *,
        format_id: str,
        expected_authority=None,
        committed_authority=None,
    ) -> tuple[TranslationEntryCollection, object | None]:
        """Commit a parsed source before exposing its workbench projection."""

        context = self._host.context
        if not context.uses_authoritative_projection:
            return collection, None
        from transbridge.application.io import FormatId
        from transbridge.application.projects import ProjectSourceRequest
        from transbridge.application.projects.source_commands import source_request_with_initial_entry_states
        from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef
        from transbridge.ui.source_hydration import collection_from_hydration

        if expected_authority is None:
            raise RuntimeError("ACTIVE_VARIANT_REQUIRED: 解析任务没有绑定活动工程版本。")
        identity, project_revision, variant_revision = expected_authority
        project_id, variant_id = identity

        request = source_request_with_initial_entry_states(
            ProjectSourceRequest(path, FormatId(format_id)),
            {entry.identity: (entry.translation, entry.stage) for entry in collection},
        )
        added = context.project_commands.add_source(
            request,
            context.runtime_context,
            expected_project_revision=project_revision,
            expected_variant_revision=variant_revision,
            expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
        )
        if not added.is_success or added.value is None:
            diagnostic = added.diagnostics[0]
            raise RuntimeError(f"{diagnostic.code}: {diagnostic.message}")
        if added.value.hydration is None:
            raise RuntimeError("PROJECT_SOURCE_HYDRATION_REQUIRED: 工程来源没有可用的界面读取模型。")
        if committed_authority is not None:
            committed_authority[0] = identity, added.value.project_revision, added.value.variant_revision

        hydration = replace(
            added.value.hydration,
            source_id=added.value.source_id,
            reference_location=added.value.location or added.value.hydration.reference_location,
        )
        return collection_from_hydration(hydration), hydration

    def _can_publish_authoritative_source(self, expected_authority) -> bool:
        context = self._host.context
        if expected_authority is None:
            return not context.uses_authoritative_projection
        return expected_authority == (
            context.active_version_identity,
            context.project_revision,
            context.variant_revision,
        )

    def _capture_authoritative_target(self, *, expected_identity=None):
        context = self._host.context
        if not context.uses_authoritative_projection:
            return None
        identity = context.active_version_identity
        if identity is None:
            raise RuntimeError("请先打开一个工程版本。")
        if expected_identity is not None and identity != expected_identity:
            raise RuntimeError("解析期间活动工程版本已变化。")
        return identity, context.project_revision, context.variant_revision

    def _run_migrate(self, slot, cfg):
        from .migration_coordinator import run_migration

        run_migration(self._host, slot, cfg)

    def _run_structured_migrate(self, slot, cfg) -> None:
        """Compatibility entry point for the unified guarded migration path."""
        self._run_migrate(slot, cfg)
