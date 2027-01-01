# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Owned open-file dialog and worker, with immutable source publication."""

from dataclasses import dataclass, replace
from functools import partial
import logging
from pathlib import Path

from PyQt6.QtCore import Qt

from transbridge.application.io.open_translation_file import (
    OpenFileError,
    apply_open_file_dictionary,
    prepare_open_file,
    register_opened_source,
)
from transbridge.application.projects.dictionary_apply import automatic_dictionary_library
from transbridge.application.projects.import_log import begin_import, record_source
from transbridge.application.projects.provisioning_models import PreparedSourceHydration
from transbridge.ui.projection_types import CollectionSlot
from transbridge.ui.source_hydration import slot_from_hydration, source_slot_key
from transbridge.ui.text_encoding import effective_text_encodings
from transbridge.ui.workers import ApiWorker

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class OpenedSourceView:
    key: str
    hydration: PreparedSourceHydration
    strings_lookup: object
    strings_lang: str
    note: str
    slot: CollectionSlot | None = None

    def prepare_slot(self):
        if self.slot is None:
            slot = slot_from_hydration(self.hydration)
            slot.strings_lookup = self.strings_lookup
            slot.strings_lang = self.strings_lang
            self.slot = slot
        return self.key, self.slot


@dataclass(frozen=True, slots=True)
class _OpenResult:
    sources: tuple[OpenedSourceView, ...]
    failures: tuple[str, ...]
    authority: object


class OpenFileCoordinator:
    """Keep native format parsing out of the legacy ParseCoordinator and Qt thread."""

    def __init__(self, host, parser):
        self._host = host
        self._capture_target = parser.capture_authoritative_target
        self._can_publish = parser.can_publish_authoritative_source
        self._dialogs = set()
        self._running = False

    def open(self):
        from transbridge.ui.workbench.open_file_dialog import OpenFileDialog

        if self._running:
            self._host.show_message("正在打开文件，请等待当前任务完成。")
            return None
        context = self._host.context
        authority = self._capture_target()
        dialog = OpenFileDialog(parent=self._host)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._dialogs.add(dialog)

        def submit():
            if self._running:
                self._host.show_message("正在打开文件，请等待当前任务完成。")
                return
            if not self._is_current(context, authority):
                self._host.show_message("工程版本或内容已变化，请重新打开文件窗口。", error=True)
                return
            self.start(dialog.get_config(), context=context, authority=authority)

        dialog.accepted.connect(submit)
        dialog.finished.connect(lambda _result: self._dialogs.discard(dialog))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _is_current(self, context, authority):
        return self._host.context is context and self._can_publish(authority)

    def start(self, options, *, context, authority):
        if self._running:
            return
        if not options.source_paths:
            self._host.show_message("请选择要打开的文件。", error=True)
            return
        installer = context.install_working_sources if authority is not None else None
        if installer is not None and (context.project_opening or context.project_view_failed):
            self._host.show_message("工作台尚未就绪，请恢复后再打开文件。", error=True)
            return
        view_token = context.begin_project_open() if installer is not None else None
        self._running = True
        self._host.workbench.show_step2_progress(0, "正在打开翻译文件…")
        self._host.workbench.set_step2_parsing(True)
        runtime_context = context.runtime_context
        identity = None if authority is None else authority[0]
        if runtime_context is not None:
            project_id, variant_id = identity or (None, None)
            runtime_context = replace(runtime_context, project_id=project_id, variant_id=variant_id)
        commands = context.project_commands
        log = begin_import(
            "打开文件",
            (*options.source_paths, options.translation_path),
            authority,
            runtime_context,
            replace_existing=options.replace_existing,
        )

        def prepare():
            encodings = effective_text_encodings(
                runtime_context, context.project_text_encodings, context.text_encoding_defaults
            )
            read_options = encodings.read_options()
            library = automatic_dictionary_library(context, encodings=encodings, variant_identity=identity)
            sources, failures = [], []
            expected = authority
            seen = set()
            for path in options.source_paths:
                # Qt applies projection updates asynchronously. After our first commit,
                # its displayed revision may lag behind the authoritative revision.
                # Compare context identity here; the command checks all expected IDs
                # and revisions atomically before publishing each prepared source.
                if self._host.context is not context:
                    failures.append("工程版本或内容已变化，其余文件未打开。")
                    break
                try:
                    log.event("read", source=str(path))
                    opened = prepare_open_file(
                        path,
                        options,
                        runtime_context,
                        apply_dictionary=partial(
                            apply_open_file_dictionary,
                            library=library,
                            mod_file_id=Path(path).stem,
                            plugin_scope=Path(path).name,
                        ),
                        **read_options,
                    )
                    if self._host.context is not context:
                        raise OpenFileError("工程版本或内容已变化，文件未添加。")
                    hydration = opened.source.hydration
                    if authority is not None:
                        hydration, expected = register_opened_source(commands, opened, runtime_context, expected)
                    record_source(log, path, hydration, expected)
                    key = source_slot_key(hydration)
                    if key in seen or authority is None and key in context.slots:
                        raise OpenFileError("该翻译来源已打开，请使用导入译文或管理已有内容。")
                    source = OpenedSourceView(key, hydration, opened.strings_lookup, options.strings_lang, opened.note)
                    try:
                        source.prepare_slot()
                    except Exception:
                        if authority is None:
                            raise
                        logger.exception("Preparing the registered source view failed: %s", path)
                    sources.append(source)
                    seen.add(key)
                except Exception as exc:  # noqa: BLE001 - retain per-file failure and let independent files continue
                    log.event("source_error", source=str(path), error=type(exc).__name__)
                    logger.exception("Opening translation source failed: %s", path)
                    failures.append(f"{Path(path).name}：{_open_error_reason(exc)}")
            return _OpenResult(tuple(sources), tuple(failures), expected)

        def release_view():
            nonlocal view_token
            if view_token is not None:
                token = view_token
                view_token = None
                context.finish_project_open(token)

        def done(result):
            log.close("partial" if result.failures and result.sources else "failed" if result.failures else "completed")
            if installer is not None and result.sources:
                self._install_sources(context, result, installer, view_token, release_view)
                return
            release_view()
            if not self._is_current(context, result.authority):
                self._host.show_message(
                    "工程版本或内容已变化，未显示旧任务的文件；已登记来源保留在其原工程版本。", error=True
                )
                return
            for source in result.sources:
                context.add_slot(*source.prepare_slot())
            self._show_result(result)

        def failed(message):
            log.close("failed")
            self._host.show_message("打开文件未完成，请先核对当前工程中的文件。", error=True)

        def finished():
            release_view()
            self._running = False
            self._host.workbench.hide_step2_progress()
            self._host.workbench.set_step2_parsing(False)

        worker = ApiWorker(prepare)
        worker.result.connect(done)
        worker.error.connect(failed)
        worker.finished.connect(finished)
        self._host.workers.append(worker)
        try:
            worker.start()
        except Exception as exc:
            self._host.workers.remove(worker)
            worker.deleteLater()
            finished()
            logger.exception("Could not start source open worker")
            failed(str(exc))

    def _install_sources(self, context, result, installer, view_token=None, release_view=None):
        identity = result.authority[0]
        installed = False
        try:
            try:
                if self._host.context is context and context.active_version_identity == identity:
                    additions = tuple(source.prepare_slot() for source in result.sources)
                    installed = installer(identity, additions=additions, view_token=view_token)
            finally:
                if release_view is not None:
                    release_view()
        except Exception:
            logger.exception("Failed to install registered source views")
            installed = False
        if installed and not context.project_view_failed:
            self._show_result(result)
        elif self._host.context is context and context.active_version_identity == identity:
            context.project_view_failed = True
            self._host.show_message(
                "\n".join(("文件已添加，工作台刷新待重试。", *result.failures)),
                error=True,
                retry=lambda: self._install_sources(context, result, installer),
                retry_label="重试刷新工作台",
            )
        else:
            self._host.show_message("工程版本已切换，已登记来源保留在原工程版本。", error=True)

    def _show_result(self, result):
        notes = [source.note for source in result.sources if source.note]
        message = "所选文件已打开。" if result.sources else "文件未打开。"
        if result.failures and result.sources:
            message = "部分文件已打开，其余文件未添加。"
        self._host.show_message("\n".join((message, *notes, *result.failures)), error=bool(result.failures))


def _open_error_reason(error: Exception) -> str:
    if isinstance(error, OpenFileError):
        codes = {item.code for item in error.diagnostics}
        if "PROJECT_SOURCE_NAME_DUPLICATE" in codes:
            return "工程中已有同名文件。要替换旧版，请选择“更新源文件…”。"
        if codes.intersection({"ACTIVE_PROJECT_REVISION_CHANGED", "ACTIVE_VARIANT_REVISION_CHANGED"}):
            return "当前翻译版本已变化，请核对后重新打开文件。"
        return error.reason
    if isinstance(error, FileNotFoundError):
        return "找不到文件，请检查文件位置。"
    if isinstance(error, PermissionError):
        return "文件无法访问，请检查权限或占用情况。"
    return "无法打开，请核对文件和译文格式。"
