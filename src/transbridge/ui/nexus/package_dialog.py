# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline package preview, cancellable creation and explicit release handoff."""

from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.mod_package import ArchiveCancelledError, PackageError, build_package
from transbridge.application.nexus.contracts import NexusError
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, WrappingLabel, configure_dialog
from transbridge.ui.foundation.components.review import literal_tooltip, wrap_review_table

from .package_inputs import PackageInputs
from .package_receipt import PackageReceipt, preview_package, release_scope
from .presentation import action, badge, heading, human_size, note, section, set_badge


class PackageDialog(QDialog):
    def __init__(
        self, parent, *, jobs, preferences, scope, on_release, evidence=None, receipt: PackageReceipt | None = None
    ):
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle("打包汉化")
        self.resize(760, 394)
        self._jobs, self._scope, self._on_release, self._evidence = jobs, scope, on_release, evidence
        self._initial = scope() if receipt else None
        self._receipt = receipt
        self._cancel = self._manifest = self._built = None
        self._epoch = 0
        self._default_dir = preferences.output_dir
        self._extension = preferences.archive_format
        self._suggestion = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setAccessibleName("打包选项")
        self._form = QWidget()
        scroll.setWidget(self._form)
        layout.addWidget(scroll, 1)
        form = QVBoxLayout(self._form)
        form.setContentsMargins(0, 0, 0, 0)
        self._editor = self._make_editor()
        form.addWidget(self._editor, 1)
        self._empty, prompt = section("选择要打包的汉化文件", icon="package", hero=True)
        prompt.addWidget(note("支持插件、Strings、BSA 和 DSD 补丁，可一次选择多个文件。"))
        self.choose = action("选择文件…", self.inputs.browse, icon="folder", primary=True)
        prompt.addWidget(self.choose, 0, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self._empty, 0, Qt.AlignmentFlag.AlignVCenter)
        self._success, saved = section("汉化包已保存", icon="circle-check", hero=True)
        self._saved_name = heading("")
        self._saved_dir = note()
        self._saved_dir.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        saved.addWidget(self._saved_name)
        saved.addWidget(self._saved_dir)
        saved.addWidget(action("打开文件夹", self._open_folder, icon="folder"), 0, Qt.AlignmentFlag.AlignLeft)
        form.addWidget(self._success, 0, Qt.AlignmentFlag.AlignVCenter)
        self.status = WrappingLabel()
        self.status.setAccessibleName("打包状态")
        ComponentStyle.apply_static(self.status, ComponentKind.NOTIFICATION)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.back = action("返回编辑", self._edit, quiet=True)
        buttons.addWidget(self.back)
        buttons.addStretch(1)
        buttons.addWidget(action("关闭", self.reject))
        self.build = action("打包汉化", self._build, icon="package", primary=True)
        self.release = action("发布预览", self._release, icon="cloud", primary=True)
        self.stop = action("取消任务", self._stop)
        self.stop.hide()
        buttons.addWidget(self.build)
        buttons.addWidget(self.release)
        buttons.addWidget(self.stop)
        layout.addLayout(buttons)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._preview)
        self.inputs.changed.connect(self._invalidate)
        self.path.textChanged.connect(self._destination_changed)
        self._invalidate()
        if receipt:
            self.inputs.focus_selection()
        else:
            self.choose.setFocus()

    def _make_editor(self):
        editor = QWidget()
        form = QVBoxLayout(editor)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._columns.setSpacing(16)
        self.inputs = PackageInputs(editor, self._receipt)
        self._columns.addWidget(self.inputs, 1)
        self._contents = QWidget()
        contents = QVBoxLayout(self._contents)
        contents.setContentsMargins(0, 0, 0, 0)
        contents.setSpacing(8)
        row = QHBoxLayout()
        title = heading("包内文件")
        title.setMinimumHeight(self.inputs.title.minimumHeight())
        row.addWidget(title, 1)
        self._size = badge()
        row.addWidget(self._size)
        contents.addLayout(row)
        self.preview = QTableWidget(0, 2)
        self.preview.setAccessibleName("汉化包内的路径与文件大小")
        self.preview.setTabKeyNavigation(False)
        self.preview.setHorizontalHeaderLabels(("包内路径", "大小"))
        self.preview.horizontalHeader().hide()
        self.preview.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.preview.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.preview.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.preview.setWordWrap(False)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.preview.setMinimumHeight(4 * self.preview.fontMetrics().lineSpacing() + 24)
        contents.addWidget(wrap_review_table(self.preview, self._contents), 1)
        contents.addWidget(note("安装时解压到游戏的 Data 文件夹。"))
        self._columns.addWidget(self._contents, 1)
        form.addLayout(self._columns, 1)
        self._destination = QWidget()
        destination = QHBoxLayout(self._destination)
        destination.setContentsMargins(0, 0, 0, 0)
        self.path = QLineEdit()
        self.path.setAccessibleName("汉化包保存位置")
        self.path.setPlaceholderText("汉化包路径（.zip 或 .7z）")
        ComponentStyle.apply_static(self.path, ComponentKind.INPUT)
        destination.addWidget(self.path, 1)
        destination.addWidget(action("另存为…", self._browse))
        form.addWidget(self._destination)
        self._permission = note("分享前，请确认你有权分发这些文件。")
        form.addWidget(self._permission)
        return editor

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        direction = QBoxLayout.Direction
        self._columns.setDirection(direction.LeftToRight if event.size().width() >= 660 else direction.TopToBottom)

    def _browse(self):
        current = self.path.text().strip() or self._suggestion
        formats = ["ZIP (*.zip)", "7z (*.7z)"]
        if Path(current).suffix.lower() == ".7z":
            formats.reverse()
        path, fmt = QFileDialog.getSaveFileName(
            self, "保存汉化包", current, ";;".join(formats), options=QFileDialog.Option.DontConfirmOverwrite
        )
        if path:
            extension = ".7z" if fmt.startswith("7z") else ".zip"
            target = Path(path)
            if target.suffix.casefold() in {".zip", ".7z"}:
                target = target.with_suffix(extension)
            else:
                target = Path(f"{path}{extension}")
            self.path.setText(str(target))

    def _message(self, text=""):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _destination_changed(self):
        self.path.setToolTip(literal_tooltip(self.path.text()))
        if self._manifest:
            path = Path(self.path.text().strip())
            valid = path.is_absolute() and path.suffix.casefold() in {".zip", ".7z"}
            self.build.setEnabled(valid)
            self._message("" if valid else "请选择保存位置，文件名以 .zip 或 .7z 结尾。")

    def _invalidate(self):
        self._epoch += 1
        self._timer.stop()
        if self._cancel:
            self._cancel()
            self._cancel = None
        self._manifest = self._built = None
        self.preview.setRowCount(0)
        empty = self.inputs.table.rowCount() == 0
        selected = self.inputs.selected()
        self._empty.setVisible(empty)
        self._editor.setVisible(not empty)
        self._contents.hide()
        self._destination.setVisible(bool(selected))
        self._permission.setVisible(bool(selected))
        self._success.hide()
        self.release.hide()
        self.back.hide()
        self.build.setVisible(not empty)
        self.build.setEnabled(False)
        self._message()
        if not selected:
            return
        first = selected[0][0].path
        if self.path.text() == self._suggestion:
            directory = Path(self._default_dir) if self._default_dir else first.parent
            name = first.stem if first.stem.endswith("汉化") else f"{first.stem} - 汉化"
            self._suggestion = str(directory / f"{name}.{self._extension}")
            self.path.setText(self._suggestion)
        if any(choice.needs_plugin and not name for choice, name in selected):
            return
        self._timer.start(160)

    def _preview(self):
        selected = self.inputs.selected()
        receipt, resources = self._receipt, self.inputs.resources.isChecked()
        self._message("正在检查文件…")
        self._submit(
            "检查汉化文件",
            lambda *_: preview_package(receipt, selected, resources_only=resources),
            self._display,
            lock=False,
        )

    def _display(self, manifest):
        self._manifest = manifest
        total = sum(fp.size_bytes for fp in manifest.fingerprints)
        set_badge(self._size, f"{len(manifest.members)} 个 · {human_size(total)}", "info")
        self.preview.setRowCount(len(manifest.members))
        for index, (member, fp) in enumerate(zip(manifest.members, manifest.fingerprints, strict=True)):
            item = QTableWidgetItem(member.relative_path)
            item.setToolTip(literal_tooltip(member.relative_path))
            size = QTableWidgetItem(human_size(fp.size_bytes))
            size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.preview.setItem(index, 0, item)
            self.preview.setItem(index, 1, size)
        self._contents.show()
        self._destination_changed()

    def _build(self):
        manifest = self._manifest
        target = Path(self.path.text().strip())

        def checked(exists):
            self._message()
            if (
                exists
                and QMessageBox.question(
                    self,
                    "汉化包已存在",
                    f"要替换下面的文件吗？原文件将被覆盖。\n{target}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            self._write(manifest, target, overwrite=exists)

        self._submit("检查保存位置", lambda *_: target.is_file(), checked)

    def _write(self, manifest, target, *, overwrite):
        def run(cancelled, progress):
            verified = []
            build_package(
                manifest,
                target,
                overwrite=overwrite,
                cancellation=cancelled,
                progress=lambda n, total: progress("正在打包汉化文件", n, total),
                on_verified=verified.append,
            )
            return target, verified[0]

        def ready(result):
            self._built = result
            self._message()
            self._editor.hide()
            self.build.hide()
            self._saved_name.setText(target.name)
            self._saved_dir.setText(str(target.parent))
            self._success.show()
            self.back.show()
            self.release.show()
            self.release.setFocus()

        self._submit("打包汉化文件", run, ready, writes_archive=True)

    def _edit(self):
        self._invalidate()
        self.inputs.focus_selection()

    def _open_folder(self):
        folder = self._built[0].parent
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._message("无法打开文件夹。请检查保存位置是否可用。")

    def _current(self):
        if self._receipt and (not self._receipt.current() or self._scope() != self._initial):
            self._message("工程、译文或账号有变化。请保存后重新导出。已保存的汉化包仍可使用。")
            return False
        return True

    def _release(self):
        if not self._built or not self._current():
            return
        path, digest = self._built
        manifest, initial, evidence = self._manifest, self._initial, self._evidence
        selected = tuple(choice for choice, _ in self.inputs.selected())

        def handoff(scope):
            if self._current():
                self.accept()
                self._on_release(path, scope, expected_sha256=digest)

        if not self._receipt:
            handoff(None)
            return
        self._submit("检查导出文件", lambda *_: release_scope(manifest, initial, evidence, selected), handoff)

    def _stop(self):
        if self._cancel:
            self.stop.setEnabled(False)
            self._message("正在取消…")
            self._cancel()

    def _submit(self, title, action, done, *, lock=True, writes_archive=False):
        self._epoch += 1
        epoch = self._epoch
        cancelled = False
        if lock:
            self._form.setEnabled(False)
            self.back.setEnabled(False)
            self.build.setEnabled(False)
            self.build.hide()
            self.release.hide()
            self.stop.setEnabled(True)
            self.stop.show()
            self._message(f"正在{title}… 可在任务中心查看进度。")

        def work(cancelled, progress):
            try:
                return action(cancelled, progress)
            except ArchiveCancelledError as exc:
                raise TaskCancelled() from exc
            except PackageError as exc:
                raise NexusError(str(exc)) from exc
            except OSError as exc:
                raise NexusError("无法读写文件。请检查文件是否存在、保存位置是否可写以及磁盘剩余空间。") from exc

        def finish(callback, value):
            if sip.isdeleted(self) or epoch != self._epoch:
                return
            self._cancel = None
            if lock:
                self._form.setEnabled(True)
                self.back.setEnabled(True)
                self.build.setEnabled(True)
                self.build.setVisible(not self._built)
                self.release.setVisible(bool(self._built))
                self.stop.hide()
            # A queued check can finish as Cancel is clicked. Don't start another step,
            # but still show a package that has already been saved.
            if cancelled and callback is done and not writes_archive:
                self._message("已取消。")
                return
            callback(value)

        def cancel():
            nonlocal cancelled
            cancelled = True
            cancel_job()

        cancel_job = self._jobs.submit(
            title,
            work,
            lambda value: finish(done, value),
            lambda text: finish(self._message, text),
            job_type="nexus.package",
        )
        self._cancel = cancel

    def done(self, result):
        self._epoch += 1
        self._timer.stop()
        super().done(result)
