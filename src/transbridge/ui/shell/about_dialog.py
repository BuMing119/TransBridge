# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Theme-aware About dialog with capabilities, attributions, license viewer, and update entry."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import sys

from PyQt6.QtCore import QT_VERSION_STR, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge import __version__
from transbridge.ui.foundation.accessibility import configure_accessible_widget, update_accessible_state
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, configure_dialog, make_primary_button
from transbridge.ui.foundation.components.review import style_readonly_field

from .about_info import (
    APP_NAME,
    APP_TAGLINE,
    ATTRIBUTION_SUMMARY,
    CAPABILITY_SUMMARY,
    FORMAT_SUMMARY,
    ISSUES_URL,
    LICENSE_SUMMARY,
    RELEASES_URL,
    REPOSITORY_URL,
    build_diagnostic_summary,
    read_legal_document,
)

try:
    from PyQt6.QtCore import PYQT_VERSION_STR
except ImportError:  # pragma: no cover - defensive fallback
    PYQT_VERSION_STR = ""


def _app_icon_path() -> Path | None:
    bundle_root = getattr(sys, "_MEIPASS", None)
    candidate = (
        Path(bundle_root) / "transbridge" / "ui" / "assets" / "transbridge.ico"
        if bundle_root is not None
        else Path(__file__).resolve().parents[1] / "assets" / "transbridge.ico"
    )
    return candidate if candidate.is_file() else None


class _LegalDocumentsDialog(QDialog):
    """Read-only viewer for NOTICE and LICENSE documents."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setProperty("tbTaskDialog", True)
        self.setWindowTitle("许可协议与第三方声明")
        configure_accessible_widget(
            self,
            name="许可协议与第三方声明",
            description="查看 TransBridge 的 NOTICE 与 LICENSE 原文",
        )
        self.setMinimumSize(640, 480)
        self.resize(740, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)

        tabs = QTabWidget(self)
        ComponentStyle.apply_static(tabs, ComponentKind.TABS)
        for label, kind in (("声明与致谢 (NOTICE)", "notice"), ("开源协议 (LICENSE)", "license")):
            editor = QPlainTextEdit(self)
            style_readonly_field(editor)
            editor.setPlainText(read_legal_document(kind))
            editor.setAccessibleName(label)
            tabs.addTab(editor, label)
        layout.addWidget(tabs, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        close_button = make_primary_button("关闭", self)
        close_button.setDefault(True)
        close_button.clicked.connect(self.accept)
        actions.addWidget(close_button)
        layout.addLayout(actions)


class AboutDialog(QDialog):
    """Structured About dialog following the shared task-dialog visual tokens."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        version: str = __version__,
        on_check_update: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._version = version
        self._on_check_update = on_check_update
        self._legal_dialog: _LegalDocumentsDialog | None = None

        configure_dialog(self)
        self.setProperty("tbTaskDialog", True)
        self.setWindowTitle("关于 TransBridge")
        configure_accessible_widget(
            self,
            name="关于 TransBridge",
            description="查看 TransBridge 版本、功能概览、作者致谢与开源许可",
        )
        self.setMinimumSize(560, 480)
        self.resize(640, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 20)
        root.setSpacing(16)

        root.addLayout(self._build_header())
        root.addWidget(self._build_overview_card())
        root.addWidget(self._build_credits_card())
        root.addLayout(self._build_links_row())
        root.addLayout(self._build_footer())

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(16)

        icon_label = QLabel(self)
        icon_label.setFixedSize(56, 56)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_path = _app_icon_path()
        if icon_path is not None:
            pixmap = QPixmap(str(icon_path))
            if not pixmap.isNull():
                icon_label.setPixmap(
                    pixmap.scaled(
                        56,
                        56,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        header.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)

        title_column = QVBoxLayout()
        title_column.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_label = QLabel(APP_NAME, self)
        title_label.setProperty("tbTaskTitle", True)
        title_row.addWidget(title_label)

        self._version_badge = QLabel(f"v{self._version}", self)
        self._version_badge.setObjectName("tbUpdateBadge")
        self._version_badge.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._version_badge.setAccessibleName(f"当前版本 v{self._version}")
        title_row.addWidget(self._version_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        title_column.addLayout(title_row)

        tagline = QLabel(APP_TAGLINE, self)
        tagline.setProperty("tbTaskSubtitle", True)
        tagline.setWordWrap(True)
        title_column.addWidget(tagline)

        header.addLayout(title_column, 1)
        return header

    def _build_overview_card(self) -> QFrame:
        card = QFrame(self)
        card.setProperty("tbTaskSurface", True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        layout.addWidget(self._section_label("功能定位与支持格式", card))
        capability = self._body_label(CAPABILITY_SUMMARY, card)
        formats_title = QLabel("支持格式", card)
        formats_title.setProperty("tbTaskMeta", True)
        formats = self._body_label(FORMAT_SUMMARY, card)
        formats.setProperty("tbTaskHint", True)
        layout.addWidget(capability)
        layout.addWidget(formats_title)
        layout.addWidget(formats)
        return card

    def _build_credits_card(self) -> QFrame:
        card = QFrame(self)
        card.setProperty("tbTaskSurface", True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        heading_row = QHBoxLayout()
        heading_row.addWidget(self._section_label("致谢与开源许可", card))
        heading_row.addStretch(1)
        self._legal_button = QPushButton("查看许可与声明…", card)
        ComponentStyle.apply_static(self._legal_button, ComponentKind.BUTTON)
        self._legal_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._legal_button.clicked.connect(self._open_legal_documents)
        heading_row.addWidget(self._legal_button)
        layout.addLayout(heading_row)

        layout.addWidget(self._body_label(ATTRIBUTION_SUMMARY, card))
        license_label = self._body_label(LICENSE_SUMMARY, card)
        license_label.setProperty("tbTaskHint", True)
        layout.addWidget(license_label)
        return card

    def _build_links_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        for text, url in (
            ("GitHub 仓库 ↗", REPOSITORY_URL),
            ("问题反馈 ↗", ISSUES_URL),
            ("版本发布 ↗", RELEASES_URL),
        ):
            button = QPushButton(text, self)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(url)
            button.clicked.connect(lambda _checked=False, target=url: self._open_url(target))
            row.addWidget(button)

        row.addStretch(1)

        self._copy_feedback = QLabel(self)
        self._copy_feedback.setProperty("tbTaskMeta", True)
        self._copy_feedback.hide()
        row.addWidget(self._copy_feedback)

        self._copy_info_button = QPushButton("复制版本信息", self)
        ComponentStyle.apply_static(self._copy_info_button, ComponentKind.BUTTON)
        self._copy_info_button.setAccessibleName("复制版本与环境信息")
        self._copy_info_button.clicked.connect(self._copy_diagnostics)
        row.addWidget(self._copy_info_button)
        return row

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self._check_update_button = QPushButton("检查更新", self)
        ComponentStyle.apply_static(self._check_update_button, ComponentKind.BUTTON)
        self._check_update_button.clicked.connect(self._trigger_check_update)
        self._check_update_button.setVisible(self._on_check_update is not None)
        footer.addWidget(self._check_update_button)

        footer.addStretch(1)

        self._close_button = make_primary_button("关闭", self)
        self._close_button.setDefault(True)
        self._close_button.clicked.connect(self.accept)
        footer.addWidget(self._close_button)
        return footer

    def _section_label(self, text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setProperty("tbTaskSectionTitle", True)
        return label

    def _body_label(self, text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def diagnostic_text(self) -> str:
        return build_diagnostic_summary(
            self._version,
            qt_version=QT_VERSION_STR,
            pyqt_version=PYQT_VERSION_STR,
        )

    def _copy_diagnostics(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.diagnostic_text())
        self._copy_feedback.setText("已复制版本与环境信息")
        self._copy_feedback.show()
        update_accessible_state(self._copy_info_button, "已复制版本与环境信息")

    def _trigger_check_update(self) -> None:
        if self._on_check_update is not None:
            self._on_check_update()

    def _open_legal_documents(self) -> None:
        if self._legal_dialog is None:
            self._legal_dialog = _LegalDocumentsDialog(self)
        self._legal_dialog.show()
        self._legal_dialog.raise_()
        self._legal_dialog.activateWindow()

    @staticmethod
    def _open_url(url: str) -> None:
        parsed = QUrl(url)
        if parsed.scheme().lower() in {"https", "http"} and parsed.host():
            QDesktopServices.openUrl(parsed)


__all__ = ["AboutDialog"]
