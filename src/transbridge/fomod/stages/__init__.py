# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Adapters from existing FOMOD/fileops assets to the typed stage contracts."""

from .assembly import default_stages
from .build import BuildStage
from .diff import DiffStage
from .discover import DiscoverStage
from .extract import ExtractStage
from .filter import FilterStage
from .migration_plan import MigrationPlanStage
from .publish import PublishStage
from .translation import PluginTranslationPort, PluginTranslationSummary, TranslationStage
from .xml import XmlStage, XmlTranslationPort, XmlTranslationSummary

__all__ = [
    "PluginTranslationPort",
    "XmlTranslationPort",
    "PluginTranslationSummary",
    "XmlTranslationSummary",
    "DiscoverStage",
    "ExtractStage",
    "DiffStage",
    "MigrationPlanStage",
    "TranslationStage",
    "XmlStage",
    "FilterStage",
    "BuildStage",
    "PublishStage",
    "default_stages",
]
