# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Inputs that define the scope of an automatic translation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from transbridge.paratranz.config_manager import LLMConfig


@dataclass
class TranslatorConfig:
    llm_config: LLMConfig
    esp_path: str
    overwrite: bool = False  # True = 全部重翻，False = 仅翻未翻译
