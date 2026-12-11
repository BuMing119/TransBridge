"""Legacy callers and the translation package must share one set of runtime types."""

from transbridge.ai_translator import translation_request, translation_reuse, translation_rounds, translator
from transbridge.ai_translator.stream_repetition import StreamRepetitionDetector
from transbridge.ai_translator.translation_stream import TranslationStream
from transbridge.ai_translator.translator import auto_translator, config, request, result, reuse, rounds


def test_translator_public_types_are_the_implementation_types():
    assert translator.AutoTranslator is auto_translator.AutoTranslator
    assert translator.TranslatorConfig is config.TranslatorConfig
    assert translator.TranslationResult is result.TranslationResult
    assert translator.TranslationStream is TranslationStream
    assert translator.StreamRepetitionDetector is StreamRepetitionDetector


def test_previous_pipeline_imports_resolve_to_the_same_operations():
    assert translation_request.translation_request is request.translation_request
    assert translation_reuse.TranslationReuseResult is reuse.TranslationReuseResult
    assert translation_reuse.admit_translation_reuse is reuse.admit_translation_reuse
    assert translation_reuse.select_translation_reuse is reuse.select_translation_reuse
    assert translation_rounds.run_translation_rounds is rounds.run_translation_rounds
