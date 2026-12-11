# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class HITLType(Enum):
    CONFIRM = "confirm"
    FILE_SELECT = "file_select"
    COMPARE_CONFIRM = "compare_confirm"


@dataclass
class HITLRequest:
    """人机交互请求。"""

    type: HITLType
    title: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)
    timeout: int | None = None  # E11: None=无限等待，可配置


@dataclass
class HITLResponse:
    """人机交互响应。"""

    approved: bool
    data: dict[str, Any] | None = None
