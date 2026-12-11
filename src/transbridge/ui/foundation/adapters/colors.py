# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from ..model import RgbaColor


def required_color(value: object) -> RgbaColor:
    if not isinstance(value, RgbaColor):
        raise TypeError("ThemeSnapshot must contain normalized RgbaColor tokens")
    return value
