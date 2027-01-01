# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose an existing translation page and a local archive in either order."""

from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QStringListModel, Qt
from PyQt6.QtWidgets import QBoxLayout, QComboBox, QHBoxLayout, QListView, QSizePolicy, QVBoxLayout, QWidget

from transbridge.application.nexus.contracts import NexusAccount, Selection
from transbridge.application.nexus.release_plan import ReleaseArchive
from transbridge.application.nexus.update_check import compare_chain
from transbridge.application.projects.nexus_binding import NexusTarget
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.components.review import literal_tooltip
from transbridge.ui.workbench.filter_flow_layout import FilterFlowLayout

from .fomod_summary import package_brief
from .presentation import action, badge, heading, human_size, note, section, set_badge


def _actions(*buttons) -> FilterFlowLayout:
    row = FilterFlowLayout()
    row.setSpacing(6)
    for button in buttons:
        row.addWidget(button)
    return row


class ReleaseInputs(QWidget):
    def __init__(
        self, parent, *, browse, settings, use_default, reload_page, choose, package, source_name, scheme_name
    ) -> None:
        super().__init__(parent)
        self._source_name: Callable[[str], str] = source_name
        self._scheme_name: Callable[[str], str] = scheme_name
        self._has_settings = settings is not None
        main = QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(10)
        self._columns = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._columns.setSpacing(16)
        main.addLayout(self._columns)

        page_card, page = section("汉化页面", icon="cloud", hero=True)
        self._columns.addWidget(page_card, 1)
        self.page_name = heading("")
        self.page_name.setAccessibleName("选择的汉化页面")
        self.page_info = note()
        self.page_badge = badge()
        self._row(page, self.page_name, self.page_badge)
        page.addWidget(self.page_info)
        self.chooser = ElidedComboBox()
        self.chooser.setAccessibleName("工程关联的汉化页面")
        self.chooser.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chooser.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ComponentStyle.apply_static(self.chooser, ComponentKind.INPUT)
        self.load = action("使用此页", use_default)
        self._row(page, self.chooser, self.load)
        self.connect_account = action("连接账号", settings, icon="user", primary=True)
        self.browse = action("选择汉化页面", browse, icon="list-details")
        self.reload = action("刷新", reload_page, icon="refresh", quiet=True)
        page.addStretch()
        page.addLayout(_actions(self.connect_account, self.browse, self.reload))

        archive_card, package_layout = section("汉化包", icon="package")
        self._columns.addWidget(archive_card, 1)
        self.archive_name = heading("")
        self.archive_name.setAccessibleName("汉化包文件名")
        self.archive_info = note()
        self.archive_badge = badge()
        self._row(package_layout, self.archive_name, self.archive_badge)
        package_layout.addWidget(self.archive_info)
        self.choose = action("选择汉化包", choose, icon="folder")
        self.build = action("离线打包", lambda: package(), icon="package", quiet=True)
        self.contents = action("查看文件", None, icon="list-details", quiet=True)
        self.contents.setCheckable(True)
        package_layout.addStretch()
        package_layout.addLayout(_actions(self.choose, self.build, self.contents))
        self.members = QListView()
        self.members.setModel(QStringListModel(self.members))
        self.members.setUniformItemSizes(True)
        self.members.setAccessibleName("汉化包内的文件")
        self.members.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.members.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.members.setAlternatingRowColors(True)
        self.members.setFrameShape(QListView.Shape.NoFrame)
        self.members.setSpacing(2)
        self.members.hide()
        self.contents.toggled.connect(self.members.setVisible)
        self.contents.toggled.connect(lambda visible: self.contents.setText("收起文件" if visible else "查看文件"))
        main.addWidget(self.members)

    @staticmethod
    def _row(column, left, right) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(left, 1)
        row.addWidget(right)
        column.addLayout(row)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        narrow = event.size().width() < max(670, self.fontMetrics().horizontalAdvance("汉") * 45)
        direction = QBoxLayout.Direction
        self._columns.setDirection(direction.TopToBottom if narrow else direction.LeftToRight)

    def defaults(self, account: NexusAccount | None, targets: tuple[NexusTarget, ...]) -> None:
        selected = self.chooser.currentData()
        self.chooser.clear()
        if account:
            for index, target in enumerate(targets, 1):
                scheme = self._scheme_name(target.scheme_id) if target.scheme_id else ""
                sources = "、".join(filter(None, map(self._source_name, target.source_ids)))
                label = " · ".join(filter(None, (sources, scheme))) or f"关联页面 {index}"
                if len(targets) > 1 and (sources or scheme):
                    label = f"{index}. {label}"
                effect = "更新文件" if target.file_id else "添加文件"
                if target.account_id != account.account_id:
                    effect = "其他账号"
                self.chooser.addItem(f"{label} · {effect}", target)
                details = f"{label} · 页面 {target.page_id}" + (f" · 文件 {target.file_id}" if target.file_id else "")
                self.chooser.setItemData(index - 1, literal_tooltip(details), Qt.ItemDataRole.ToolTipRole)
                if target == selected:
                    self.chooser.setCurrentIndex(index - 1)
        self.chooser.setVisible(bool(self.chooser.count()))
        self.load.setVisible(bool(self.chooser.count()))

    def page(
        self,
        account: NexusAccount | None,
        selection: Selection | None = None,
        *,
        updating: bool = False,
        message: str = "",
        loading: bool = False,
        retry: bool = False,
    ) -> None:
        self.connect_account.setVisible(not account and self._has_settings)
        self.browse.setVisible(bool(account))
        self.reload.setVisible(bool(selection) or retry)
        self.reload.setText("重试" if retry else "刷新")
        self.browse.setText("更换页面" if selection else "选择汉化页面")
        self.page_name.setToolTip(literal_tooltip(selection.page.url) if selection else "")
        self.page_name.setText((selection.page.name or "未命名的汉化页面") if selection else "")
        self.page_name.setVisible(bool(selection))
        self.page_badge.setVisible(bool(selection))
        if selection:
            writable = selection.page.can_publish
            set_badge(self.page_badge, "可发布" if writable else "权限不足", "success" if writable else "error")
            page = selection.page
            if not writable:
                message = "当前账号没有发布权限，请更换页面或账号。"
            elif updating and selection.file:
                file = selection.file
                chain = compare_chain(file.file_id, selection.versions)
                latest = chain.latest if chain.status != "待核实" else None
                version = f"当前 {latest.version}" if latest else "版本待确认"
                message = f"更新 {file.name} · {version}"
            else:
                message = "添加新文件" + (f" · 页面版本 {page.version}" if page.version else "")
        if loading:
            message = "正在读取页面和文件…"
        prompt = "连接 Nexus Mods 后即可发布。" if self._has_settings else "请在设置中连接 Nexus Mods。"
        self.page_info.setText(message or (f"已连接 · {account.name}" if account else prompt))

    def archive(self, archive: ReleaseArchive | None = None, *, message: str = "") -> None:
        self.archive_name.setText(Path(archive.path).name if archive else "")
        self.archive_name.setToolTip(literal_tooltip(archive.path) if archive else "")
        self.archive_name.setVisible(bool(archive))
        self.archive_badge.setVisible(bool(archive))
        if archive:
            summary = archive.fomod
            message = f"{human_size(archive.size)} · {len(archive.members):,} 个文件"
            if summary is not None:
                message += f"\n{package_brief(summary)}"
            if summary and (summary.partial or summary.notices or summary.untranslated):
                set_badge(self.archive_badge, "请核对", "warning")
            else:
                set_badge(self.archive_badge, "已检查", "success")
        self.archive_info.setText(message or "选择已有的 ZIP、7z，或从导出文件打包。")
        self.choose.setText("更换汉化包" if archive else "选择汉化包")
        self.contents.setChecked(False)
        self.contents.setVisible(bool(archive))
        self.members.model().setStringList(list(archive.members) if archive else [])
        if archive:
            row_height = self.members.sizeHintForRow(0) + self.members.spacing() * 2
            self.members.setFixedHeight(
                min(7, len(archive.members)) * row_height + self.members.horizontalScrollBar().sizeHint().height()
            )

    def guide(self, *, connected: bool, selected: bool, inspected: bool) -> None:
        for button, primary in (
            (self.browse, connected and not selected),
            (self.choose, not inspected and (selected if connected else not self._has_settings)),
        ):
            state = SemanticState.PRIMARY if primary else SemanticState.DEFAULT
            if button.property("tbSemanticState") != state.value:
                ComponentStyle.apply_state(button, state)
