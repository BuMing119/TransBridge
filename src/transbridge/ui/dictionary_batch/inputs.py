# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File and folder choices for batch dictionary collection."""

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QMenu, QPushButton

from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.foundation.tabler_icons import tabler_icon

PLUGINS = "游戏插件 (*.esp *.esm *.esl)"
TRANSLATIONS = "译文文件 (*.xml *.sst *.eet *.json)"
ALL_TRANSLATIONS = "译文文件 (*.xml *.sst *.eet *.json *.esp *.esm *.esl);;所有文件 (*)"


class AddFilesButton(QPushButton):
    files_selected = pyqtSignal(tuple)
    strings_selected = pyqtSignal(tuple)

    def __init__(self, parent, *, originals: bool):
        super().__init__("添加原文插件" if originals else "添加译文", parent)
        self.setAutoDefault(False)
        ComponentStyle.apply_static(self, ComponentKind.BUTTON)
        self.setIcon(tabler_icon(self, "plus", 16))
        menu = QMenu(self)
        if originals:
            menu.addAction("选择文件…", lambda: self._files("选择原文插件", PLUGINS))
        else:
            menu.addAction("翻译文件…", lambda: self._files("选择翻译文件", TRANSLATIONS))
            menu.addAction("已汉化插件…", lambda: self._files("选择已汉化插件", PLUGINS))
            menu.addAction("Strings 文件夹…", lambda: self._folder("选择 Strings 文件夹", strings=True))
            menu.addSeparator()
        title = "选择原文插件文件夹" if originals else "选择译文文件夹"
        menu.addAction("选择文件夹…", lambda: self._folder(title))
        self.setMenu(menu)

    def _files(self, title: str, pattern: str):
        paths, _ = QFileDialog.getOpenFileNames(self, title, "", pattern + ";;所有文件 (*)")
        if paths:
            self.files_selected.emit(tuple(map(Path, paths)))

    def _folder(self, title: str, *, strings: bool = False):
        path = QFileDialog.getExistingDirectory(self, title)
        if path:
            signal = self.strings_selected if strings else self.files_selected
            signal.emit((Path(path),))


def choose_plugin(table, index, pair, on_selected):
    def browse():
        path, _ = QFileDialog.getOpenFileName(table, "选择原文插件", "", PLUGINS)
        if path:
            on_selected(Path(path))

    if not pair.candidates:
        browse()
        return
    menu = QMenu(table)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    for path in pair.candidates:
        menu.addAction(str(path).replace("&", "&&"), lambda checked=False, plugin=path: on_selected(plugin))
    menu.addSeparator()
    menu.addAction("选择其他插件…", browse)
    menu.popup(table.viewport().mapToGlobal(table.visualRect(index).bottomLeft()))
