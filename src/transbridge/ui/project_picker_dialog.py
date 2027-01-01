# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Choose a local project by its catalog name."""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from transbridge.application.projects import ProjectCatalogQuery, ProjectCatalogSnapshot
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState, configure_dialog
from transbridge.ui.foundation.components.review import literal_tooltip, style_review_list
from transbridge.ui.foundation.tabler_icons import tabler_icon
from transbridge.ui.project_feedback import project_messages
from transbridge.ui.project_package_dialogs import choose_project_package
from transbridge.ui.workers import ApiWorker


class ProjectPickerDialog(QDialog):
    path_selected = pyqtSignal(str)
    package_selected = pyqtSignal(str)

    def __init__(self, catalog: ProjectCatalogQuery | None, active_id: str | None, directory: str, parent=None):
        super().__init__(parent)
        configure_dialog(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("打开工程")
        self.resize(520, 360)
        self._active_id = active_id
        self._directory = directory
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        self._status = QLabel("正在读取本地工程…", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self.projects = QListWidget(self)
        style_review_list(self.projects)
        self.projects.setAccessibleName("本地工程")
        layout.addWidget(self.projects, 1)
        footer = QHBoxLayout()
        import_package = QPushButton("导入工程包…", self)
        import_package.clicked.connect(self._choose_package)
        footer.addWidget(import_package)
        more = QPushButton("更多选项", self)
        menu = QMenu(more)
        menu.addAction("选择本地工程数据库…", self._browse)
        more.setMenu(menu)
        footer.addWidget(more)
        footer.addStretch()
        buttons = QDialogButtonBox(self)
        self.open_button = buttons.addButton("打开", QDialogButtonBox.ButtonRole.AcceptRole)
        self.open_button.setDefault(True)
        self.open_button.setEnabled(False)
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._open_selected)
        buttons.rejected.connect(self.reject)
        self.projects.itemActivated.connect(self._open_selected)
        self.projects.itemSelectionChanged.connect(
            lambda: self.open_button.setEnabled(bool(self.projects.selectedItems()))
        )
        for button in (import_package, more, *buttons.buttons()):
            ComponentStyle.apply_static(button, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.open_button, SemanticState.PRIMARY)
        footer.addWidget(buttons)
        layout.addLayout(footer)
        self.projects.setFocus()

        if catalog is None:
            self._load_failed()
        else:
            worker = ApiWorker(catalog.list_projects, route_http_errors=False, report_api_status=False)
            worker.result.connect(self._populate)
            worker.error.connect(self._load_failed)
            worker.start()

    def _populate(self, snapshot: ProjectCatalogSnapshot) -> None:
        folder = tabler_icon(self.projects, "folder", 18)
        for project in snapshot.projects:
            name = project.name
            if project.project_id == self._active_id:
                name += "（当前工程）"
            if not project.available:
                name += " · 暂时无法打开"
            item = QListWidgetItem(folder, name)
            item.setSizeHint(QSize(0, self.projects.fontMetrics().height() + 14))
            item.setData(Qt.ItemDataRole.UserRole, project.path)
            item.setToolTip(literal_tooltip(f"{name}\n{project.path}"))
            if not project.available:
                item.setFlags(item.flags() & ~(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable))
            self.projects.addItem(item)
        messages = project_messages(snapshot.diagnostics, "部分工程信息未能读取。请检查工程文件。")
        if not snapshot.projects and not messages:
            messages = ("尚无本地工程。可以新建工程，或导入已有的 .transbridge 工程包。",)
        self._status.setText("\n".join(messages))
        self._status.setVisible(bool(messages))

    def _load_failed(self, _reason: str = "") -> None:
        # ApiWorker already logged the exception. Its error signal can contain local paths.
        self._status.setText("无法读取本地工程列表。\n可导入工程包，或在「更多选项」中选择本地工程数据库。")
        self._status.show()

    def _open_selected(self) -> None:
        if selected := self.projects.selectedItems():
            self._choose(selected[0].data(Qt.ItemDataRole.UserRole))

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地工程数据库", self._directory, "本地工程数据库 (project.sqlite3)"
        )
        if path:
            self._choose(path)

    def _choose(self, path: str) -> None:
        self.accept()
        self.path_selected.emit(path)

    def _choose_package(self) -> None:
        if path := choose_project_package(self):
            self.accept()
            self.package_selected.emit(path)
