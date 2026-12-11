# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Parse selected plugins in order and publish successful sources together."""

import logging
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.plugin_parser import PluginParser
from transbridge.ui.projection_types import CollectionSlot
from transbridge.ui.workers import ApiWorker

_logger = logging.getLogger(__name__)


def _parse_slot(path: str, language: str) -> CollectionSlot:
    parser = PluginParser()
    collection = TranslationEntryCollection(parser.parse_plugin(Path(path), raise_on_error=True))
    return CollectionSlot(
        label=Path(path).stem,
        collection=collection,
        esp_path=path,
        strings_lang=language,
        plugin=parser.get_plugin(),
        strings_lookup=parser.get_strings_lookup(),
    )


class PluginParseBatch(QObject):
    progress = pyqtSignal(int, int)
    completed = pyqtSignal(object, int)

    def __init__(self, paths, language, *, track_worker, parent):
        super().__init__(parent)
        self._paths = tuple(paths)
        self._language = language
        self._track_worker = track_worker
        self._index = 0
        self._slots = []

    def start(self):
        self._next()

    def _next(self):
        if self._index == len(self._paths):
            self.completed.emit(tuple(self._slots), len(self._paths) - len(self._slots))
            self.deleteLater()
            return
        path = self._paths[self._index]
        self.progress.emit(self._index + 1, len(self._paths))
        worker = ApiWorker(_parse_slot, path, self._language)
        worker.result.connect(self._parsed)
        worker.error.connect(self._failed)
        worker.start()
        self._track_worker(worker)

    @pyqtSlot(object)
    def _parsed(self, slot):
        self._slots.append((self._paths[self._index], slot))
        self._index += 1
        self._next()

    @pyqtSlot(str)
    def _failed(self, message):
        _logger.warning("批量解析插件 %s 失败：%s", self._paths[self._index], message)
        self._index += 1
        self._next()
