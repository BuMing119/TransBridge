# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Connect tracked originals to the existing all-version source update flow."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QMenu, QVBoxLayout

from transbridge.application.nexus.contracts import Selection
from transbridge.ui.coordinators.source_update_coordinator import SourcePackageFlow
from transbridge.ui.foundation.components import configure_dialog
from transbridge.ui.shell.action_catalog import IntentId

from .presentation import action, heading, note, section
from .source_dialog import SourcePackageDialog


def start_source_update(
    window, *, selection: Selection | None, config, catalog, downloader, jobs, on_migrated, file_id: str | None = None
) -> None:
    view = window.context
    identity = view.active_version_identity
    binding = view.nexus_binding
    if not identity:
        window.show_message(
            "请先打开要更新的工程。",
            error=True,
            retry=lambda: window.dispatch_intent(IntentId.PROJECT_OPEN),
            retry_label="打开工程",
        )
        return
    if not binding or not binding.tracks:
        window.show_message(
            "这个工程还没有关联原版。",
            error=True,
            retry=lambda: window.dispatch_intent(IntentId.NEXUS_BIND),
            retry_label="关联原版",
        )
        return
    if not selection and not config.account:
        window.show_message(
            "连接账号后可查看原版的文件版本。",
            error=True,
            retry=lambda: window.dispatch_intent(IntentId.SETTINGS_NEXUS),
            retry_label="连接账号",
        )
        return
    tracks = tuple(track for track in binding.tracks if file_id is None or track.file_id == file_id)
    if selection:
        tracks = tuple(
            track
            for track in tracks
            if selection.file
            and track.game_domain == selection.page.game_domain
            and track.page_id == selection.page.page_id
            and track.mod_id == selection.page.mod_id == selection.file.mod_id
            and track.file_id == selection.file.file_id
            and all(version.file_id == track.file_id for version in selection.versions)
            and (selection.version is None or selection.version in selection.versions)
        )
    if not tracks:
        window.show_message("所选文件与这个工程的原版不符，请重新选择。")
        return
    generation = config.generation
    opened = view.project_open_generation

    def is_current():
        return (
            view.active_version_identity == identity
            and view.project_open_generation == opened
            and view.nexus_binding == binding
            and not view.project_opening
            and not view.project_view_failed
            and config.is_current(generation)
        )

    def make_dialog(sources, name):
        dialog = SourcePackageDialog(
            window,
            name=name,
            tracks=tracks,
            sources=sources,
            selection=selection,
            directory=config.preferences.download_dir,
            downloader=downloader,
            catalog=catalog,
            jobs=jobs,
            is_current=is_current,
        )
        unsubscribe = config.subscribe(dialog.scope_changed.emit)
        dialog.finished.connect(unsubscribe)
        dialog.destroyed.connect(unsubscribe)
        view.project_editability_changed.connect(dialog.check_scope)
        view.variant_changed.connect(dialog.check_scope)
        view.nexus_binding_changed.connect(dialog.check_scope)
        return dialog

    def committed(preview):
        on_migrated(identity[0], preview.nexus_adaptation.source_ids, preview)

    window.source_update_coordinator.start_current(
        package=SourcePackageFlow(make_dialog, is_current, committed, lambda: _offer_next_steps(window, identity))
    )


def _offer_next_steps(window, identity) -> None:
    if window.context.active_version_identity != identity:
        return
    dialog = configure_dialog(QDialog(window))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle("更新原版文件")
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    card, body = section("原版文件已更新", icon="circle-check", hero=True)
    body.addWidget(heading(window.context.project_name or "当前工程"))
    body.addWidget(note("已更新全部翻译版本。可以开始补译新增词条，复核有变化的原文。"))
    layout.addWidget(card)
    dialog.resize(420, 230)

    def choose(run):
        dialog.accept()
        if window.context.active_version_identity != identity or window.context.project_opening:
            window.show_message("工程或翻译版本已切换，请在当前工作台重新选择操作。")
            return
        run()

    tools = action("其他操作", None, quiet=True)
    menu = QMenu(tools)
    tools.setMenu(menu)
    for label, run in (
        ("词典与历史搜索…", lambda: window.dispatch_intent(IntentId.TRANSLATION_DICTIONARY)),
        ("AI 翻译…", lambda: window.dispatch_intent(IntentId.TRANSLATION_AI)),
        ("ParaTranz 管理", lambda: window.context.navigate_to.emit(1)),
        ("发布中心", lambda: window.dispatch_intent(IntentId.NEXUS_RELEASE)),
    ):
        menu.addAction(label).triggered.connect(lambda _checked=False, run=run: choose(run))
    close = action("稍后", dialog.reject, quiet=True)
    footer = QHBoxLayout()
    footer.addWidget(tools)
    footer.addStretch()
    footer.addWidget(close)
    footer.addWidget(action("继续翻译", lambda: choose(lambda: window.context.navigate_to.emit(0)), primary=True))
    layout.addLayout(footer)
    close.setFocus()
    dialog.open()
