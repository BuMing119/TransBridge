# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.fileops import FilterRules

from .build import BuildStage
from .diff import DiffStage
from .discover import DiscoverStage
from .extract import ExtractStage
from .filter import FilterStage
from .migration_plan import MigrationPlanStage
from .publish import PublishStage
from .translation import PluginTranslationPort, TranslationStage
from .xml import XmlStage, XmlTranslationPort


def default_stages(
    *,
    rules: FilterRules | None = None,
    plugin_port: PluginTranslationPort | None = None,
    xml_port: XmlTranslationPort | None = None,
) -> tuple:
    active_rules = rules or FilterRules()
    return (
        DiscoverStage(),
        ExtractStage(),
        DiffStage(active_rules),
        MigrationPlanStage(),
        TranslationStage(plugin_port),
        XmlStage(xml_port),
        FilterStage(active_rules),
        BuildStage(active_rules),
        PublishStage(),
    )
