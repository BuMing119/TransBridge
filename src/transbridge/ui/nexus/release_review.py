# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One approval for the selected files or just the remaining changes after a reconnect."""

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QStringListModel, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.journal import ReleaseRecord
from transbridge.application.nexus.release_plan import ReleasePlan, preflight
from transbridge.application.nexus.release_text import description_diff
from transbridge.application.nexus.update_check import compare_chain
from transbridge.application.preflight.operation import OperationPreflightResult, PreflightCheckStatus
from transbridge.ui.foundation.components import WrappingLabel, configure_dialog, make_separator
from transbridge.ui.foundation.components.review import style_dialog_buttons, style_readonly_field

from .fomod_summary import coverage_rows, review_notices
from .presentation import action, badge, heading, human_size, note, section

_CATEGORIES = {"main": "主文件", "optional": "可选文件", "miscellaneous": "其他文件"}
type Rows = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ReleasePreview:
    page: str
    account: str
    mode: str
    summary: Rows
    changes: Rows
    warnings: tuple[str, ...]
    details: Rows
    members: tuple[str, ...] = ()


def check_messages(result: OperationPreflightResult, *, name_error_inline: bool = False) -> str:
    """Prioritise actionable errors in the editor. The approval screen shows every warning."""
    if not result.ready:
        return "\n".join(
            f"{item.label} · {item.reason}"
            for item in result.checks
            if item.status == PreflightCheckStatus.BLOCKED and not (name_error_inline and item.check_id == "NAME")
        )
    warnings = {item.check_id: item.label for item in result.checks if item.status == PreflightCheckStatus.WARNING}
    if "ADAPTATION" in warnings and "LICENSE" in warnings:
        warnings["ADAPTATION"] = "请确认适用版本和发布许可"
        del warnings["LICENSE"]
    elif "LICENSE" in warnings:
        warnings["LICENSE"] = "请核对再分发许可"
    return " · ".join(warnings.values())


def _details(plan: ReleasePlan) -> Rows:
    target, scope = plan.selection, plan.scope
    rows = [("汉化页面", target.page.url), ("账号编号", str(plan.account.account_id))]
    if target.file:
        rows.append(("文件编号", target.file.file_id))
        rows.append(("已有版本", "、".join(f"{item.version}（#{item.version_id}）" for item in target.versions)))
    if scope.project_id:
        rows.extend((("工程编号", scope.project_id), ("翻译版本编号", scope.translation_version or "未记录")))
        if scope.scheme_id:
            rows.append(("方案编号", scope.scheme_id))
        if scope.source_ids:
            rows.append(("源文件编号", "、".join(scope.source_ids)))
        if scope.adapted_versions:
            rows.append(("对应原版编号", "\n".join(f"{key} → {version}" for key, version in scope.adapted_versions)))
    rows.append(("本地路径", plan.archive.path))
    return tuple(rows)


def _changes(plan: ReleasePlan, remaining: ReleaseRecord | None = None) -> Rows:
    page, fields = plan.selection.page, plan.metadata
    changes = []
    if fields.changelog and (not remaining or remaining.state("changelog") != "done"):
        changes.append(("追加更新日志", fields.changelog))
    if not remaining or remaining.state("page") != "done":
        if fields.summary is not None:
            changes.append(("页面简介", f"− {page.summary or ''}\n+ {fields.summary}"))
        if fields.page_description is not None:
            if remaining:
                changes.extend((("原页面正文", page.description or ""), ("修改后", fields.page_description)))
            else:
                changes.append(("页面正文", description_diff(page, fields.page_description) or "与原文相同"))
    return tuple(changes)


def _file_summary(plan: ReleasePlan) -> Rows:
    target, fields = plan.selection, plan.metadata
    rows = []
    version = fields.version
    if target.file:
        status = compare_chain(target.file.file_id, target.versions)
        before = status.latest.version if status.latest and status.status != "待核实" else "当前版本待确认"
        version = f"{before} → {version}"
        if target.file.name != fields.name:
            rows.append(("更新文件", target.file.name))
    rows.extend((("显示名称", f"{fields.name} · {_CATEGORIES[fields.category]}"), ("文件版本", version)))
    if target.file:
        rows.append(("发布后", "归档旧版本" if fields.archive_previous else "不归档旧版本"))
    current = target.page.version or "未标明"
    rows.append(("页面版本", f"{current} → {fields.version}" if fields.sync_version else f"{current}（不变）"))
    if fields.description:
        rows.append(("文件描述", fields.description))
    if fields.summary is None and fields.page_description is None:
        rows.append(("简介和正文", "保持不变"))
    return tuple(rows)


def prepare_review(
    plan: ReleasePlan,
    *,
    project_name: str = "",
    variant_name: str = "",
    source_names: tuple[str, ...] = (),
    scheme_name: str = "",
) -> ReleasePreview:
    """Prepare immutable display values and BBCode differences on the checking worker."""
    checked = preflight(plan)
    if not checked.ready:
        raise NexusError(check_messages(checked))
    archive, scope = plan.archive, plan.scope
    summary = list(_file_summary(plan))
    summary.append(("汉化包", f"{Path(archive.path).name} · {human_size(archive.size)}"))
    # The approval lists each affected part of the installer in place of
    # the editor's combined FOMOD warning. Permission is confirmed once below.
    warnings = [
        item.reason
        for item in checked.checks
        if item.status == PreflightCheckStatus.WARNING and item.check_id not in {"LICENSE", "FOMOD"}
    ]
    if archive.fomod is not None:
        summary.extend(coverage_rows(archive.fomod))
        warnings.extend(review_notices(archive.fomod))
    elif scope.project_id:
        summary.append(("工程", project_name or "当前工程"))
        scheme = scheme_name or ("所选方案" if scope.scheme_id else "默认方案")
        summary.append(("翻译版本", f"{variant_name or '当前版本'} · {scheme}"))
        if scope.source_ids:
            names = tuple(
                source_names[i] if i < len(source_names) and source_names[i] else f"源文件 {i + 1}"
                for i in range(len(scope.source_ids))
            )
            summary.append(("源文件", "、".join(names)))
        if scope.untranslated == scope.review == 0:
            summary.append(("翻译进度", "全部已翻译，无待复核条目"))
    else:
        summary.append(("关联工程", "无，不计入工程进度"))
    return ReleasePreview(
        plan.selection.page.name,
        plan.account.name,
        checked.expected_side_effects[0],
        tuple(summary),
        _changes(plan),
        tuple(warnings),
        _details(plan),
        archive.members,
    )


def _supplement(record: ReleaseRecord) -> ReleasePreview:
    plan = record.intent.plan()
    return ReleasePreview(
        plan.selection.page.name,
        plan.account.name,
        "文件已发布",
        (("已发布", f"{plan.metadata.name} · {plan.metadata.version}"),),
        _changes(plan, record),
        (),
        (("汉化页面", plan.selection.page.url), ("账号编号", str(plan.account.account_id))),
    )


def review_text(plan: ReleasePlan) -> str:
    """Plain-text representation for callers without a desktop surface."""
    item = prepare_review(plan)
    return "\n".join((
        item.mode,
        item.page,
        item.account,
        *(f"{title}　{value}" for title, value in item.summary + item.changes + item.details),
        *item.warnings,
        "请确认已获得再分发许可。",
        *item.members,
    ))


def _plain(text: str) -> QWidget:
    if len(text) > 1600 or text.count("\n") > 12:
        field = QPlainTextEdit()
        style_readonly_field(field)
        field.setTabChangesFocus(True)
        field.setPlainText(text)
        field.setMinimumHeight(7 * field.fontMetrics().lineSpacing())
        return field
    label = WrappingLabel()
    label.setText(text)
    return label


def review_rows(rows: Rows) -> QGridLayout:
    """Pair short captions with plain-text values that wrap at the available width."""
    grid = QGridLayout()
    grid.setColumnStretch(1, 1)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(7)
    for index, (title, text) in enumerate(rows):
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(title)
        label.setProperty("tbSecondary", True)
        grid.addWidget(label, index, 0, Qt.AlignmentFlag.AlignTop)
        value = _plain(text)
        value.setAccessibleName(title)
        grid.addWidget(value, index, 1)
    return grid


def _details_toggle(layout: QVBoxLayout, item: ReleasePreview) -> None:
    caption = f"查看详情（{len(item.members):,} 个文件）" if item.members else "查看详情"
    toggle = action(caption, None, icon="list-details", quiet=True)
    layout.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)
    details = QWidget()
    column = QVBoxLayout(details)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(10)
    layout.addWidget(details)
    details.hide()
    toggle.setCheckable(True)

    def reveal(visible: bool) -> None:
        if visible and not column.count():
            if item.members:
                listing = QListView()
                listing.setAccessibleName("包内文件")
                listing.setUniformItemSizes(True)
                listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
                listing.setTextElideMode(Qt.TextElideMode.ElideNone)
                listing.setModel(QStringListModel(item.members, listing))
                listing.setFixedHeight(min(7, len(item.members)) * listing.sizeHintForRow(0) + 22)
                column.addWidget(listing)
            column.addLayout(review_rows(item.details))
        toggle.setText("收起详情" if visible else caption)
        details.setVisible(visible)

    toggle.toggled.connect(reveal)


def _add_item(outer: QVBoxLayout, item: ReleasePreview, position: str = "") -> None:
    card, layout = section(hero=True)
    line = QHBoxLayout()
    line.addWidget(badge(item.mode, "info" if item.members else "success"))
    owner = note()
    owner.setText(f"天际特别版 · 账号 {item.account}")
    line.addWidget(owner, 1)
    if position:
        line.addWidget(QLabel(position))
    layout.addLayout(line)
    title = heading("")
    title.setText(item.page)
    layout.addWidget(title)
    layout.addWidget(make_separator())
    layout.addLayout(review_rows(item.summary))
    if item.warnings:
        layout.addWidget(make_separator())
        flags = QHBoxLayout()
        flags.addWidget(badge("请核对", "warning"), alignment=Qt.AlignmentFlag.AlignTop)
        flags.addWidget(_plain("\n".join(item.warnings)), 1)
        layout.addLayout(flags)
    if item.changes:
        layout.addWidget(make_separator())
        for title, text in item.changes:
            layout.addWidget(heading(title))
            value = _plain(text)
            value.setAccessibleName(title)
            layout.addWidget(value)
    _details_toggle(layout, item)
    outer.addWidget(card)


class ReleaseReview(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        text: str | tuple[ReleasePreview, ...] | ReleaseRecord,
        *,
        supplement: bool = False,
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setProperty("tbNexusPage", True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("确认剩余修改" if supplement else "发布预览")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName(self.windowTitle())
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        items = QVBoxLayout(content)
        items.setContentsMargins(0, 0, 0, 0)
        items.setSpacing(14)
        if isinstance(text, str):
            items.addWidget(_plain(text))
        elif isinstance(text, ReleaseRecord):
            _add_item(items, _supplement(text))
        else:
            for index, item in enumerate(text, 1):
                _add_item(items, item, f"{index} / {len(text)}" if len(text) > 1 else "")
        items.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        prompt = "只保存以上修改，不会再次上传汉化包。" if supplement else "发布即确认已获得包内所有文件的再分发许可。"
        layout.addWidget(WrappingLabel(prompt))
        buttons = QDialogButtonBox.StandardButton
        box = QDialogButtonBox(buttons.Cancel | buttons.Ok)
        publish = box.button(buttons.Ok)
        publish.setText("保存修改" if supplement else "发布到 Nexus Mods")
        publish.setAutoDefault(False)
        cancel = box.button(buttons.Cancel)
        cancel.setText("取消" if supplement else "返回编辑")
        cancel.setDefault(True)
        cancel.setFocus()
        style_dialog_buttons(box, primary=buttons.Ok)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)
        self.ensurePolished()
        screen = self.screen().availableGeometry()
        width = min(650, max(330, screen.width() - 48))
        height = max(340, content.heightForWidth(width - 32) + 122)
        self.resize(width, min(height, 720, max(340, screen.height() - 72)))
