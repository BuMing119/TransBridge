# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only Nexus browsing. Only explicit actions pass a choice to another workflow."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import replace

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.catalog import CatalogPort, TeamPage, browse_page, parse_mod_url
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.tasks import TaskCancelled
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, ElidedLabel
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.foundation.components.status_feedback import open_text_details
from transbridge.ui.shell.start_creation_panel import CreationButton
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .mod_catalog_list import ModCatalogList
from .presentation import PageTitle, action, badge, heading, note, page_layout, section, set_badge


def _choices(label: str) -> QComboBox:
    field = ElidedComboBox()
    field.setAccessibleName(label)
    field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    ComponentStyle.apply_static(field, ComponentKind.INPUT)
    return field


def _package_actions(on_package, on_open_release) -> QWidget:
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)
    layout.addWidget(heading("本地文件"))
    for title, detail, icon, callback in (
        ("制作汉化包", "离线打包为 ZIP 或 7z", "package", on_package),
        ("打开已有汉化包", "检查文件，预览发布", "folder", on_open_release),
    ):
        if callback is not None:
            button = CreationButton(title, detail, icon, panel)
            button.clicked.connect(lambda _checked, invoke=callback: invoke())
            button.refresh_icons(panel.palette())
            QApplication.instance().paletteChanged.connect(button.refresh_icons)
            layout.addWidget(button)
    return panel


class MyModsPage(QWidget):
    """Keep the last successful choice while a different page or file is being inspected."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        jobs,
        catalog: Callable[[], CatalogPort],
        account: Callable[[], NexusAccount | None],
        on_bind: Callable[[Selection], None],
        on_release: Callable[[Selection], None],
        on_settings: Callable[[], None],
        on_update: Callable[[Selection], None],
        has_project: Callable[[], bool] = lambda: True,
        on_package: Callable[[], None] | None = None,
        on_open_release: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._catalog = catalog
        self._account = account
        self._has_project = has_project
        self._request = 0
        self._cancel: Callable[[], None] | None = None
        self._selection: Selection | None = None
        self._team: TeamPage | None = None
        layout = page_layout(self)
        header = QHBoxLayout()
        header.addWidget(PageTitle("我的 Mod", "cloud"), 2)
        self._identity = ElidedLabel()
        self._identity.setTextFormat(Qt.TextFormat.PlainText)
        self._identity.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self._identity, 1)
        self._settings = action("账号设置", on_settings, icon="settings", quiet=True)
        header.addWidget(self._settings)
        layout.addLayout(header)
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        layout.addLayout(self._columns)
        self._directory = QWidget()
        library = QVBoxLayout(self._directory)
        library.setContentsMargins(0, 0, 0, 0)
        library.setSpacing(10)
        self._welcome, welcome = section(hero=True)
        self._offline = badge("未连接")
        welcome.addWidget(self._offline)
        welcome.addWidget(heading("Nexus Mods", large=True))
        self._welcome_text = note()
        welcome.addWidget(self._welcome_text)
        self._connect = action("连接账号", on_settings, icon="user", primary=True)
        self._refresh = action("加载我的 Mod", lambda: self._load_team(1), icon="list-details", primary=True)
        welcome.addSpacing(6)
        for button in (self._connect, self._refresh):
            welcome.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        library.addWidget(self._welcome)
        self._build_directory(library)
        self._columns.addWidget(self._directory, alignment=Qt.AlignmentFlag.AlignTop)

        feedback = QHBoxLayout()
        self._status = note()
        self._status.setAccessibleName("目录查询状态")
        feedback.addWidget(self._status, 1)
        self._stop = action("取消", self._cancel_request, quiet=True)
        feedback.addWidget(self._stop)
        library.addLayout(feedback)
        self._shortcuts = _package_actions(on_package, on_open_release)
        self._can_prepare = on_package is not None or on_open_release is not None
        self._columns.addWidget(self._shortcuts, alignment=Qt.AlignmentFlag.AlignTop)
        self._build_detail(on_bind, on_update, on_release)
        self._columns.addWidget(self._detail, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addStretch()
        self.reset()

    def _build_detail(self, on_bind, on_update, on_release) -> None:
        self._detail, detail = section(hero=True)
        top = QHBoxLayout()
        self._permission = badge()
        top.addWidget(self._permission)
        top.addStretch()
        self._numbers = action("查看编号", self._show_numbers, quiet=True)
        top.addWidget(self._numbers)
        self._close = action("", self._clear_selection, icon="x", quiet=True)
        self._close.setToolTip("取消选择")
        self._close.setAccessibleName("取消选择")
        top.addWidget(self._close)
        detail.addLayout(top)
        self._name = heading("")
        detail.addWidget(self._name)
        self._metadata = note()
        detail.addWidget(self._metadata)
        self._fields = QFormLayout()
        self._fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self._files = _choices("文件")
        self._files.currentIndexChanged.connect(self._choose_file)
        self._fields.addRow("文件", self._files)
        self._versions = _choices("文件版本")
        self._versions.currentIndexChanged.connect(self._choose_version)
        self._fields.addRow("版本", self._versions)
        detail.addLayout(self._fields)
        self._reason = note()
        detail.addWidget(self._reason)
        actions = FilterFlowLayout()
        actions.setSpacing(6)
        self._bind = action("关联工程", lambda: on_bind(self._selection), icon="folder")
        self._update = action("更新原版文件", lambda: on_update(self._selection), icon="download")
        self._release = action("发布预览", lambda: on_release(self._selection), icon="cloud-upload", primary=True)
        for button in (self._release, self._bind, self._update):
            actions.addWidget(button)
        detail.addLayout(actions)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        narrow = event.size().width() < 740
        self._columns.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self._columns.setSpacing(16 if narrow else 24)
        for index, ratio in enumerate((5, 3, 5)):
            self._columns.setStretch(index, 0 if narrow else ratio)
        self._show_catalog()

    def _show_catalog(self) -> None:
        compact = self._columns.direction() == QBoxLayout.Direction.TopToBottom
        self._catalog_panel.setVisible(self._team is not None if self._selection is None else not compact)

    def _build_directory(self, layout: QVBoxLayout) -> None:
        link_row = QHBoxLayout()
        self._link = QLineEdit()
        self._link.setPlaceholderText("粘贴原版或汉化页面链接")
        self._link.setAccessibleName("《天际特别版》Mod 官网链接")
        self._link.setClearButtonEnabled(True)
        self._link.returnPressed.connect(self._lookup)
        ComponentStyle.apply_static(self._link, ComponentKind.INPUT)
        link_row.addWidget(self._link, 1)
        self._lookup_button = action("打开", self._lookup, icon="search")
        link_row.addWidget(self._lookup_button)
        layout.addLayout(link_row)
        self._catalog_panel = QWidget()
        directory = QVBoxLayout(self._catalog_panel)
        directory.setContentsMargins(0, 0, 0, 0)
        directory.setSpacing(10)
        layout.addWidget(self._catalog_panel)
        search_row = QHBoxLayout()
        self._reload = action("刷新", lambda: self._load_team(1), icon="refresh", quiet=True)
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("搜索本页")
        self._filter.setAccessibleName("筛选本页 Mod")
        self._filter.setClearButtonEnabled(True)
        ComponentStyle.apply_static(self._filter, ComponentKind.INPUT)
        search_row.addWidget(self._filter, 1)
        search_row.addWidget(self._reload, alignment=Qt.AlignmentFlag.AlignLeft)
        directory.addLayout(search_row)
        self._mods = ModCatalogList()
        directory.addWidget(self._mods)
        self._filter.textChanged.connect(self._filter_list)
        self._mods.requested.connect(self._open_item)
        pager = FilterFlowLayout()
        pager.setSpacing(6)
        self._previous = action("上一页", lambda: self._load_team(self._team.page - 1), quiet=True)
        self._next = action("下一页", lambda: self._load_team(self._team.page + 1), quiet=True)
        self._open = action("查看文件", lambda: self._open_item(self._mods.currentItem()), quiet=True)
        self._mods.currentItemChanged.connect(self._update_controls)
        self._count = badge()
        for button in (self._count, self._previous, self._next, self._open):
            pager.addWidget(button)
        directory.addLayout(pager)

    @property
    def selection(self) -> Selection | None:
        return self._selection

    def reset(self) -> None:
        """Invalidate callbacks across account and project changes, including in-flight reads."""
        self._team = None
        self._link.clear()
        self._mods.clear()
        self._filter.clear()
        self._count.clear()
        account = self._account()
        self._welcome_text.setText(
            "查看你发布或参与管理的 Mod。" if account else "连接账号后，可以跟踪原版更新、发布汉化包。"
        )
        self._identity.set_full_text(account.name if account else "")
        self._identity.setToolTip(literal_tooltip(account.name) if account else "")
        self._clear_selection()

    def _clear_selection(self) -> None:
        self._request += 1
        self._cancel = None
        self._selection = None
        self._mods.setCurrentRow(-1)
        with QSignalBlocker(self._files), QSignalBlocker(self._versions):
            self._files.clear()
            self._versions.clear()
        self._name.clear()
        self._name.setToolTip("")
        self._metadata.clear()
        self._status.clear()
        self._update_controls()

    def refresh(self) -> None:
        """Returning to this tab must not issue a request or replace an in-flight choice."""
        self._update_controls()

    def _load_team(self, page: int) -> None:
        self._query("正在加载我的 Mod…", lambda catalog: catalog.team(page), self._show_team)

    def _show_team(self, team: TeamPage) -> None:
        self._team = team
        self._mods.set_team(team)
        self._filter_list()
        self._status.setText("" if team.items else "当前页没有 Mod，可以粘贴链接查找。")

    def _filter_list(self) -> None:
        if self._team is None:
            return
        shown = self._mods.filter_rows(self._filter.text())
        description = f"第 {self._team.page} 页" if self._team.page > 1 or self._team.has_next else f"{shown} 个 Mod"
        if self._filter.text().strip():
            description = f"本页找到 {shown} 个"
        set_badge(self._count, description)
        self._update_controls()

    def _open_item(self, item: QListWidgetItem | None) -> None:
        if item is None or item.isHidden():
            return
        page = item.data(Qt.ItemDataRole.UserRole)
        self._query(
            "正在读取文件列表…",
            lambda catalog: browse_page(catalog, page.page_id, expected_mod_id=page.mod_id),
            self._show_page,
        )

    def _lookup(self) -> None:
        try:
            page_id = parse_mod_url(self._link.text())
        except NexusError as exc:
            self._finish(str(exc))
            return
        self._link.clear()
        self._query("正在打开页面…", lambda catalog: browse_page(catalog, page_id), self._show_page)

    def _show_page(self, result: tuple[ModPage, tuple[ModFile, ...]]) -> None:
        page, files = result
        self._selection = Selection(page, files=files)
        self._name.setText(page.name)
        self._name.setToolTip(literal_tooltip(page.url))
        self._metadata.setText("  ·  ".join(filter(None, ("天际特别版", page.author, page.version))))
        set_badge(
            self._permission, "可发布" if page.can_publish else "仅查看", "success" if page.can_publish else "info"
        )
        names = Counter(file.name for file in files)
        with QSignalBlocker(self._files):
            self._files.clear()
            self._files.addItem("添加新文件" if page.can_publish else "选择原版文件")
            for file in files:
                self._files.addItem(file.name if names[file.name] == 1 else f"#{file.file_id} · {file.name}", file)
        self._show_versions(None, ())

    def _choose_file(self) -> None:
        file = self._files.currentData()
        if file is None:
            self._show_versions(None, ())
            self._update_controls()
            return
        self._query(
            "正在读取文件版本…",
            lambda catalog: catalog.versions(file.file_id),
            lambda versions: self._show_versions(file, versions),
        )

    def _show_versions(self, file: ModFile | None, versions: tuple[FileVersion, ...]) -> None:
        self._selection = replace(self._selection, file=file, versions=versions, version=None)
        labels = ["  ·  ".join(filter(None, (v.version, v.uploaded_at[:10], v.name))) for v in versions]
        counts = Counter(labels)
        with QSignalBlocker(self._versions):
            self._versions.clear()
            self._versions.addItem("选择版本")
            for label, version in zip(labels, versions, strict=True):
                self._versions.addItem(label if counts[label] == 1 else f"#{version.version_id} · {label}", version)
        self._status.clear()

    def _choose_version(self) -> None:
        self._selection = replace(self._selection, version=self._versions.currentData())
        self._update_controls()

    def _show_numbers(self) -> None:
        selected = self._selection
        lines = [selected.page.name, f"页面编号  {selected.page.page_id}"]
        if selected.file:
            lines.extend(("", selected.file.name, f"文件编号  {selected.file.file_id}"))
        if selected.version:
            lines.extend(("", selected.version.version, f"版本编号  {selected.version.version_id}"))
        open_text_details(self, "查看编号", "\n".join(lines))

    def _query[T](self, title: str, read: Callable[[CatalogPort], T], present: Callable[[T], None]) -> None:
        self._request += 1
        request = self._request
        catalog = self._catalog
        self._status.setText(title)

        def work(cancelled, progress):
            result = read(catalog())
            if cancelled():
                raise TaskCancelled()
            return result

        def done(value: T):
            if request == self._request:
                present(value)
                self._finish()

        def failed(message: str):
            if request == self._request:
                self._finish(message)

        cancel = self._jobs.submit(title, work, done, failed)
        if request == self._request:
            self._cancel = cancel
            self._update_controls()

    def _finish(self, message: str = "") -> None:
        self._request += 1
        self._cancel = None
        if message:
            self._status.setText(message)
        if self._selection:
            with QSignalBlocker(self._files):
                file = self._selection.file
                self._files.setCurrentIndex(self._selection.files.index(file) + 1 if file else 0)
        self._update_controls()

    def _cancel_request(self) -> None:
        cancel = self._cancel
        self._finish("已取消查询。")
        if cancel:
            cancel()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape and (self._cancel or self._selection):
            if self._cancel:
                self._cancel_request()
            else:
                self._clear_selection()
            (self._mods if self._mods.isVisible() else self._link).setFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def _update_controls(self) -> None:
        ready = self._account() is not None
        idle = self._cancel is None
        selection = self._selection
        item = self._mods.currentItem()
        self._welcome.setVisible(self._team is None and selection is None)
        self._offline.setVisible(not ready)
        self._settings.setVisible(ready)
        self._identity.setVisible(ready)
        self._connect.setVisible(not ready)
        self._refresh.setVisible(ready)
        self._shortcuts.setVisible(self._can_prepare and selection is None)
        self._detail.setVisible(selection is not None)
        self._show_catalog()
        self._status.setVisible(bool(self._status.text()))
        self._stop.setVisible(not idle)
        for field in (self._link, self._lookup_button):
            field.setVisible(ready)
            field.setEnabled(ready)
        self._refresh.setEnabled(ready and idle)
        self._reload.setVisible(ready and (self._team is not None or selection is not None))
        self._reload.setText("刷新" if self._team else "加载我的 Mod")
        self._filter.setVisible(bool(self._team and self._team.items))
        if self._team is None:
            self._mods.hide()
        self._count.setVisible(bool(self._team and self._team.total_count))
        self._open.setEnabled(ready and item is not None and not item.isHidden())
        current = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._open.setVisible(
            self._open.isEnabled() and idle and (not selection or current.mod_id != selection.page.mod_id)
        )
        self._previous.setEnabled(ready and self._team is not None and self._team.page > 1)
        self._next.setEnabled(ready and self._team is not None and self._team.has_next)
        self._previous.setVisible(self._previous.isEnabled())
        self._next.setVisible(self._next.isEnabled())
        self._update_selection(ready, idle)

    def _update_selection(self, ready: bool, idle: bool) -> None:
        selection = self._selection
        self._files.setEnabled(ready and idle and self._files.count() > 1)
        self._versions.setEnabled(ready and idle and self._versions.count() > 1)
        self._numbers.setEnabled(selection is not None and idle)
        self._close.setEnabled(idle)
        self._fields.setRowVisible(self._files, self._files.count() > 1)
        self._fields.setRowVisible(self._versions, self._versions.count() > 1)
        selected = ready and idle and selection is not None
        writable = selected and selection.page.can_publish
        project = self._has_project()
        self._bind.setEnabled(project and selected and (writable or selection.file is not None))
        self._release.setEnabled(writable and (selection.file is None or bool(selection.versions)))
        self._update.setEnabled(project and selected and selection.version is not None)
        if selection is None:
            return
        self._bind.setText("关联工程" if selection.page.can_publish else "跟踪原版")
        self._bind.setVisible(project and (selection.page.can_publish or selection.file is not None))
        self._release.setVisible(selection.page.can_publish)
        self._update.setVisible(project and selection.version is not None)
        if selection.file and not selection.versions:
            reason = "未找到文件版本，请重新选择。"
        elif not selection.page.can_publish and not selection.files:
            reason = "没有可选的原版文件。"
        elif not project:
            reason = "打开工程后可保存关联。" if selection.page.can_publish else "请先打开工程再跟踪原版。"
        elif not selection.files:
            reason = "可在此页面添加第一个汉化包。"
        elif not selection.page.can_publish and selection.version is None:
            reason = "选择版本后可更新原版文件。"
        else:
            reason = ""
        self._reason.setVisible(bool(reason))
        self._reason.setText(reason)
