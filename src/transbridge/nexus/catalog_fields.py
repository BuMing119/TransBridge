# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate the v3 fields used for catalog selections without exposing response bodies."""

import re

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.privacy import validate_public_text


def object_field(row: dict, key: str) -> dict:
    value = row.get(key)
    if not isinstance(value, dict):
        raise NexusError("Nexus Mods 提供的信息不完整，请到官网查看。")
    return value


def rows(row: dict, key: str) -> list[dict]:
    value = row.get(key)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise NexusError("列表未能完整加载，请刷新后重试。")
    return value


def text_field(row: dict, key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise NexusError("无法读取页面内容，请刷新或到官网查看。")
    validate_public_text(value)
    return value


def identifier(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", value):
        raise NexusError("无法识别页面或文件，请到 Nexus Mods 官网查看。")
    validate_public_text(value)
    return value
