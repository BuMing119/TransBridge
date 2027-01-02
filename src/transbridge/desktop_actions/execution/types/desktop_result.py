# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class DesktopResult:
    """Business result before projection to the SDK or a native dialog."""

    success: bool
    message: str
    data: Any = None
    error_code: str | None = None
    warnings: list[str] | None = None

    @classmethod
    def ok(
        cls, message: str = "操作成功", data: dict | None = None, warnings: list[str] | None = None
    ) -> DesktopResult:
        return cls(success=True, message=message, data=data, warnings=warnings)

    @classmethod
    def fail(cls, message: str, *, data: Any = None, error_code: str | None = None) -> DesktopResult:
        return cls(success=False, message=message, data=data, error_code=error_code)
