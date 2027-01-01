# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compatibility worker for hosts without an operation plan facade."""

from PyQt6.QtCore import QThread, pyqtSignal


class PipelineWorker(QThread):
    """后台执行 FomodPipeline.run。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        new_archive,
        old_archive,
        output_archive,
        fmt,
        target_lang,
        ai_enabled,
        rules,
        *,
        options,
        old_original_archive=None,
        dictionary_base_dir=None,
        game: str = "skyrimse",
        source_locale: str | None = None,
    ):
        super().__init__()
        self._options = options
        self._original = old_original_archive
        self._new = new_archive
        self._old = old_archive
        self._out = output_archive
        self._fmt = fmt
        self._lang = target_lang
        self._ai = ai_enabled
        self._rules = rules
        self._dictionary_base_dir = dictionary_base_dir
        self._game = game
        self._source_locale = source_locale

    def run(self):
        try:
            from transbridge.config.llm import LLMConfig
            from transbridge.fomod import FomodPipeline

            pipeline = FomodPipeline(
                rules=self._rules,
                llm_config=LLMConfig.load_from_file() if self._ai else None,
                dictionary_base_dir=self._dictionary_base_dir,
                game=self._game,
                source_locale=self._source_locale,
            )
            result = pipeline.run(
                self._new,
                self._out,
                old_archive=self._old or None,
                old_original_archive=self._original,
                options=self._options,
                fmt=self._fmt,
                target_lang=self._lang,
                ai_enabled=self._ai,
            )
            self.done.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
