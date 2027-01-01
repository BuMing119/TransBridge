# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Shared format scope for pairing and applying personal dictionary translations."""

from transbridge.application.io.contracts import FormatId

PLUGIN_SUFFIXES = frozenset({".esp", ".esm", ".esl"})
TRANSLATION_LABELS = {
    FormatId.PLUGIN_SSE: "汉化插件",
    FormatId.XML_XT: "xTranslator XML",
    FormatId.XML_EET: "ESP-ESM Translator XML",
    FormatId.BINARY_EET: "EET",
    FormatId.SST_SSU8: "SST SSU8",
    FormatId.SST_SSU9: "SST SSU9",
    FormatId.JSON_DSD: "DSD JSON",
    FormatId.JSON_PARATRANZ: "ParaTranz JSON",
}
TRANSLATION_FORMATS = frozenset(TRANSLATION_LABELS)
