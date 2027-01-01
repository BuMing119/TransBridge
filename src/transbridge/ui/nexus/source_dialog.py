# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find a tracked package, obtain its files, and preview an all-source update."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QSignalBlocker, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.catalog import browse_page
from transbridge.application.nexus.contracts import NexusError, Selection
from transbridge.application.nexus.downloads import file_page
from transbridge.application.nexus.source_mapping import extract_sources
from transbridge.application.projects.nexus_binding import NexusAdaptation
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.foundation.components import ElidedLabel, WrappingLabel, configure_dialog

from .presentation import action, badge, heading, human_size, note, section, set_badge
from .source_pairs import SourcePairs, source_combo, source_label
from .source_review import SourceReview


class SourcePackageDialog(QDialog):
    preview_requested = pyqtSignal(object, object)
    commit_requested = pyqtSignal(str)
    back_requested = pyqtSignal(str)
    scope_changed = pyqtSignal()

    def __init__(
        self, parent, *, name, sources, tracks, selection, directory, catalog, downloader, jobs, is_current
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("更新原版文件 · Nexus Mods")
        self.setAcceptDrops(True)
        self.resize(660, 570)
        self._catalog = catalog
        self._downloader = downloader
        self._jobs = jobs
        self._is_current = is_current
        self._sources = {source.source_id: source for source in sources}
        self._busy = False
        self._cancel = None
        self._detached = False
        self.finished.connect(self._detach)
        self.scope_changed.connect(self.check_scope)
        self.preview = None
        self._page = None
        self._directory = directory
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)
        lead = QHBoxLayout()
        self.title = heading("", large=True)
        self.step = badge()
        lead.addWidget(self.title, 1)
        lead.addWidget(self.step)
        layout.addLayout(lead)
        project = ElidedLabel(name)
        project.setTextFormat(Qt.TextFormat.PlainText)
        project.setProperty("tbSecondary", True)
        project.setToolTip(name)
        layout.addWidget(project)
        self.pairing = self._inputs()
        layout.addWidget(self.pairing, 1)
        self.feedback = WrappingLabel(parent=self)
        layout.addWidget(self.feedback)
        footer = QHBoxLayout()
        self.stop = action("停止", self._stop)
        self.back = action("上一步", self._back, icon="arrow-left", quiet=True)
        self.close_button = action("取消", self.reject, quiet=True)
        self.primary = action("查看变化", self._continue, primary=True)
        footer.addWidget(self.stop)
        footer.addWidget(self.back)
        footer.addStretch()
        footer.addWidget(self.close_button)
        footer.addWidget(self.primary)
        layout.addLayout(footer)
        for index, track in enumerate(tracks, 1):
            names = [
                source_label(self._sources[key], i) if key in self._sources else "缺少文件"
                for i, key in enumerate(track.source_ids, 1)
            ]
            label = "、".join(names)
            self.track.addItem(f"{index}. {label}" if len(tracks) > 1 else label, track)
            self.track.setItemData(
                index - 1, f"页面 {track.page_id} · 文件 {track.file_id}", Qt.ItemDataRole.ToolTipRole
            )
        if selection:
            self._set_selection(selection)
        self.track.currentIndexChanged.connect(self._change_track)
        self.version.currentIndexChanged.connect(self._invalidate)
        self.pairs.changed.connect(self._refresh)
        self._refresh()
        (self.download if selection and selection.version else self.read).setFocus()

    def _inputs(self) -> QScrollArea:
        area = QScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setAccessibleName("更新原版文件")
        page = QWidget(area)
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(16)
        self.chooser, fields = section("原版文件", icon="package", hero=True)
        self.selected = heading("")
        fields.addWidget(self.selected)
        self.track = source_combo("选择关联的原版", page)
        fields.addWidget(self.track)
        self.original = note()
        fields.addWidget(self.original)
        self.read = action("查看可用版本", self._load, icon="cloud", primary=True)
        fields.addWidget(self.read, alignment=Qt.AlignmentFlag.AlignLeft)
        self.version = source_combo("原版文件版本", page)
        self.version.setPlaceholderText("选择要更新到的版本")
        self.reload = action("刷新", self._load, icon="refresh", quiet=True)
        versions = QHBoxLayout()
        versions.addWidget(self.version, 1)
        versions.addWidget(self.reload)
        fields.addLayout(versions)
        box.addWidget(self.chooser)
        self.acquire = QWidget(page)
        files = QVBoxLayout(self.acquire)
        files.setContentsMargins(0, 0, 0, 0)
        files.setSpacing(10)
        files.addWidget(heading("选择压缩包"))
        self.download = action("下载原版", lambda: self._extract(None), icon="download", primary=True)
        self.local = action("选择已有文件…", self._choose_file, icon="folder")
        self.web = action("到官网下载", self._open_page, quiet=True)
        self.actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        for button in (self.download, self.local, self.web):
            self.actions.addWidget(button)
        files.addLayout(self.actions)
        files.addWidget(note("也可将 ZIP、7z 或 RAR 文件拖到这里。"))
        self.directory = ElidedLabel()
        self.directory.setTextFormat(Qt.TextFormat.PlainText)
        location = QHBoxLayout()
        location.addWidget(self.directory, 1)
        location.addWidget(action("更改", self._choose_directory, quiet=True))
        files.addLayout(location)
        box.addWidget(self.acquire)
        self.pairs = SourcePairs(page)
        box.addWidget(self.pairs)
        self.preview_page = SourceReview(page)
        box.addWidget(self.preview_page)
        box.addStretch()
        area.setWidget(page)
        return area

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = sum(button.sizeHint().width() for button in (self.download, self.local, self.web))
        narrow = event.size().width() < width + 88
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        if self.actions.direction() != direction:
            self.actions.setDirection(direction)

    def _set_selection(self, selection: Selection) -> None:
        self._page = selection.page
        self.selected.setText(selection.page.name)
        counts = Counter(v.version for v in selection.versions)
        with QSignalBlocker(self.version):
            self.version.clear()
            chosen = -1
            for index, version in enumerate(selection.versions):
                if version == selection.version:
                    chosen = index
                size = human_size(version.size_in_bytes) if version.size_in_bytes else ""
                number = ""
                if counts[version.version] > 1:
                    number = f"上传编号 {version.game_scoped_id}" if version.game_scoped_id else f"第 {index + 1} 项"
                parts = (version.version, number, version.name or selection.file.name, version.uploaded_at[:10], size)
                self.version.addItem(" · ".join(filter(None, parts)), version)
                self.version.setItemData(index, number, Qt.ItemDataRole.UserRole + 1)
                self.version.setItemData(index, version.version_id, Qt.ItemDataRole.ToolTipRole)
            self.version.setCurrentIndex(chosen)
        self._refresh()
        if chosen < 0:
            self.version.setFocus()

    def _change_track(self) -> None:
        self._page = None
        self.version.clear()
        self._invalidate()

    def _invalidate(self) -> None:
        self.pairs.clear()
        self._refresh()

    def _load(self) -> None:
        track, catalog = self.track.currentData(), self._catalog
        self._change_track()

        def read(cancelled, progress):
            api = catalog()
            page, files = browse_page(api, track.page_id, expected_mod_id=track.mod_id, verify_owner=False)
            file = next((f for f in files if f.file_id == track.file_id), None)
            if file is None:
                raise NexusError("看不到这个文件，请检查账号权限或重新关联原版。")
            return Selection(page, file, api.versions(track.file_id))

        self._run("查询版本", read, self._set_selection)

    def _open_page(self) -> None:
        link = file_page(self._page, self.version.currentData())
        if not QDesktopServices.openUrl(QUrl(link)):
            self._refresh(f"无法打开官网，请在浏览器中访问 {link}")

    def _choose_directory(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "保存下载和解压的文件", self._directory)
        if path:
            self._directory = path
            self._invalidate()

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择原版压缩包", self._directory, "压缩包 (*.zip *.7z *.rar)")
        if path:
            self._extract(Path(path))

    def _extract(self, archive: Path | None) -> None:
        self._invalidate()
        if not self._directory:
            self._choose_directory()
        if not self._directory:
            return
        target = Path(self._directory)
        version, downloader = self.version.currentData(), self._downloader
        sources = tuple(self._sources[key] for key in self.track.currentData().source_ids)

        def work(cancelled, progress):
            path = archive or downloader().download(
                version, target, cancelled=cancelled, progress=lambda n, total: progress("下载原版", n, total)
            )
            mapping = extract_sources(
                path,
                target,
                sources,
                version=version,
                cancelled=cancelled,
                progress=lambda n, total: progress("检查压缩包", n, total),
            )
            return path, mapping

        def done(result):
            path, mapping = result
            self.pairs.populate(mapping, sources, path, manual=archive is not None, title=self._version_change())
            self.pairing.verticalScrollBar().setValue(0)

        self._run("检查压缩包" if archive else "下载并检查原版", work, done)

    def _run(self, title, work, done) -> None:
        if not self._is_current():
            self._refresh()
            return
        settled = False
        self._cancel = lambda: None
        self._refresh(f"正在{title}… 关闭窗口后仍会继续。")

        def finish(value=None, *, error=""):
            nonlocal settled
            if settled or self._detached or sip.isdeleted(self):
                return
            settled = True
            self._cancel = None
            self._refresh(error)
            if not error and self._is_current():
                done(value)

        def execute(cancelled, progress):
            try:
                value = work(cancelled, progress)
            except NexusError as exc:
                if cancelled():
                    raise TaskCancelled() from exc
                raise
            if cancelled():
                raise TaskCancelled()
            return value

        cancel = self._jobs.submit(title, execute, finish, lambda text: finish(error=text))
        if not settled:
            self._cancel = cancel

    def _stop(self) -> None:
        self.stop.setEnabled(False)
        self.feedback.setText("正在停止任务…")
        self._cancel()

    def _detach(self) -> None:
        self._detached = True

    def check_scope(self) -> None:
        if not self._detached and not self._busy and not self._is_current():
            # A revoked job deliberately has no delivery to this account.
            self._cancel = None
            self._refresh()

    def _version_change(self) -> str:
        evidence = self.track.currentData().evidence
        version = self.version.currentData()
        old = evidence[0].version if evidence else ""
        change = f"{old} → {version.version}" if old and old != version.version else f"更新到 {version.version}"
        number = self.version.currentData(Qt.ItemDataRole.UserRole + 1)
        return " · ".join(filter(None, (self._page.name, change, number)))

    def _refresh(self, message="") -> None:
        loading = self._cancel is not None
        reviewing = self.preview is not None
        pairing = self.pairs.mapping is not None and not reviewing
        version = self.version.currentData()
        track = self.track.currentData()
        current = self._is_current()
        usable = current and all(key in self._sources for key in track.source_ids)
        step = 3 if reviewing else 2 if pairing else 1
        self.title.setText(("选择版本", "核对文件", "确认更新")[step - 1])
        set_badge(self.step, f"{step} / 3", "info")
        self.pairing.setEnabled(not loading and not self._busy and current)
        self.chooser.setVisible(step == 1)
        self.acquire.setVisible(step == 1 and version is not None)
        self.pairs.setVisible(pairing)
        self.preview_page.setVisible(reviewing)
        self.track.setVisible(self.track.count() > 1)
        self.selected.setVisible(bool(self._page) or self.track.count() == 1)
        if not self._page:
            self.selected.setText(self.track.currentText())
        caption = f"已适配 {track.evidence[0].version}" if track.evidence else "尚未确认适配版本"
        self.original.setText(f"{caption} · {len(track.source_ids)} 个文件")
        self.directory.set_full_text(f"保存到 {self._directory}" if self._directory else "开始前会请你选择保存位置")
        self.directory.setToolTip(self._directory)
        self.stop.setVisible(loading)
        self.stop.setEnabled(loading)
        self.close_button.setEnabled(not self._busy)
        self.close_button.setText("关闭" if loading else "取消")
        self.back.setVisible(step > 1 and not loading)
        self.back.setEnabled(not self._busy)
        self.read.setEnabled(usable)
        self.read.setVisible(not self.version.count())
        self.version.setVisible(bool(self.version.count()))
        self.reload.setVisible(bool(self.version.count()))
        for button in (self.download, self.web, self.local):
            button.setEnabled(usable and version is not None)
        issue = self.pairs.issue() if pairing else ""
        if not current:
            issue = "工程或账号已更改，请关闭窗口后重新选择。"
        elif not usable:
            issue = "部分文件未保存或无法更新，请检查工程关联。"
        elif self._page and not self.version.count():
            issue = "找不到可用版本，请到官网查看这个文件是否仍然可见。"
        self.primary.setVisible(step > 1)
        confirmed = reviewing or pairing and self.pairs.confirm.isChecked()
        self.primary.setEnabled(confirmed and not self._busy and not loading and not issue)
        self.primary.setText("更新原版文件" if reviewing else "查看变化")
        self.feedback.setText(message or issue)
        self.feedback.setVisible(bool(message or issue))

    def _continue(self) -> None:
        if self.preview:
            self.commit_requested.emit(self.preview.token)
            return
        track, version = self.track.currentData(), self.version.currentData()
        try:
            adaptation = NexusAdaptation(
                track.page_id, track.mod_id, track.file_id, version.version_id, version.version, track.source_ids
            )
        except ValueError as exc:
            self.feedback.setText(str(exc))
            return
        mapping, choices, confirmed = self.pairs.mapping, self.pairs.paths(), self.pairs.confirm.isChecked()
        self._run(
            "检查所选文件",
            lambda cancelled, progress: mapping.confirm(choices, version_confirmed=confirmed),
            lambda pairs: self.preview_requested.emit(pairs, adaptation),
        )

    def _back(self) -> None:
        if self.preview:
            self.back_requested.emit(self.preview.token)
        else:
            self._invalidate()
            self.local.setFocus()

    def set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        self._refresh(message)

    def show_pairing(self, message: str = "") -> None:
        self.preview = None
        self.set_busy(False, message)
        self.pairs.confirm.setFocus()

    def show_preview(self, preview) -> None:
        self.preview = preview
        self.preview_page.set_preview(preview, title=self._version_change())
        self.set_busy(False, f"将先备份全部翻译版本。更新后，工程会标记为已适配 {self.version.currentData().version}。")
        self.pairing.verticalScrollBar().setValue(0)
        self.back.setFocus()

    def reject(self) -> None:
        if not self._busy:
            super().reject()

    def _dropped(self, event) -> Path | None:
        urls = event.mimeData().urls()
        if self.preview or not self.local.isEnabled() or len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        return path if path.suffix.casefold() in {".zip", ".7z", ".rar"} else None

    def dragEnterEvent(self, event) -> None:
        if self._dropped(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if path := self._dropped(event):
            event.acceptProposedAction()
            self._extract(path)
        else:
            event.ignore()
